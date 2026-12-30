"""Tag aliases: names a site retired, and the tags they now mean.

A site keeps an alias so a search for an old or alternative name still finds the posts:
``trees`` finds ``tree``, ``woods`` finds ``forest``. The tags export still lists most
old names -- with no posts -- so without the aliases a query for one quietly matches
nothing, and a prompt check can only call it unused. With them, both do what the site
does. The export is optional; a database without it works exactly as before.

The table is small (78,413 rows in the real e621 export, 70,529 of them active), so it
is read whole and kept whole: statuses other than the site's applying ones are kept and
skipped when it is loaded, so a site profile that later counts another status applies
without a rebuild.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ..events import Stage
from ..paths import DbPaths, ensure_dirs, write_parquet_atomic
from .common import (
    BuildReport,
    TableBuild,
    decompress,
    iter_csv_batches,
    table_builder,
    typed_columns,
)
from ..errors import ConfigError
from typing import TYPE_CHECKING
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site

_SCHEMA = {
    "site_id": pl.UInt32,
    "antecedent": pl.String,
    "consequent": pl.String,
    "status": pl.String,
}


@table_builder
def build_aliases_parquet(source: Path, paths: DbPaths, build: TableBuild) -> BuildReport:
    """Read the tag-alias export and write ``tag_aliases.parquet``, as ``site`` says."""
    site, reporter, cancel = build.site, build.reporter, build.cancel
    work_dir, keep_csv = build.work_dir, build.keep_csv
    spec = site.table_spec("tag_aliases")
    if spec is None:
        raise ConfigError(msg("{name} has no tag-alias export", name=site.name))
    report = BuildReport(source=source.name, site=site.name, canary_name="antecedent")

    with Stage(msg("build tag aliases"), reporter, cancel=cancel) as stage:
        csv_path = source
        if source.suffix == ".gz":
            csv_path = decompress(
                source, work_dir / source.name[:-3], reporter=reporter, cancel=cancel
            )
        mapped = []

        def select(header: list[str]) -> tuple:
            mapping = spec.map_header(header, table="tag_aliases", site=site.name, path=str(source))
            mapped.append(mapping)
            return mapping.read(), mapping.names()

        # A reason may span lines, so the streaming reader rather than polars'.
        batches = (
            list(iter_csv_batches(csv_path, select, batch_rows=50_000, cancel=cancel))
            if csv_path.stat().st_size
            else []
        )
        if batches:
            mapping = mapped[0]
            text = mapping.kept(pl.concat(batches))
            frame = text.select(typed_columns("tag_aliases", mapping, site))
            report.notes.update(mapping.notes())
            report.blank_columns["tag_aliases"] = list(mapping.nulls())
        else:
            frame = pl.DataFrame(schema=_SCHEMA)
        aliases = tidy_aliases(frame)
        write_aliases(aliases, paths)
        report.rows = aliases.height
        _describe(aliases, paths, site, report)
        report.emit(stage)

        if csv_path != source and not keep_csv:
            csv_path.unlink(missing_ok=True)
    return report


def tidy_aliases(frame: pl.DataFrame) -> pl.DataFrame:
    """Canonical alias rows: blanks dropped, one row per (old name, status) -- the
    newest by id when a site lists one twice.

    The old name is lower-cased, as a query term is; the target is kept as the site
    spells it, because it must match a vocabulary name exactly. Only ASCII padding is
    stripped: U+3000 is part of real tag names.
    """
    padding = " \t\r\n"
    return (
        frame.select(
            pl.col("site_id").cast(pl.UInt32, strict=False),
            pl.col("antecedent").str.strip_chars(padding).str.to_lowercase(),
            pl.col("consequent").str.strip_chars(padding),
            pl.col("status").cast(pl.String).str.strip_chars().str.to_lowercase(),
        )
        .filter(
            pl.col("antecedent").str.len_chars().fill_null(0).gt(0)
            & pl.col("consequent").str.len_chars().fill_null(0).gt(0)
            & (pl.col("antecedent") != pl.col("consequent"))
        )
        .sort(["antecedent", "site_id"], descending=[False, True], nulls_last=True)
        .unique(subset=["antecedent", "status"], keep="first", maintain_order=True)
    )


def write_aliases(aliases: pl.DataFrame, paths: DbPaths) -> None:
    """Write the tag aliases table, whole."""
    ensure_dirs(paths.db_dir)
    write_parquet_atomic(
        aliases.select(list(_SCHEMA)), paths.tag_aliases, compression="zstd", statistics=True
    )


def _describe(aliases: pl.DataFrame, paths: DbPaths, site: Site, report: BuildReport) -> None:
    statuses = aliases.group_by("status").len().sort("len", descending=True)
    report.domains["alias status"] = [
        f"{s or '(blank)'}={n:,}"
        for s, n in zip(statuses["status"].to_list(), statuses["len"].to_list(), strict=True)
    ]
    report.notes["tag_aliases.parquet_rows"] = aliases.height
    if paths.tags.exists():
        live = applying(aliases, site)
        known = pl.read_parquet(paths.tags, columns=["name"])["name"]
        missing = int((~live["consequent"].is_in(known.implode())).sum())
        report.notes["applying aliases"] = f"{live.height:,}"
        if missing:
            report.notes["applying aliases whose target is not in the tags export"] = f"{missing:,}"
    report.output_bytes = paths.tag_aliases.stat().st_size


def applying(aliases: pl.DataFrame, site: Site) -> pl.DataFrame:
    """The aliases that apply under ``site``'s statuses; a blank status applies."""
    statuses = [s.lower() for s in site.alias_statuses]
    return aliases.filter(pl.col("status").is_null() | pl.col("status").is_in(statuses))


