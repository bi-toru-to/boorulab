"""Finding the export files in a workspace.

They are put there by ``boorulab db download``, where the site lists its exports
(:mod:`boorulab.api.site_exports`), or by hand. This module's only job is to work out
what is present and to say clearly what is missing -- it never downloads anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from ..errors import DbNotFoundError, NewerFormatError
from ..paths import DbPaths
from ..units import GB, MB
from typing import TYPE_CHECKING, Any, Mapping
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from .common import BuildReport

#: Where exports are looked for, relative to the workspace root, in order.
SEARCH_DIRS = (".", "samples", "db", "exports")

#: The exports a site may publish. Posts and tags are required; the rest optional.
EXPORT_KINDS = ("posts", "tags", "pools", "tag_aliases")
OPTIONAL_KINDS = ("pools", "tag_aliases")

#: Accepted spellings, most-preferred first. A date in the filename is normal
#: (``posts-2026-09-01.csv.gz``) but not required.
_PATTERNS = ("{kind}*.csv.gz", "{kind}*.csv")

_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


@dataclass(frozen=True, slots=True)
class Export:
    """One located export file."""

    kind: str
    path: Path
    compressed: bool

    @property
    def size(self) -> int:
        return self.path.stat().st_size

    @property
    def date(self) -> str | None:
        match = _DATE.search(self.path.name)
        return "-".join(match.groups()) if match else None


@dataclass(frozen=True, slots=True)
class DbFiles:
    """The exports found, and where their built parquet would go.

    Pools are optional: everything else works without them, and a pool query raises a
    specific error rather than this resolution failing.
    """

    paths: DbPaths
    posts: Export | None = None
    tags: Export | None = None
    pools: Export | None = None
    tag_aliases: Export | None = None
    #: The file-name stem each kind was looked for under -- the site's; by default
    #: the kind itself (posts-2026-09-01.csv.gz).
    stems: dict[str, str] = field(default_factory=dict)
    #: The extra tables' exports found, by table name (:mod:`boorulab.db.extra`).
    extra: dict[str, Export] = field(default_factory=dict)

    def require(self, *kinds: str, site: Site | None = None) -> None:
        """Raise if any named export is missing, naming what to download and where.
        ``site`` is the one the exports are of: where it lists them, the error names
        the command that downloads them."""
        missing = [kind for kind in kinds if getattr(self, kind) is None]
        if not missing:
            return
        stems = [self.stems.get(kind, kind) for kind in missing]
        wanted = ", ".join(f"{stem}-YYYY-MM-DD.csv.gz" for stem in stems)
        searched = ", ".join(str(self.paths.root / d) for d in SEARCH_DIRS)
        raise DbNotFoundError(
            msg(
                "missing export(s): {wanted}. 'boorulab db download --root {root} --build' downloads {title}'s export files and builds; or download them by hand and put them in one of: {searched}",
                wanted=wanted,
                root=self.paths.root,
                title=site.title or site.name,
                searched=searched,
            )
            if site is not None and site.export_list is not None
            else msg(
                "missing export(s): {wanted}. Download them by hand and put them in one of: {searched}",
                wanted=wanted,
                searched=searched,
            ),
            root=str(self.paths.root),
            patterns=tuple(f"{stem}*.csv.gz" for stem in stems),
        )


def _date_in(name: str) -> str:
    """The date in an export file's name, or "" where it has none."""
    found = _DATE.search(name)
    return found.group(0) if found else ""


def _newest(candidates: list[Path]) -> Path | None:
    """The newest export among ``candidates``: by the date in the file's name, then by
    when it was last written.

    A site may name its files without a date (e621's export page now serves
    ``posts.csv.gz``), and a folder may hold both kinds. A name's date and a file's
    time cannot be compared fairly: a file downloaded today may be yesterday's
    export. So where any candidate has no date in its name, the one written last is
    taken, which is the order they were downloaded in. Of names written at one time,
    as two names of one file are, the one of the latest date is taken.
    """
    if not candidates:
        return None
    if all(has_date(path) for path in candidates):
        return max(candidates, key=lambda p: (_date_in(p.name), p.stat().st_mtime))
    return max(candidates, key=lambda p: (p.stat().st_mtime, _date_in(p.name)))


