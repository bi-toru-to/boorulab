"""The BooruLab export: a site's posts, tags, pools and aliases in the library's own form.

One exchange format, written two ways and read one way:

* **written** by an API fetch (:mod:`boorulab.api`), for a site with no exports or posts
  newer than the last one; and by ``boorulab db export`` (:func:`write_database_export`),
  which writes a chosen part of a database -- a query's posts, the columns wanted, the
  tags and pools they use -- to share, to keep, or to open in another tool;
* **read** by ``boorulab db build --from DIR`` (:mod:`boorulab.db.from_export`), with no
  per-site parsing: the columns are already canonical (:mod:`boorulab.schema`).

A directory::

    manifest.json        what this is: the site, where it came from, each table's
                         files, rows and columns, and how far an API fetch got
    posts/part-00000.parquet ...     (or posts.csv)
    tags.parquet         (or .csv)   the tags the posts use, with site-wide counts
    pools.parquet        optional
    tag_aliases.parquet  optional
    extra/<name>.parquet optional: a site's extra tables fetched through its API (tag
                         implications, say), always Parquet, for an extension to read

Parquet is the default: typed, compressed, and what the build reads fastest. CSV is for
spreadsheets and other tools: lists are written one cell each -- tags and pool post ids
space-separated, sources one per line -- times as ``YYYY-MM-DD HH:MM:SS.ffffff`` UTC,
booleans ``t``/``f``. The build reads either.

The manifest is written last, so a directory without one is an export that did not
finish, and is refused rather than read half-built.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Literal, Sequence

import polars as pl

from . import schema
from .errors import ConfigError, MalformedExportError
from .paths import atomic_write, ensure_dirs
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .sites.base import Site

FORMAT = "boorulab-export"
VERSION = 1
MANIFEST_NAME = "manifest.json"
#: The tables besides posts, each one file.
SMALL_TABLES = ("tags", "pools", "tag_aliases")
#: Where an export keeps the extra tables an API fetch brought.
EXTRA_DIR = "extra"
ExportFormat = Literal["parquet", "csv"]

#: Beside the canonical posts columns: which dates the source estimated, rather than
#: read. A database built from the export keeps them as they were -- re-estimating
#: from a slice's neighbours would give different dates.
ESTIMATED = "created_at_estimated"

#: How a list column is written in CSV, and read back.
_CSV_LISTS = {("posts", "tags"): " ", ("posts", "source"): "\n", ("pools", "post_ids"): " "}
_CSV_TIME = "%Y-%m-%d %H:%M:%S%.6f"


@dataclass
class Manifest:
    """What an export is, as plain data. It is saved as ``manifest.json``."""

    site: str
    source: dict[str, Any] = field(default_factory=dict)
    #: Each table by name: its ``files``, its ``rows``, its ``columns``, and the
    #: ``blank`` columns it has no values for.
    tables: dict[str, dict[str, Any]] = field(default_factory=dict)
    format: str = "parquet"
    #: Where the tag counts come from. ``"site"`` means they are the site's own, across
    #: every post it has. ``"local"`` means they were counted within these posts only.
    tag_counts: str = "site"
    #: How many posts the site has, when known. Site-wide tag counts are out of this
    #: number, and a ranking of related tags compares against it.
    site_posts: int | None = None
    site_posts_estimated: bool = False
    min_id: int | None = None
    max_id: int | None = None
    created_at: str = ""
    updated_at: str = ""
    #: Where an API fetch can continue from (``boorulab api sync``).
    cursor: dict[str, Any] = field(default_factory=dict)
    notes: dict[str, Any] = field(default_factory=dict)
    boorulab: str = FORMAT
    version: int = VERSION

    def rows(self, table: str = "posts") -> int:
        """How many rows ``table`` holds."""
        return int(self.tables.get(table, {}).get("rows", 0))

    def as_dict(self) -> dict[str, Any]:
        """The manifest as plain data."""
        return asdict(self)

    def save(self, directory: str | os.PathLike[str]) -> Path:
        """Write the manifest into ``directory``, whole."""
        path = Path(directory) / MANIFEST_NAME
        with atomic_write(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(self.as_dict(), indent=2, default=_plain))
        return path

    @classmethod
    def load(cls, directory: str | os.PathLike[str]) -> Manifest:
        """The manifest of the export in ``directory``. It is refused if it is missing
        or from a newer BooruLab.

        A folder that is not a BooruLab export raises a
        :class:`MalformedExportError`.
        """
        path = Path(directory) / MANIFEST_NAME
        if not path.exists():
            hint = (
                " -- it holds parts but no manifest, so the export did not finish"
                if (Path(directory) / "posts").is_dir()
                else ""
            )
            raise MalformedExportError(
                msg(
                    "{directory} is not a BooruLab export: no {manifest_name}{hint}",
                    directory=directory,
                    manifest_name=MANIFEST_NAME,
                    hint=hint,
                ),
                path=str(path),
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise MalformedExportError(
                msg("{path} is not valid JSON: {exc}", path=path, exc=exc), path=str(path)
            ) from None
        if data.get("boorulab") != FORMAT:
            raise MalformedExportError(
                msg("{path} is not a BooruLab export manifest", path=path), path=str(path)
            )
        if int(data.get("version", 0)) > VERSION:
            raise MalformedExportError(
                msg(
                    "{path} is a version {data} export; this library reads up to version {version}, so update boorulab",
                    path=path,
                    data=data["version"],
                    version=VERSION,
                ),
                path=str(path),
            )
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def _plain(value: Any) -> Any:
    """JSON for what a query holds besides JSON's own types: sets, sorted; else text."""
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    return str(value)


