"""Shared ingest machinery: decompression, text-first parsing, and the build report.

Two decisions here shape everything downstream.

**Every column is read as text and cast deliberately.** Type inference is how a stray
``t``, a blank cell, or an unexpected file extension turns into a silent null or a
hard failure in the middle of a multi-gigabyte build. Casting explicitly means each
conversion has a named owner and a stated policy for what happens to values that do
not fit.

**Categorical domains come from the data, not from a specification.** The circulating
column spec claims the export contains ``mp4`` and ``webp``; a probe of the first
121,753 real rows found ``jpg``, ``png``, ``gif``, ``swf`` and a single ``webp``, and
no ``webm`` whatsoever. A hardcoded enum would have failed the whole build on that one
row, so the domain is scanned and reported instead.
"""

from __future__ import annotations

import gzip
import json
import zlib
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Iterator

import polars as pl

from ..errors import MalformedExportError, UsageError
from ..events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from .. import formats
from ..paths import DbPaths, atomic_write, ensure_dirs, free_space
from ..units import GB

# Parsers and the CSV stream every build step reads with, kept where they always were:
from ..csv_stream import Selection, iter_csv_batches  # noqa: F401
from ..text_columns import (  # noqa: F401
    BOOL_MAP,
    TIMESTAMP_FORMAT,
    split_newlines,
    to_bool,
    to_datetime,
    to_float,
    to_int,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.tables import HeaderMap

#: The format of a build's record, ``meta.json`` (see :mod:`boorulab.formats`).
BUILD_FORMAT = 1

MD5_PATTERN = r"^[0-9a-f]{32}$"


@dataclass
class BuildReport:
    """What a build saw, as data, so a UI can show it as a table.

    It is written beside the tables as ``build_meta.json``, and ``boorulab db
    status`` reads it back.
    """

    source: str = ""
    rows: int = 0
    physical_lines: int = 0
    canary_bad_md5: int = 0
    domains: dict[str, list[str]] = field(default_factory=dict)
    nulls: dict[str, int] = field(default_factory=dict)
    notes: dict[str, object] = field(default_factory=dict)
    elapsed: float = 0.0
    output_bytes: int = 0
    #: The export file each table was built from, by kind: its name, size and
    #: ``mtime_ns``. A name alone cannot say whether the database is current, because an
    #: export downloaded again is usually called ``posts.csv.gz`` again.
    exports: dict[str, dict[str, object]] = field(default_factory=dict)
    #: What the check for broken rows looked at: the md5 for posts, the list of post ids
    #: for pools. Either way, a count above zero means rows were split in the wrong
    #: places.
    canary_name: str = "md5"
    #: The name of the site profile the exports were read with. With
    #: ``site_fingerprint``, a hash of what the profile declares, a database says which
    #: site it is from and notices that the profile was edited. It is blank for a
    #: database built before sites were recorded, which came from e621.
    site: str = ""
    site_fingerprint: str = ""
    #: Optional columns written with no values, by table, because the site does not
    #: supply them or this export lacks them. A query that filters on one is told so.
    blank_columns: dict[str, list[str]] = field(default_factory=dict)

    @property
    def canary_rate(self) -> float:
        """The share of posts whose md5 did not read as one."""
        return self.canary_bad_md5 / self.rows if self.rows else 0.0

    def null_rate(self, column: str) -> float:
        """The share of posts with no value in ``column``."""
        return self.nulls.get(column, 0) / self.rows if self.rows else 0.0

    def emit(self, stage: Stage) -> None:
        """Send the report through ``stage`` as notes."""
        stage.note(f"{self.rows:,} rows from {self.source}", rows=self.rows)
        if self.physical_lines:
            extra = self.physical_lines - self.rows - 1
            stage.note(
                f"{extra:,} extra physical lines absorbed from multi-line quoted fields",
                embedded_newlines=extra,
            )
        if self.rows:
            stage.note(
                f"{self.canary_name} canary: {self.canary_bad_md5:,} malformed "
                f"({self.canary_rate:.4%})",
                canary=self.canary_bad_md5,
            )
        for name, values in self.domains.items():
            shown = ", ".join(values[:15]) + ("..." if len(values) > 15 else "")
            stage.note(f"observed {name}: {shown}", **{name: values})
        for column, count in sorted(self.nulls.items(), key=lambda kv: -kv[1]):
            if count:
                stage.note(
                    f"  blank {column}: {count:,} ({self.null_rate(column):.2%})",
                    **{column: count},
                )
        for key, value in self.notes.items():
            stage.note(f"{key}: {value}", **{key: value})

    def save(self, path: Path) -> None:
        """Write the build's record to ``path``, whole, with its format version."""
        text = json.dumps({formats.KEY: BUILD_FORMAT, **asdict(self)}, indent=2, default=str)
        with atomic_write(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    @classmethod
    def load(cls, path: Path) -> BuildReport:
        """The record of a build, read from ``path``. One made by a newer BooruLab is
        refused."""
        data = json.loads(path.read_text(encoding="utf-8"))
        formats.check(data, BUILD_FORMAT, path)
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class TableBuild:
    """What every table builder is handed: the site to read its export as, where to
    work, how to report, and whether to keep the decompressed CSV."""

    site: Site
    work_dir: Path
    reporter: Reporter
    cancel: Cancellation
    keep_csv: bool


def table_builder(build: Callable) -> Callable:
    """Give a table builder the signature they all share -- ``(source, paths, *,
    work_dir, reporter, cancel, keep_csv, site)`` -- resolved into a
    :class:`TableBuild`; ``build`` takes ``(source, paths, table_build)``."""
    import functools
    import inspect

    @functools.wraps(build)
    def run(
        source: Path,
        paths: DbPaths,
        *,
        work_dir: Path | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation = NEVER_CANCELLED,
        keep_csv: bool = False,
        site: Site | str | None = None,
    ) -> BuildReport:
        from ..sites import get_site

        return build(
            Path(source),
            paths,
            TableBuild(
                site=get_site(site),
                work_dir=work_dir or paths.work_dir,
                reporter=reporter or NullReporter(),
                cancel=cancel,
                keep_csv=keep_csv,
            ),
        )

    # The wrapper's own signature, not the builder's: it is what a caller passes.
    run.__signature__ = inspect.signature(run, follow_wrapped=False)  # type: ignore[attr-defined]
    return run


def previous_build(paths: DbPaths) -> BuildReport:
    """The record of the build before this one, or an empty one: unreadable, or from a
    newer BooruLab, it is not reused, and the build starts afresh."""
    if not paths.meta.exists():
        return BuildReport()
    try:
        return BuildReport.load(paths.meta)
    except (ValueError, TypeError):
        return BuildReport()


def file_identity(path: Path) -> dict[str, object]:
    """What identifies an export file well enough to notice it has been replaced."""
    stat = path.stat()
    return {"name": path.name, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def decompress(
    source: Path,
    target: Path,
    *,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    chunk_size: int = 1 << 22,
) -> Path:
    """Stream a .gz to an uncompressed file on disk.

    Polars cannot scan a gzip file lazily -- gzip is not seekable, so it would have to
    decompress the whole thing into memory first, which for a 5.7 GB export is not an
    option. Writing it out once and scanning that keeps memory flat.

    Skips the work if an uncompressed file is already present and newer.
    """
    reporter = reporter or NullReporter()
    if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return target

    ensure_dirs(target.parent)
    total = source.stat().st_size
    partial = target.with_suffix(target.suffix + ".part")
    try:
        with (
            Stage(
                msg("decompress {name}", name=source.name),
                reporter,
                total=total,
                unit=msg("compressed bytes"),
                cancel=cancel,
            ) as stage,
            _unpacking(source),
            gzip.open(source, "rb") as src,
            open(partial, "wb") as dst,
        ):
            while chunk := src.read(chunk_size):
                dst.write(chunk)
                # Progress against the compressed size, which is what we can measure
                # cheaply; the ratio is roughly constant so the bar stays honest.
                stage.advance(min(chunk_size // 3, total), detail=target.name)
    except MalformedExportError:
        partial.unlink(missing_ok=True)  # gigabytes of a posts export, of no use to anyone
        raise
    partial.replace(target)
    return target


@contextmanager
def _unpacking(source: Path) -> Iterator[None]:
    """Reading ``source`` through gzip: a file cut off or damaged is a
    :class:`MalformedExportError` that names it. One downloaded by hand is never checked
    against the site's list, so this is where it shows."""
    try:
        if not source.stat().st_size:  # gzip reads an empty file as an empty export
            raise EOFError
        yield
    except (EOFError, gzip.BadGzipFile, zlib.error) as exc:
        raise MalformedExportError(
            msg(
                "{path} is cut off or damaged, so it can't be unpacked: delete it, download it again, and build again",
                path=source,
            ),
            path=str(source),
        ) from exc


def count_physical_lines(path: Path, chunk_size: int = 1 << 24) -> int:
    """Count newlines in a file.

    Compared against the parsed row count this reveals how many extra lines sit inside
    quoted fields -- in the real posts export that is roughly a 50% inflation, and in
    pools more than 100%.
    """
    count = 0
    with open(path, "rb") as handle:
        while chunk := handle.read(chunk_size):
            count += chunk.count(b"\n")
    return count


def read_header(path: Path) -> list[str]:
    """An export's header row, read with the same CSV dialect the build uses.

    Reads a ``.gz`` export through the decompressor, which stops after the first line:
    recognising which site an export is from costs nothing like decompressing it.
    """
    import csv
    import io

    packed = Path(path).suffix == ".gz"
    opener = gzip.open if packed else open
    with (
        _unpacking(Path(path)) if packed else nullcontext(),
        opener(path, "rb") as raw,
        io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="") as handle,
    ):
        try:
            return next(csv.reader(handle, quotechar='"', doublequote=True, strict=False))
        except StopIteration:
            return []


def typed_columns(
    table: str, mapping: HeaderMap, site: Site, *, skip: Iterable[str] = ()
) -> list[pl.Expr]:
    """Every canonical column of ``table``, parsed as ``site`` says and cast to its type.

    Reads a frame whose text columns already carry the canonical names (the header map
    renamed them). A column this export does not supply is a typed null, so everything
    downstream sees one schema whatever the site.
    """
    from .. import schema

    spec = site.export_spec().table(table)
    if spec is None:
        raise UsageError(f"{site.name} has no {table} export to read")
    exprs = []
    for name, canon in schema.TABLES[table].items():
        if name in skip:
            continue
        if name in mapping.sources:
            parsed = spec.columns[name].parse.expr(name, canon.dtype, site)
            exprs.append(parsed.cast(canon.dtype, strict=False).alias(name))
        else:
            exprs.append(pl.lit(None, dtype=canon.dtype).alias(name))
    return exprs


def scan_text_csv(path: Path, columns: Iterable[str]) -> pl.LazyFrame:
    """Lazily scan a CSV with every column typed as text.

    ``quote_char`` is stated explicitly because the whole correctness of the row
    boundaries depends on multi-line quoted fields being understood.
    """
    schema = {name: pl.String for name in columns}
    return pl.scan_csv(
        path,
        has_header=True,
        quote_char='"',
        schema_overrides=schema,
        infer_schema_length=0,
        low_memory=True,
    )


def observed_domain(frame: pl.LazyFrame, column: str, limit: int = 64) -> list[str]:
    """The distinct values a column actually holds, cheapest way possible.

    This is what a categorical enum is built from. Values are returned most-frequent
    first so the build report leads with what matters.
    """
    counts = (
        frame.select(pl.col(column))
        .group_by(column)
        .len()
        .sort("len", descending=True)
        .limit(limit)
        .collect()
    )
    return [v for v in counts[column].to_list() if v is not None]


def null_census(frame: pl.DataFrame | pl.LazyFrame) -> dict[str, int]:
    """Blank count per column, so empty cells are visible at build time. A lazy frame is
    counted as it streams, never held whole."""
    counts = frame.null_count()
    if isinstance(counts, pl.LazyFrame):
        counts = counts.collect(engine="streaming")
    return dict(zip(counts.columns, counts.row(0), strict=True))


def check_canary(
    frame: pl.DataFrame | pl.LazyFrame,
    column: str = "md5",
    pattern: str | None = MD5_PATTERN,
) -> int:
    """Rows whose md5 does not look like an md5.

    A mis-split row boundary shifts every column after the break, so this one cheap
    test catches a whole class of parse failure that would otherwise surface much later
    as a mysteriously short result set. ``pattern`` is the site's idea of an md5; None
    turns the check off.
    """
    names = frame.collect_schema().names()
    if column not in names or pattern is None:
        return 0
    counted = frame.select(
        pl.len().alias("rows"), pl.col(column).str.contains(pattern).fill_null(False).sum()
    )
    if isinstance(counted, pl.LazyFrame):
        counted = counted.collect(engine="streaming")
    rows, ok = counted.row(0)
    return int(rows) - int(ok)


#: The room a build of the posts needs, as a multiple of the compressed export's size:
#: roughly 3.2x expansion on the real export, plus the intermediate parquet.
POSTS_BUILD_ROOM = 4.5


def require_space(path: Path, needed: int, what: str) -> None:
    available = free_space(path)
    if available < needed:
        raise MalformedExportError(
            msg(
                "not enough free space for {what}: need about {needed:.1f} GB, {available:.1f} GB available at {path}",
                what=what,
                needed=needed / GB,
                available=available / GB,
                path=path,
            ),
            path=str(path),
        )
