"""What a download would fetch and where each file would go, built for a whole selection
at once and without touching the disk (UI contract R1).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping
import polars as pl
from ..errors import BooruLabError
from ..options import CdnLayout, DownloadOptions
from ..paths import files_under, safe_extension_expr
from .urls import _site_for, url_expr
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PostSet
    from ..db.tags import TagVocab
    from ..sites.base import Site


_PLAN_SCHEMA = {
    "id": pl.UInt32,
    "url": pl.String,
    "path": pl.String,
    "expected_size": pl.UInt32,
    "expected_md5": pl.String,
}


def _saved_extension(layout: CdnLayout, has_media: bool, site: Site | None = None) -> pl.Expr:
    """The extension a downloaded file gets on disk, which the variant can change."""
    from ..site_links import rule_ext_expr
    from ..sites import site_of

    site = site_of(site)
    return rule_ext_expr(
        site.url_rule(layout.variant), has_media=has_media, site=site, variant=layout.variant
    )


def plan_downloads(
    posts: PostSet | pl.DataFrame,
    dest: str | os.PathLike[str],
    options: DownloadOptions | None = None,
    *,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    pools: Any = None,
    paths: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Turn a selection of posts into ``(id, url, path, expected_size, expected_md5)``.
    The expected size and md5 are the original's, so they are null for a variant the
    site makes smaller.

    For example::

        plan = plan_downloads(posts, "saved/forest")
        print(plan.columns)  # ['id', 'url', 'path', 'expected_size', 'expected_md5']

    Names come from ``options.filename`` and ``options.subdir``, through
    :class:`~boorulab.template.Template`, which builds every name in the library.
    ``vocab`` is needed only by tag attributes such as ``{artist}``, and ``pools``
    only by ``{pools}``. Both are taken from the PostSet's workspace when not given.
    ``extra`` adds attributes for this call. ``paths`` (``id``, ``path``) are paths
    worked out for these posts elsewhere (by :func:`resolve_across`, for the parts of
    a several-site save). They replace the ones worked out here for those ids.

    It builds paths as text and creates no folders, so a UI can show exactly what a
    run would write before anything is written.

    A selection that lacks a column the addresses need raises a
    :class:`BooruLabError` that names the column.
    """
    from ..template import Template, stem_template

    opts = options or DownloadOptions()
    frame = posts.df if hasattr(posts, "df") else posts
    from ..diagnostics import emit, naming_diagnostics

    # warn <- emit <- plan_downloads <- caller: the warning names the caller's line.
    emit(naming_diagnostics(opts), stacklevel=2)
    workspace = getattr(posts, "workspace", None)
    if vocab is None and workspace is not None:
        vocab = workspace.vocab
    if frame.is_empty():
        return pl.DataFrame(schema=_PLAN_SCHEMA)

    absent = {"id", "md5", "file_ext"} - set(frame.columns)
    if absent:
        raise BooruLabError(
            msg(
                "cannot build download URLs: the post set is missing {absent}",
                absent=sorted(absent),
            )
        )

    site = _site_for(posts, vocab)
    has_media = "media_type" in frame.columns
    root = Path(dest).as_posix().rstrip("/")
    save_ext = _saved_extension(opts.cdn, has_media, site)
    if pools is None:  # its tables are read only if a name asks for {pools}
        pools = getattr(getattr(posts, "workspace", None), "pools", None)
    render = dict(vocab=vocab, extra=extra, ext=save_ext, pools=pools)

    components = []
    if opts.subdir:
        components += Template(opts.subdir, field_path=("subdir",)).render_components(
            frame, **render
        )
    components += stem_template(opts.filename).render_components(frame, **render)

    # The site's data names the extension: never a path, whatever it says.
    # with_columns, not select: an extension the site fixes (a thumbnail is always
    # .jpg) is one value, and must still be one per post.
    ext = frame.with_columns(safe_extension_expr(save_ext).alias("ext"))["ext"]
    relative = pl.DataFrame({f"c{i}": c for i, c in enumerate(components)}).select(
        pl.concat_str([pl.col(f"c{i}") for i in range(len(components))], separator="/").alias("rel")
    )["rel"]
    relative = _resolve_collisions(relative, ext, frame["id"], opts.on_collision)

    # file_size describes the original upload, so it cannot verify a downscaled
    # sample; the site's rule says which variants it describes. Dropping it otherwise
    # is what stops every sample-variant download from being rejected as a size
    # mismatch.
    original = site.url_rule(opts.cdn.variant).verify_size
    if "file_size" in frame.columns and original:
        size = pl.col("file_size").cast(pl.UInt32)
    else:
        size = pl.lit(None, dtype=pl.UInt32)
    # The site names an original by its md5; anything not 32 hex digits checks nothing.
    md5 = (
        pl.when(pl.col("md5").str.contains("^[0-9a-fA-F]{32}$")).then(
            pl.col("md5").str.to_lowercase()
        )
        if original
        else pl.lit(None, dtype=pl.String)
    )

    planned = frame.select(
        pl.col("id").cast(pl.UInt32),
        url_expr(opts.cdn, has_media=has_media, site=site).alias("url"),
        pl.lit(files_under(root, relative, ext)).alias("path"),
        size.alias("expected_size"),
        md5.alias("expected_md5"),
    )
    if paths is None:
        return planned
    given = paths.select(pl.col("id").cast(pl.UInt32), pl.col("path").alias("_given"))
    return (
        planned.join(given, on="id", how="left", maintain_order="left")
        .with_columns(pl.coalesce("_given", "path").alias("path"))
        .drop("_given")
    )