def file_key(path: Path) -> object:
    """What says which file ``path`` leads to, links followed: two paths with one key
    are one file on the disk, however each is written (through a linked folder, a link
    to the file, another spelling of the folder). The system's own number for the file
    where it gives one, else the path with its links followed; a path that leads to no
    file has a key no file has."""
    try:
        stat = path.stat()
        if stat.st_ino:
            return (stat.st_dev, stat.st_ino)
    except OSError:
        pass
    try:
        return path.resolve()
    except (OSError, RuntimeError):  # a link that leads back to itself
        return path.absolute()


def same_file(one: Path, other: Path) -> bool:
    """Whether two paths lead to one file on the disk."""
    return file_key(one) == file_key(other)


def has_date(path: Path) -> bool:
    """Whether an export file's name carries its date (``posts-2026-12-17.csv.gz``)."""
    return _DATE.search(path.name) is not None


def _named(base: Path, stem: str, pattern: str) -> list[Path]:
    """The files in ``base`` that are exports of ``stem``, by one spelling."""
    found = sorted(base.glob(pattern.format(kind=stem)))
    # Guard against 'posts.csv.gz' also matching a 'posts_notes.csv.gz'. A link whose
    # file is gone is no export: there is nothing in it to read.
    return [p for p in found if p.name.split(".")[0].split("-")[0] == stem and p.is_file()]


def find_export(root: Path, kind: str, stem: str | None = None) -> Export | None:
    """Locate one export by kind (``posts``, ``tags`` or ``pools``), under its file
    stem -- the site's name for it, by default the kind itself."""
    stem = stem or kind
    for directory in SEARCH_DIRS:
        base = root / directory
        if not base.is_dir():
            continue
        chosen = _newest(exports_in(base, stem))
        if chosen is not None:
            return Export(kind=kind, path=chosen, compressed=chosen.suffix == ".gz")
    return None


def exports_in(base: Path, stem: str) -> list[Path]:
    """The export files of ``stem`` in the folder ``base`` that the build chooses among:
    the compressed ones, or the plain ones where it has none compressed. Their paths are
    as ``base`` is given, links not followed."""
    for pattern in _PATTERNS:
        found = _named(base, stem, pattern)
        if found:
            return found
    return []


def _sites_own_name(name: str, stem: str) -> bool:
    """Whether ``name`` is one an export file of ``stem`` is downloaded under: the site's
    own (``posts.csv.gz``), or that with its date, unpacked or not
    (``posts-2026-12-17.csv.gz``, ``posts-2026-12-17.csv``)."""
    dated = r"-\d{4}-\d{2}-\d{2}\.csv(\.gz)?"
    return re.fullmatch(rf"{re.escape(stem)}(\.csv\.gz|{dated})", name) is not None


def export_files(root: Path, stem: str) -> list[Path]:
    """Every export file of ``stem`` in the folders a build reads, whatever its date,
    each by its path in the workspace: a link is the link, never the file it points to,
    which may be one kept elsewhere.

    These are the files ``remove_older`` deletes, so the name must be one an export is
    downloaded under. A build also reads ``posts-my notes.csv`` or a plain ``posts.csv``
    as an export, but such a file may be someone's own: it is never listed here."""
    found: dict[Path, None] = {}
    for directory in SEARCH_DIRS:
        base = root / directory
        if base.is_dir():
            for pattern in _PATTERNS:
                named = _named(base, stem, pattern)
                found.update(dict.fromkeys(p for p in named if _sites_own_name(p.name, stem)))
    return list(found)