def read_manifest(directory: str | os.PathLike[str]) -> Manifest:
    """The manifest of the export in ``directory``."""
    return Manifest.load(directory)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


# ------------------------------------------------------------------ canonical frames


def canonical(
    frame: pl.DataFrame, table: str, columns: Sequence[str] | None = None
) -> pl.DataFrame:
    """``frame`` as the canonical ``table``: every column (or ``columns``) in schema
    order and type, the ones it lacks as typed nulls. Posts' ``tags`` are names."""
    canon = schema.TABLES[table]
    wanted = list(columns) if columns is not None else list(canon)
    exprs = []
    for name in wanted:
        dtype = canon[name].dtype
        if table == "posts" and name == "tags":
            dtype = pl.List(pl.String())
        if name in frame.columns:
            exprs.append(pl.col(name).cast(dtype, strict=False).alias(name))
        else:
            exprs.append(pl.lit(None, dtype=dtype).alias(name))
    return frame.select(exprs)


def _csv_frame(frame: pl.DataFrame, table: str) -> pl.DataFrame:
    """A canonical frame as CSV text, by the conventions in the module docstring."""
    exprs = []
    for name, dtype in frame.schema.items():
        col = pl.col(name)
        if isinstance(dtype, pl.List):
            sep = _CSV_LISTS.get((table, name), " ")
            exprs.append(col.cast(pl.List(pl.String())).list.join(sep).alias(name))
        elif dtype == pl.Boolean:
            exprs.append(
                pl.when(col)
                .then(pl.lit("t"))
                .when(~col)
                .then(pl.lit("f"))
                .otherwise(None)
                .alias(name)
            )
        elif isinstance(dtype, pl.Datetime):
            exprs.append(col.dt.strftime(_CSV_TIME).alias(name))
        else:
            exprs.append(col)
    return frame.select(exprs)


def _parsers(table: str) -> dict[str, Any]:
    """How each canonical column is read back from canonical CSV."""
    from .sites.parsers import (
        BoolParser,
        FloatParser,
        IntParser,
        LinesParser,
        SplitParser,
        TextParser,
        TimestampParser,
    )

    out: dict[str, Any] = {}
    for name, canon in schema.TABLES[table].items():
        if canon.family == "list":
            sep = _CSV_LISTS.get((table, name), " ")
            out[name] = LinesParser() if sep == "\n" else SplitParser(sep=sep, drop_empty=True)
        else:
            out[name] = {
                "int": IntParser(),
                "float": FloatParser(),
                "bool": BoolParser(),
                "datetime": TimestampParser(formats=(_CSV_TIME.replace("%.6f", "%.f"),)),
                # Names are kept verbatim: some real tags end in U+3000.
                "text": TextParser(strip=False),
            }[canon.family]
    return out


