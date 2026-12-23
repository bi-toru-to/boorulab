"""An export's rows as typed post rows: the columns a site declares read with their
parsers, and each post's tag string turned into vocabulary ids.
"""

from __future__ import annotations

from pathlib import Path
import polars as pl
from .. import schema
from ..events import Stage
from .common import (
    observed_domain,
    typed_columns,
)
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.tables import HeaderMap


#: Rough bytes per row of the intermediate parquet, for the disk-space precheck.
_INTERMEDIATE_BYTES_PER_ROW = 260


def typed_projection(mapping: HeaderMap, site: Site) -> list[pl.Expr]:
    """The text-to-typed cast for every canonical posts column, from the site's parsers.

    ``tags`` stays a list of names here (``_tag_names``); the batch transform encodes
    it against the vocabulary. ``_bad_date`` marks a date that was present but
    unreadable, as opposed to blank: both end up estimated from neighbouring ids, but
    only a blank is expected, so these are counted apart.
    """
    exprs = typed_columns("posts", mapping, site, skip=("tags",))
    tags = site.export_spec().posts.columns["tags"].parse
    exprs.append(
        # Split only; every further step is a whole-column kernel.
        tags.expr("tags", pl.List(pl.String()), site).alias("_tag_names")
    )
    if "created_at" in mapping.sources:
        dates = (
            site.export_spec()
            .posts.columns["created_at"]
            .parse.expr("created_at", pl.Datetime("us"), site)
        )
        exprs.append(
            (
                pl.col("created_at").str.strip_chars().str.len_chars().fill_null(0).gt(0)
                & dates.is_null()
            ).alias("_bad_date")
        )
    else:
        exprs.append(pl.lit(False).alias("_bad_date"))
    return exprs


def _transform_batch(
    batch: pl.DataFrame, tag_enum: pl.Enum, mapping: HeaderMap, site: Site
) -> pl.DataFrame:
    """Cast one text batch into the stored schema.

    Deliberately free of ``list.eval`` for the tags. That helper runs a sub-expression
    per row and is the single most expensive thing that can be done to a
    400-million-element tag column; the same results come from whole-column kernels.
    ``list.len()`` is offset arithmetic and effectively free, which is why the
    vocabulary gap is measured by comparing lengths rather than by inspecting elements.
    """
    frame = batch.lazy()
    if mapping.rule is not None:
        # Keep everything not positively marked by the site's row rule -- on e621,
        # is_deleted. A blank means "not known to be deleted", and dropping it here
        # would be irreversible: no later policy could recover a row that never
        # reached the parquet. (A plain `== 'f'` would drop every blank.)
        rule = site.export_spec().posts.drop_rows
        if rule is not None:
            frame = frame.filter(rule.keep(mapping.RULE))
    frame = frame.select(*typed_projection(mapping, site)).with_columns(site.media_expr())
    return _encode_tags(frame, tag_enum, site)


def _typed_batch(batch: pl.DataFrame, tag_enum: pl.Enum, site: Site) -> pl.DataFrame:
    """One batch of canonical, already-typed posts (a BooruLab export's) into the stored
    schema: the same columns, in the same order, as a parsed CSV batch."""
    from ..exchange import canonical

    extra = (
        [batch["created_at_estimated"].cast(pl.Boolean)]
        if "created_at_estimated" in batch.columns
        else []
    )
    batch = canonical(batch, "posts").with_columns(extra)
    frame = (
        batch.lazy()
        .filter(pl.col("id").is_not_null())
        .select(
            *(pl.col(c) for c in schema.POSTS if c != "tags"),
            pl.col("tags").alias("_tag_names"),
            pl.lit(False).alias("_bad_date"),
            *(pl.col(s.name) for s in extra),
        )
        .with_columns(site.media_expr())
    )
    return _encode_tags(frame, tag_enum, site)


def _encode_tags(frame: pl.LazyFrame, tag_enum: pl.Enum, site: Site) -> pl.DataFrame:
    """Encode ``_tag_names`` against the vocabulary, counting names it lacks."""
    if site.transform_posts is not None:
        frame = site.transform_posts(frame.collect()).lazy()
    return (
        frame.with_columns(
            # strict=False leaves an unrecognised tag null rather than raising, so a
            # vocabulary gap is measured instead of fatal.
            pl.col("_tag_names")
            .cast(pl.List(tag_enum), strict=False)
            .to_physical()
            .cast(pl.List(pl.UInt32))
            .alias("_encoded"),
        )
        .with_columns(
            pl.col("_encoded").list.drop_nulls().alias("tags"),
        )
        .with_columns(
            (pl.col("_encoded").list.len() - pl.col("tags").list.len())
            .cast(pl.UInt32)
            .alias("_n_missing"),
        )
        .drop("_tag_names", "_encoded")
        .collect()
    )


def _observe_domains(part_dir: Path, stage: Stage, site: Site) -> dict[str, list[str]]:
    """Read categorical domains back from the parts.

    Cheap against columnar parquet -- it touches one column -- and impossible against
    the CSV without re-parsing every byte per domain.
    """
    scanned = pl.scan_parquet(part_dir / "*.parquet")
    domains = {
        name: observed_domain(scanned, name) for name in ("file_ext", "rating", "media_type")
    }
    unknown = sorted(set(domains["file_ext"]) - set(site.media_by_ext))
    if unknown:
        stage.note(
            f"extensions with no media mapping, treated as 'other': {unknown}",
            unmapped_extensions=unknown,
        )
    ratings = sorted(set(domains["rating"]) - set(site.rating_codes()))
    if ratings:
        stage.note(
            f"WARNING ratings {site.name} does not list: {ratings}; a query cannot name them",
            unknown_ratings=ratings,
        )
    return domains