def resolve_db_files(root: str | Path, site: Site | str | None = None) -> DbFiles:
    """Find every export under a workspace root, by ``site``'s file names. Creates
    nothing. Without a site, the default site's (whose stems are the kinds)."""
    from ..sites import get_site

    site = get_site(site)
    paths = DbPaths.of(root)
    stems = {
        kind: spec.stem for kind in EXPORT_KINDS if (spec := site.table_spec(kind)) is not None
    }
    found = {
        name: find_export(paths.root, name, table.stem)
        for name, table in site.extra_tables().items()
        if table.stem is not None
    }
    return DbFiles(
        paths=paths,
        **{kind: find_export(paths.root, kind, stem) for kind, stem in stems.items()},
        stems=stems,
        extra={name: export for name, export in found.items() if export is not None},
    )


@dataclass
class DbStatus:
    """What a workspace has: its exports, the tables built from them, and whether they
    are current. ``boorulab db status`` prints it, and a UI can read it."""

    root: str
    exports: dict[str, dict[str, Any]]
    built: dict[str, dict[str, Any]]
    ready: bool
    missing: list[str]
    #: Exports that differ from the ones the database was built from, and those whose
    #: origin cannot be checked because the build predates fingerprints.
    stale: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    #: The site the database was built from, and anything worth saying about that.
    site: str = ""
    site_note: str = ""
    #: The BooruLab export the database was built from, when it was not built from the
    #: site's own exports (an API fetch, or another database's export).
    source: str = ""
    #: The date of the posts export the database was built from (``2026-12-17``), or
    #: "" where its name gave none: what the database holds is as of that day, whatever
    #: newer export files lie beside it.
    as_of: str = ""
    #: When posts newer than the exports were last added through the API (a UTC time,
    #: ISO), or "": the exports' own date says how old the rest is.
    topped_up: str = ""

    def lines(self) -> list[str]:
        """The status as the lines ``boorulab db status`` prints."""
        out = [f"workspace: {self.root}"]
        if self.site:
            out.append(f"site: {self.site}" + (f"  ({self.site_note})" if self.site_note else ""))
        if self.source:
            out += ["", f"built from a BooruLab export: {self.source}"]
        else:
            out += ["", "export files:"]
        extra = [kind for kind, info in self.exports.items() if info.get("extra")]
        kinds = () if self.source else (*EXPORT_KINDS, *extra)
        wide = max((len(kind) for kind in kinds), default=11)
        for kind in kinds:
            info = self.exports.get(kind)
            if info:
                size = (
                    f"{info['size'] / GB:.2f} GB"
                    if info["size"] > GB
                    else f"{info['size'] / MB:.1f} MB"
                )
                dated = f"  dated {info['date']}" if info["date"] else ""
                note = "  (extra, for extensions)" if info.get("extra") else ""
                out.append(f"  {kind:<{wide}} {size:>10}  {info['name']}{dated}{note}")
            elif kind in OPTIONAL_KINDS:
                out.append(f"  {kind:<{wide}} {'-':>10}  not found  (optional)")
            else:
                out.append(f"  {kind:<{wide}} {'-':>10}  not found  (REQUIRED)")

        out += ["", "built parquet:"]
        wide = max((len(name) for name in self.built), default=14)
        for name, info in self.built.items():
            if info["exists"]:
                size = f"{info['size'] / MB:.1f} MB"
                out.append(f"  {name:<{wide}} {size:>10}  {info['rows'] or '?'} rows")
            else:
                out.append(f"  {name:<{wide}} {'-':>10}  not built")

        out.append("")
        if self.as_of:
            out.append(f"the database holds tags and details as of {self.as_of}")
        if self.stale:
            out.append(
                f"OUT OF DATE: {', '.join(self.stale)} built from an older export; "
                "run 'boorulab db build' to rebuild"
            )
        if self.unverified:
            out.append(
                f"cannot tell whether {', '.join(self.unverified)} match the exports "
                "present (built before this was recorded); 'boorulab db build --force' "
                "makes it checkable"
            )
        if self.ready:
            out.append("ready to query.")
        else:
            out.append(f"not ready: run 'boorulab db build' ({', '.join(self.missing)})")
            lacking = not self.source and any(k not in self.exports for k in ("posts", "tags"))
            hint = _download_hint(self.root, self.site) if lacking else None
            if hint:
                out.append(hint)
        return out