def _from_csv_text(frame: pl.DataFrame, table: str) -> pl.DataFrame:
    parsers = _parsers(table)
    exprs = []
    for name, canon in schema.TABLES[table].items():
        dtype = pl.List(pl.String()) if (table, name) == ("posts", "tags") else canon.dtype
        if name in frame.columns:
            exprs.append(
                parsers[name].expr(name, dtype, None).cast(dtype, strict=False).alias(name)
            )
        else:
            exprs.append(pl.lit(None, dtype=dtype).alias(name))
    return frame.select(exprs)


# --------------------------------------------------------------------- the writer


class ExportWriter:
    """Writes an export directory, posts a part at a time, the manifest last.

    ``columns`` chooses the optional posts columns to keep; the required ones -- id,
    md5, rating, tags, file_ext, score -- are always written, so any export can be
    built into a database. ``blank`` lists columns the source holds no values for, so a
    database built from the export knows them as blank rather than merely empty.
    """

    def __init__(
        self,
        directory: str | os.PathLike[str],
        site: Site | str,
        *,
        source: dict[str, Any] | None = None,
        format: ExportFormat = "parquet",
        columns: Iterable[str] | None = None,
        blank: Iterable[str] = (),
        resume: Manifest | None = None,
        replace: bool = False,
    ) -> None:
        from .sites import get_site

        self.directory = Path(directory)
        self.site = get_site(site)
        if format not in ("parquet", "csv"):
            raise ConfigError(
                msg("unknown export format {format!r}; parquet or csv", format=format),
                field_path=("format",),
                input_value=format,
            )
        self.format = format
        self.columns = _post_columns(columns)
        self.blank = [c for c in dict.fromkeys(blank) if c in self.columns]
        if resume is None:
            _claim(self.directory, replace)
            self.manifest = Manifest(
                site=self.site.name, source=dict(source or {}), format=format, created_at=_now()
            )
            self._parts = 0
            self._rows = 0
        else:
            self.manifest = resume
            entry = resume.tables.get("posts", {})
            self._parts = len(entry.get("files", []))
            self._rows = int(entry.get("rows", 0))
            self.columns = list(entry.get("columns", self.columns))
            self.blank = list(entry.get("blank", self.blank))
        self._ids: tuple[int | None, int | None] = (
            (resume.min_id, resume.max_id) if resume else (None, None)
        )

    # -- posts --------------------------------------------------------------------

    def add_posts(self, frame: pl.DataFrame) -> int:
        """Write one part of posts (canonical columns, tags as names); returns rows."""
        if frame.is_empty():
            return 0
        part = canonical(frame, "posts", self.columns)
        if ESTIMATED in frame.columns and "created_at" in self.columns:
            part = part.with_columns(frame[ESTIMATED].cast(pl.Boolean))
        if self.format == "parquet":
            ensure_dirs(self.directory / "posts")
            name = f"posts/part-{self._parts:05d}.parquet"
            part.write_parquet(self.directory / name, compression="zstd", statistics=True)
        else:
            name = "posts.csv"
            target = self.directory / name
            ensure_dirs(self.directory)
            first = not target.exists()
            with open(target, "a" if not first else "w", encoding="utf-8", newline="") as handle:
                _csv_frame(part, "posts").write_csv(handle, include_header=first)
        files = self.manifest.tables.setdefault("posts", {}).setdefault("files", [])
        if name not in files:
            files.append(name)
        self._parts += 1
        self._rows += part.height
        # An id column holds whole numbers; polars types its minimum as any scalar.
        low, high = int(part["id"].min()), int(part["id"].max())  # type: ignore[arg-type]
        old_low, old_high = self._ids
        self._ids = (
            low if old_low is None else min(old_low, low),
            high if old_high is None else max(old_high, high),
        )
        return part.height

    # -- the small tables ---------------------------------------------------------

    def write_table(self, name: str, frame: pl.DataFrame | None) -> int:
        """Write tags, pools or tag aliases whole (replacing any earlier copy)."""
        if name not in SMALL_TABLES:
            raise ConfigError(
                msg(
                    "unknown table {name!r}; one of {small_tables}",
                    name=name,
                    small_tables=", ".join(SMALL_TABLES),
                ),
                field_path=("table",),
                input_value=name,
            )
        if frame is None:
            self.manifest.tables.pop(name, None)
            return 0
        table = canonical(frame, name)
        ensure_dirs(self.directory)
        file_name = f"{name}.{self.format}"
        target = self.directory / file_name
        if self.format == "parquet":
            table.write_parquet(target, compression="zstd", statistics=True)
        else:
            with open(target, "w", encoding="utf-8", newline="") as handle:
                _csv_frame(table, name).write_csv(handle)
        self.manifest.tables[name] = {
            "files": [file_name],
            "rows": table.height,
            "columns": list(table.columns),
        }
        return table.height

    def write_extra(self, name: str, frame: pl.DataFrame) -> int:
        """Write one of the site's extra tables whole, as Parquet whatever the format:
        it is kept for an extension as it is, typed as the site declares it."""
        file_name = f"{EXTRA_DIR}/{name}.parquet"
        ensure_dirs(self.directory / EXTRA_DIR)
        frame.write_parquet(self.directory / file_name, compression="zstd", statistics=True)
        self.manifest.tables[f"{EXTRA_DIR}/{name}"] = {
            "files": [file_name],
            "rows": frame.height,
            "columns": list(frame.columns),
        }
        return frame.height

    def finish(self, **updates: Any) -> Manifest:
        """Record the posts table and anything in ``updates``; write the manifest."""
        entry = self.manifest.tables.setdefault("posts", {"files": []})
        entry.update({"rows": self._rows, "columns": list(self.columns), "blank": list(self.blank)})
        self.manifest.min_id, self.manifest.max_id = self._ids
        self.manifest.updated_at = _now()
        for key, value in updates.items():
            if not hasattr(self.manifest, key):
                raise ConfigError(msg("no manifest field {key!r}", key=key), field_path=(key,))
            setattr(self.manifest, key, value)
        ensure_dirs(self.directory)
        self.manifest.save(self.directory)
        return self.manifest


