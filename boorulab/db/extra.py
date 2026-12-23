"""Extra tables: exports the library itself has no use for -- tag implications, wiki
pages, notes -- built as they are, so an extension can read them.

A site declares one in its profile (``Exports.extra``), or an extension adds one to a
site (:func:`~boorulab.sites.register_extra_table`): its file name and its columns,
each read from the first header present and given a type. ``boorulab db build`` reads
it beside the others into ``db/extra/<name>.parquet``, again only when its export
changes; a database without the export simply has no such table. Code reads them
through :class:`ExtraTables` -- ``Workspace.table(name)``, or a tag step's
``ctx.tables`` -- which says what to download when one is missing.
"""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

import polars as pl

from ..csv_stream import iter_csv_batches
from ..errors import ConfigError
from ..events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from ..paths import DbPaths, ensure_dirs, write_parquet_atomic
from .common import BuildReport, decompress
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.tables import ExtraTable

__all__ = ["ExtraTables", "build_extra_table", "extra_from_api", "write_extra"]


def build_extra_table(
    name: str,
    source: Path,
    paths: DbPaths,
    *,
    site: Site,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    keep_csv: bool = False,
    work_dir: Path | None = None,
) -> BuildReport:
    """Read ``site``'s ``name`` export into ``db/extra/<name>.parquet``: the declared
    columns, typed; an optional one the export lacks is left blank, and said.

    Each batch is written as it is read and the parts joined by polars' streaming
    writer, so a large export -- wiki pages, say -- never sits in memory whole."""
    spec = site.extra_tables()[name]
    reporter = reporter or NullReporter()
    report = BuildReport(source=source.name, site=site.name)
    with Stage(msg("build {name}", name=name), reporter, cancel=cancel) as stage:
        csv_path = source
        if source.suffix == ".gz":
            csv_path = decompress(
                source,
                (work_dir or paths.work_dir) / source.name[:-3],
                reporter=reporter,
                cancel=cancel,
            )
        blanks: list[str] = []

        def select(header: list[str]) -> tuple:
            read, names, blank = spec.map_header(
                header, table=name, site=site.name, path=str(source)
            )
            blanks.extend(blank)
            return read, names

        def typed(text: pl.DataFrame) -> pl.DataFrame:
            return text.select(
                spec.columns[c].expr(c) if c not in blanks else pl.lit(None, pl.String).alias(c)
                for c in spec.columns
            )

        parts_dir = (work_dir or paths.work_dir) / f"extra_{name}.{os.getpid()}"
        shutil.rmtree(parts_dir, ignore_errors=True)
        ensure_dirs(parts_dir, paths.extra_dir)
        try:
            # A text field may span lines, so the streaming reader rather than polars'.
            parts: list[Path] = []
            if csv_path.stat().st_size:
                for batch in iter_csv_batches(csv_path, select, batch_rows=20_000, cancel=cancel):
                    parts.append(parts_dir / f"part_{len(parts):05d}.parquet")
                    typed(batch).write_parquet(parts[-1])
                    report.rows += batch.height
            _join_parts(
                parts,
                paths.extra_table(name),
                typed(pl.DataFrame(schema={c: pl.String for c in spec.columns})),
            )
        finally:
            shutil.rmtree(parts_dir, ignore_errors=True)
        report.notes[f"{name}.parquet_rows"] = report.rows
        if blanks:
            report.notes[f"{name}: columns missing from this export, left blank"] = blanks
        report.emit(stage)
        if csv_path != source and not keep_csv:
            csv_path.unlink(missing_ok=True)
    return report


def _join_parts(parts: list[Path], target: Path, empty: pl.DataFrame) -> None:
    """One table from the parts, streamed, through a temporary file and a rename."""
    if not parts:
        write_parquet_atomic(empty, target, compression="zstd")
        return
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        pl.scan_parquet(parts).sink_parquet(tmp, compression="zstd", statistics=True)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


class ExtraTables:
    """A database's extra tables. Each is read on first use and kept while its file is
    unchanged. ``get(name)`` gives a table, and ``names()`` lists those built."""

    def __init__(self, paths: DbPaths, site: Site | None = None) -> None:
        self.paths = paths
        self.site = site
        self._kept: dict[str, tuple[int, pl.DataFrame]] = {}
        self._lock = threading.Lock()

    def names(self) -> list[str]:
        """The extra tables this database has, by name."""
        folder = self.paths.extra_dir
        return sorted(p.stem for p in folder.glob("*.parquet")) if folder.is_dir() else []

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.paths.extra_table(name).exists()

    def get(self, name: str) -> pl.DataFrame:
        """The table ``name``. When it is not built, a ConfigError says which export to
        download. When the site declares no such table, the error says so, and that
        an extension may add one."""
        path = self.paths.extra_table(name)
        if not path.exists():
            raise ConfigError(self._missing(name), field_path=("table",), input_value=name)
        stamp = path.stat().st_mtime_ns
        with self._lock:
            kept = self._kept.get(name)
            if kept is None or kept[0] != stamp:
                kept = (stamp, pl.read_parquet(path))
                self._kept[name] = kept
        return kept[1]

    def _missing(self, name: str) -> str:
        declared = self.site.extra_tables() if self.site is not None else {}
        spec = declared.get(name)
        if spec is not None and spec.stem is not None:
            return msg(
                "this database has no {name} table: put the site's "
                "{stem}-YYYY-MM-DD.csv.gz export beside the others and run "
                "'boorulab db build'",
                name=name,
                stem=spec.stem,
            )
        if spec is not None:
            return msg(
                "this database has no {name} table: fetch its posts' tags and details from "
                "the site again, or update the database, and it is fetched with them",
                name=name,
            )
        return msg(
            "{site} declares no {name} table: a site profile or an extension "
            "(sites.register_extra_table) says where it comes from",
            site=self.site.name if self.site is not None else "this site",
            name=name,
        )


def extra_from_api(
    items: list, name: str, table: ExtraTable, *, posts: bool = False
) -> pl.DataFrame:
    """The rows an API lookup answered for an extra table, in the table's columns and
    types: each column read from its path in the answer (one the lookup does not name
    is left blank), typed as an export's would be. ``posts`` reads the posts a fetch
    brought, by the table's ``posts`` paths."""
    from ..json_paths import get_path, json_text

    paths: Mapping[str, Any]
    if posts:
        paths = table.posts or {}
    else:
        paths = table.api.columns if table.api is not None else {}
    columns = []
    for column, spec in table.columns.items():
        values = [get_path(item, paths[column].path) if column in paths else None for item in items]
        if spec.type in ("list", "words"):
            columns.append(
                pl.Series(
                    column,
                    [
                        [t for x in v if (t := json_text(x)) is not None]
                        if isinstance(v, list)
                        else v.split()
                        if isinstance(v, str)
                        else None
                        for v in values
                    ],
                    dtype=pl.List(pl.String),
                )
            )
        else:
            text = pl.DataFrame(
                {column: [json_text(v) for v in values]}, schema={column: pl.String}
            )
            columns.append(text.select(spec.expr(column)).to_series())
    return (
        pl.DataFrame(columns)
        if items
        else pl.DataFrame(schema={c: pl.String for c in table.columns}).select(
            spec.expr(c) for c, spec in table.columns.items()
        )
    )


def write_extra(frame: pl.DataFrame, name: str, paths: DbPaths) -> int:
    """Keep ``frame`` as the database's ``name`` table, whole; returns its rows."""
    ensure_dirs(paths.extra_dir)
    write_parquet_atomic(frame, paths.extra_table(name), compression="zstd")
    return frame.height