def source_export(root: str | Path, notes: Mapping[str, Any]) -> str:
    """The BooruLab export the database at ``root`` was built from, or "".

    A build records the export folder's whole path. A workspace that was moved or copied
    holds its export under another path: the one of the same name in its own ``exports``,
    which is where a fetch puts it. That one is the export where the recorded folder is
    gone, and also where it still stands elsewhere and the workspace's own is of the same
    search: a copy is then updated from its own export, not from the first one's.
    """
    recorded = str(notes.get("source export", ""))
    if not recorded:
        return ""
    # The name is read as Windows reads a path, so either kind of slash ends a folder.
    own = Path(root) / "exports" / PureWindowsPath(recorded).name
    there = Path(recorded).is_dir()
    if there and same_folder(own, Path(recorded)):
        return recorded
    if not (own / "manifest.json").is_file():
        return recorded
    if there and not _of_the_same_search(own, notes.get("source")):
        return recorded
    return str(own)


def same_folder(one: Path, other: Path) -> bool:
    """Whether two paths name one folder, however each is written."""
    try:
        return one.resolve() == other.resolve()
    except OSError:
        return False


def _of_the_same_search(export: Path, source: Any) -> bool:
    """Whether the export in ``export`` is of the search a build recorded as ``source``."""
    from ..exchange import read_manifest

    if not isinstance(source, Mapping) or not source:
        return False
    try:
        found = read_manifest(export).source
    except Exception:  # noqa: BLE001 -- an export that does not read is not the one
        return False
    return all(found.get(key) == value for key, value in source.items())


def _as_of(built_from: Mapping[str, Any], exports: Mapping[str, Any]) -> str:
    """The date in the name of the posts export a database was built from. A build
    from before exports were recorded is taken to be of the posts export present."""
    identity = built_from.get("posts")
    if isinstance(identity, Mapping):
        match = _DATE.search(str(identity.get("name", "")))
        return "-".join(match.groups()) if match else ""
    return str((exports.get("posts") or {}).get("date") or "")


def _topped_up(notes: Mapping[str, Any]) -> str:
    """When the last top-up was, from a build's notes."""
    added = notes.get("appended")
    last = added[-1] if isinstance(added, list) and added else None
    return str(last.get("at", "")) if isinstance(last, dict) else ""


def _download_hint(root: str, site_name: str) -> str | None:
    """The command that downloads the missing exports, where the site lists them."""
    from ..sites import SITES, default_site

    site = SITES.lookup(site_name) if site_name in SITES else default_site()
    if site.export_list is None:
        return None
    return (
        f"'boorulab db download --root {root} --build' downloads the export files of "
        f"{site.title or site.name} that are missing here, and builds"
    )


def db_status(root: str | Path) -> DbStatus:
    """Everything ``db status`` prints, as data."""
    paths = DbPaths.of(root)
    recorded = _recorded_build(paths)
    site_name, site_note, site = _recorded_site(recorded)
    files = resolve_db_files(root, site)
    exports = {
        kind: {
            "name": export.path.name,
            "path": str(export.path),
            "size": export.size,
            "date": export.date,
            "compressed": export.compressed,
        }
        for kind in EXPORT_KINDS
        if (export := getattr(files, kind)) is not None
    }
    # The extra tables a site or an extension declares (boorulab.db.extra), after them.
    exports.update(
        {
            name: {
                "name": export.path.name,
                "path": str(export.path),
                "size": export.size,
                "date": export.date,
                "compressed": export.compressed,
                "extra": True,
            }
            for name, export in files.extra.items()
        }
    )
    meta = recorded.notes if recorded is not None else {}
    built = _built_tables(paths, meta)
    missing = [name for name in ("posts", "tags.parquet") if not built[name]["exists"]]
    source = source_export(paths.root, meta)
    stale, unverified = (
        ([], [])
        if source
        else _freshness(files, built, recorded.exports if recorded is not None else {})
    )
    return DbStatus(
        root=str(paths.root),
        exports=exports,
        built=built,
        ready=not missing,
        missing=missing,
        stale=stale,
        unverified=unverified,
        site=site_name if recorded is not None else "",
        site_note=site_note if recorded is not None else "",
        source=source,
        as_of=""
        if source or not built["posts"]["exists"]
        else _as_of(recorded.exports if recorded is not None else {}, exports),
        topped_up=_topped_up(meta),
    )