def _post_columns(columns: Iterable[str] | None) -> list[str]:
    canon = list(schema.POSTS)
    if columns is None:
        return canon
    chosen = set(columns)
    unknown = sorted(chosen - set(canon))
    if unknown:
        raise ConfigError(
            msg(
                "unknown posts columns {unknown}; canonical: {canon}",
                unknown=unknown,
                canon=", ".join(canon),
            ),
            field_path=("columns",),
            input_value=unknown,
        )
    chosen |= set(schema.required("posts"))
    return [c for c in canon if c in chosen]


def _claim(directory: Path, replace: bool) -> None:
    """Refuse to mix a new export into an old one's files."""
    if not directory.exists():
        return
    if not directory.is_dir():
        raise ConfigError(
            msg("{directory} exists and is not a directory", directory=directory),
            field_path=("directory",),
            input_value=str(directory),
        )
    present = [p for p in directory.iterdir()]
    if not present:
        return
    ours = (directory / MANIFEST_NAME).exists() or (directory / "posts").is_dir()
    if not replace or not ours:
        raise ConfigError(
            msg(
                "{directory} is not empty; choose a new directory, or replace this export",
                directory=directory,
            )
            if ours
            else msg("{directory} is not empty; choose a new directory", directory=directory),
            field_path=("directory",),
            input_value=str(directory),
        )
    for name in (
        MANIFEST_NAME,
        "posts.csv",
        *(f"{t}.{ext}" for t in SMALL_TABLES for ext in ("parquet", "csv")),
    ):
        (directory / name).unlink(missing_ok=True)
    posts = directory / "posts"
    if posts.is_dir():
        for part in posts.glob("part-*.parquet"):
            part.unlink()
    extra = directory / EXTRA_DIR
    if extra.is_dir():
        for table in extra.glob("*.parquet"):
            table.unlink()