def fill_names(template: str, fields: Mapping[str, pl.Expr | str]) -> pl.Expr:
    """A small name template (``_{database}``, ``{name}.{site}.txt``) as one text
    expression: each ``{field}`` the expression or text ``fields`` gives it."""
    import re

    parts: list[pl.Expr] = []
    at = 0
    for found in re.finditer(r"\{(\w+)\}", template):
        if found.start() > at:
            parts.append(pl.lit(template[at : found.start()]))
        value = fields[found.group(1)]
        parts.append(pl.lit(value) if isinstance(value, str) else value)
        at = found.end()
    if at < len(template):
        parts.append(pl.lit(template[at:]))
    return pl.concat_str(parts) if parts else pl.lit("")


def resolve_across(
    plans: Mapping[str, pl.DataFrame],
    policy: str = "suffix",
    suffix: str = "_{database}",
    sites: Mapping[str, str] | None = None,
) -> dict[str, pl.DataFrame]:
    """Give the parts of a several-site save, each a :func:`plan_downloads` plan for one
    database into the same folder, paths no two of them share.

    Post ids are each site's own, so two sites' posts can render to one name -- and a
    file of the same size would then be taken as already saved. Within a part,
    :func:`plan_downloads` has already given every name its own path. Across parts,
    every path in a clash gets ``suffix`` before its extension -- ``_<database>`` by
    default; ``{site}`` is the site's own name, from ``sites`` -- compared as
    ``_resolve_collisions`` compares (case aside, extension aside). Every one, not all
    but the first: which part comes first is the user's order, and a name that moved
    with the order would be fetched again under its new name. ``policy="error"``
    refuses instead, naming the clash.
    """
    if sum(1 for plan in plans.values() if plan.height) < 2:
        return dict(plans)  # one site's names, already apart
    stem = pl.col("path").str.replace(r"\.[^./\\]*$", "")
    ext = pl.col("path").str.extract(r"(\.[^./\\]*)$").fill_null("")
    # The key for every name; a name's parts only where it clashes.
    keyed = pl.concat(
        [
            plan.select(
                "path",
                pl.lit(db).alias("db"),
                pl.int_range(pl.len()).alias("row"),
                stem.str.to_lowercase().alias("key"),
            )
            for db, plan in plans.items()
        ]
    )
    shared = keyed.group_by("key").agg(pl.col("db").n_unique().alias("parts"))
    clash = keyed.join(shared.filter(pl.col("parts") > 1), on="key", how="semi").with_columns(
        stem.alias("stem"), ext.alias("ext")
    )
    if clash.is_empty():
        return dict(plans)
    if policy == "error":
        examples = clash.group_by("key").agg(pl.col("db").unique().sort()).head(3)
        detail = "; ".join(f"{key!r} <- {', '.join(dbs)}" for key, dbs in examples.iter_rows())
        raise BooruLabError(
            msg(
                "{clash} files from different sites would share a name ({detail}); add {{site}} or {{md5}} to the file name, or use on_collision='suffix'",
                clash=clash["key"].n_unique(),
                detail=detail,
            )
        )
    site_of = pl.col("db").replace_strict(dict(sites or {}), default=pl.col("db"))
    ending = fill_names(suffix, {"database": pl.col("db"), "site": site_of})
    renamed = clash.select("db", "row", (pl.col("stem") + ending + pl.col("ext")).alias("new"))
    taken = keyed.join(renamed, on=["db", "row"], how="left").select(
        "db", "row", pl.coalesce("new", "path").alias("path")
    )
    if taken.select(
        pl.col("path").str.replace(r"\.[^./\\]*$", "").str.to_lowercase().is_duplicated().any()
    ).item():
        raise BooruLabError(
            msg(
                "file names from different sites still clash after adding {suffix}; add {{md5}} to the file name, or {{database}} to the ending",
                suffix=suffix,
            )
        )
    out = {}
    for db, plan in plans.items():
        paths = taken.filter(pl.col("db") == db).sort("row")["path"]
        out[db] = plan.with_columns(paths.alias("path"))
    return out


def _resolve_collisions(
    relative: pl.Series, ext: pl.Series, ids: pl.Series, policy: str
) -> pl.Series:
    """Give every post a distinct path, or refuse.

    Compared case-insensitively, because Windows and macOS filesystems are: ``Alpha``
    and ``alpha`` are one file there, and the second download would silently land on
    the first. The comparison ignores the extension, since the alternative-source pass
    may change it after planning and must not create a clash by doing so.

    Every post in a clash gets ``_<id>``, not every post but the first: which one came
    first depends on sort order, and a name that changes with the sort would defeat
    ``skip_existing`` on the next run.
    """
    frame = pl.DataFrame({"rel": relative, "id": ids.cast(pl.String)})
    clash = frame.select(pl.col("rel").str.to_lowercase().is_duplicated())["rel"]
    if not clash.any():
        return relative
    if policy == "error":
        examples = (
            frame.filter(clash).group_by(pl.col("rel").str.to_lowercase()).agg(pl.col("id")).head(3)
        )
        detail = "; ".join(
            f"{rel!r} <- posts {', '.join(i[:5])}" for rel, i in examples.iter_rows()
        )
        raise BooruLabError(
            msg(
                "{clash} posts would share a filename ({detail}); add {{id}} to the filename template or use on_collision='suffix'",
                clash=int(clash.sum()),
                detail=detail,
            )
        )
    fixed = frame.select(
        pl.when(clash).then(pl.col("rel") + "_" + pl.col("id")).otherwise(pl.col("rel"))
    ).to_series()
    if fixed.str.to_lowercase().is_duplicated().any():
        # Only possible when a suffixed name meets a post that naturally rendered to
        # the same text, e.g. "a" with id 5 against a post literally named "a_5".
        raise BooruLabError(
            msg("filenames still collide after adding _<id>; add {{id}} to the template")
        )
    return fixed.alias("rel")