def _recorded_build(paths: DbPaths) -> BuildReport | None:
    """The last build's report, or None when there is none to read."""
    from .common import BuildReport

    if not paths.meta.exists():
        return None
    try:
        return BuildReport.load(paths.meta)
    except NewerFormatError:
        raise  # built by a newer BooruLab: not one to open
    except (ValueError, TypeError):  # an unreadable record of the build: none
        return None


#: The tables ``db status`` lists, by the names it lists them under.
_STATUS_TABLES = (
    ("posts", "posts"),
    ("tags.parquet", "tags"),
    ("pools.parquet", "pools"),
    ("pool_members", "pool_members"),
    ("pool_stats", "pool_stats"),
    ("tag_aliases.parquet", "tag_aliases"),
)


def _built_tables(paths: DbPaths, meta: dict) -> dict[str, dict[str, object]]:
    """Each table: whether it is built, its size, and its rows as the build recorded."""
    built: dict[str, dict[str, Any]] = {}
    for name, attr in _STATUS_TABLES:
        exists, size = _measure(getattr(paths, attr))
        built[name] = {
            "exists": exists,
            "size": size,
            "rows": meta.get(f"{name}_rows") or meta.get(f"{name}.parquet_rows"),
        }
    for path in sorted(paths.extra_dir.glob("*.parquet")) if paths.extra_dir.is_dir() else []:
        exists, size = _measure(path)
        built[f"extra/{path.stem}"] = {
            "exists": exists,
            "size": size,
            "rows": meta.get(f"{path.stem}.parquet_rows"),
        }
    return built


def _measure(path: Path) -> tuple[bool, int]:
    """Size and presence, for either a single parquet or a directory of parts."""
    if path.is_dir():
        files = list(path.glob("*.parquet"))
        return bool(files), sum(f.stat().st_size for f in files)
    return path.exists(), path.stat().st_size if path.exists() else 0


def _freshness(files: DbFiles, built: dict, built_from: dict) -> tuple[list[str], list[str]]:
    """The built tables whose export has changed since, and those built before exports
    were fingerprinted."""
    from .common import file_identity

    stale, unverified = [], []
    for kind, table in (
        ("tags", "tags.parquet"),
        ("posts", "posts"),
        ("pools", "pools.parquet"),
        ("tag_aliases", "tag_aliases.parquet"),
    ):
        export: Export | None = getattr(files, kind)
        if export is None or not built[table]["exists"]:
            continue
        identity = built_from.get(kind)
        if identity is None:
            unverified.append(kind)
        elif identity != file_identity(export.path):
            stale.append(kind)
    return stale, unverified


def _recorded_site(report: BuildReport | None) -> tuple[str, str, Site | None]:
    """``(name, note, Site or None)`` for the site a build recorded.

    A database built before sites were recorded came from e621, and is read as e621.
    A site that is recorded but not registered -- defined in a recipe this process has
    not imported -- is named, and the default site's file names are used to look.
    """
    from ..sites import SITES, UNRECORDED_SITE

    if report is None or not report.site:
        return UNRECORDED_SITE, "assumed: built before the site was recorded", None
    if report.site not in SITES:
        return report.site, "not registered in this process", None
    site = SITES.lookup(report.site)
    note = ""
    if report.site_fingerprint and report.site_fingerprint != site.fingerprint():
        note = "the profile has changed since the build"
    return report.site, note, site