# --------------------------------------------------------------------- the readers


def read_table(
    directory: str | os.PathLike[str], manifest: Manifest, name: str
) -> pl.DataFrame | None:
    """A small table (tags, pools, tag_aliases) as canonical typed columns; None if the
    export has none."""
    entry = manifest.tables.get(name)
    if not entry or not entry.get("files"):
        return None
    path = Path(directory) / entry["files"][0]
    if not path.exists():
        raise MalformedExportError(
            msg("the export lists {name}, which is missing", name=path.name), path=str(path)
        )
    if manifest.format == "csv":
        return _from_csv_text(_read_csv_text(path), name)
    return canonical(pl.read_parquet(path), name)


def extra_tables(manifest: Manifest) -> list[str]:
    """The extra tables an export holds, by name."""
    prefix = f"{EXTRA_DIR}/"
    return sorted(k[len(prefix) :] for k in manifest.tables if k.startswith(prefix))


def read_extra(
    directory: str | os.PathLike[str], manifest: Manifest, name: str
) -> pl.DataFrame | None:
    """One of the export's extra tables as written; None if it has none."""
    entry = manifest.tables.get(f"{EXTRA_DIR}/{name}")
    if not entry or not entry.get("files"):
        return None
    path = Path(directory) / entry["files"][0]
    if not path.exists():
        raise MalformedExportError(
            msg("the export lists {name}, which is missing", name=path.name), path=str(path)
        )
    return pl.read_parquet(path)


def iter_posts(
    directory: str | os.PathLike[str], manifest: Manifest, *, batch_rows: int = 100_000
) -> Iterator[pl.DataFrame]:
    """The export's posts, a batch at a time, as canonical typed columns (tags as
    names), so memory follows ``batch_rows`` rather than the export."""
    entry = manifest.tables.get("posts", {})
    root = Path(directory)
    for name in entry.get("files", []):
        path = root / name
        if not path.exists():
            raise MalformedExportError(
                msg("the export lists {name}, which is missing", name=name), path=str(path)
            )
        if manifest.format == "csv":
            from .csv_stream import iter_csv_batches

            for batch in iter_csv_batches(
                path, lambda header: (header, header), batch_rows=batch_rows
            ):
                yield _with_estimated(_from_csv_text(batch, "posts"), batch, text=True)
            continue
        scanned = pl.scan_parquet(path)
        total = scanned.select(pl.len()).collect().item()
        for start in range(0, total, batch_rows):
            raw = scanned.slice(start, batch_rows).collect()
            yield _with_estimated(canonical(raw, "posts"), raw)


def _with_estimated(
    frame: pl.DataFrame, source: pl.DataFrame, *, text: bool = False
) -> pl.DataFrame:
    if ESTIMATED not in source.columns:
        return frame
    flags = source[ESTIMATED]
    if text:
        flags = flags.str.strip_chars().replace_strict(
            {"t": True, "f": False}, default=None, return_dtype=pl.Boolean
        )
    return frame.with_columns(flags.cast(pl.Boolean).alias(ESTIMATED))


def _read_csv_text(path: Path) -> pl.DataFrame:
    from .csv_stream import iter_csv_batches

    batches = list(iter_csv_batches(path, lambda header: (header, header)))
    return pl.concat(batches) if batches else pl.DataFrame()


def export_size(directory: str | os.PathLike[str]) -> int:
    """The bytes the export in ``directory`` takes on disk."""
    root = Path(directory)
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


__all__ = [
    "ExportWriter",
    "FORMAT",
    "MANIFEST_NAME",
    "Manifest",
    "VERSION",
    "canonical",
    "extra_tables",
    "iter_posts",
    "read_extra",
    "read_manifest",
    "read_table",
]