class TagAliases:
    """Old name -> current tag, for the aliases that apply.

    Held as two sorted series and binary-searched, like the vocabulary: about 70,000
    pairs on e621, a few MB. ``targets`` answers the other way round -- the old names of
    a tag -- for an autocomplete list that offers both.
    """

    __slots__ = ("_old", "_new")

    def __init__(self, frame: pl.DataFrame) -> None:
        frame = frame.sort("antecedent").unique(
            subset=["antecedent"], keep="first", maintain_order=True
        )
        self._old = frame["antecedent"]
        self._new = frame["consequent"]

    @classmethod
    def load(cls, path: Path, site: Site) -> TagAliases | None:
        """The aliases at ``path`` that apply under ``site``, or None when there is no table."""
        if not Path(path).exists():
            return None
        return cls(applying(pl.read_parquet(path), site))

    @classmethod
    def empty(cls) -> TagAliases:
        """No aliases at all."""
        return cls(pl.DataFrame(schema={"antecedent": pl.String, "consequent": pl.String}))

    def __len__(self) -> int:
        return self._old.len()

    def target(self, name: str) -> str | None:
        """The tag ``name`` now means, or None when it is no alias."""
        position = int(self._old.search_sorted(name, "left"))
        if position < self._old.len() and self._old[position] == name:
            return self._new[position]
        return None

    def frame(self) -> pl.DataFrame:
        """The aliases as a frame of old name and current tag."""
        return pl.DataFrame({"antecedent": self._old, "consequent": self._new})

    def old_names(self, tags: pl.Series | None = None) -> pl.DataFrame:
        """``(consequent, aliases)``: each tag's old names, sorted, for tags in
        ``tags`` (all when None)."""
        frame = self.frame()
        if tags is not None:
            frame = frame.filter(pl.col("consequent").is_in(tags.implode()))
        return frame.group_by("consequent").agg(pl.col("antecedent").sort().alias("aliases"))


__all__ = [
    "TagAliases",
    "applying",
    "build_aliases_parquet",
    "tidy_aliases",
    "write_aliases",
]
