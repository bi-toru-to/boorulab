"""A site's export files: what the site lists, and what a workspace still needs of them.

Some sites publish their whole catalogue as export files and say which in a list
(:class:`~boorulab.sites.ExportList` in the site's profile; e621's is
``/db_exports.json``). :func:`list_exports` asks for that list, once, and
:func:`plan_exports` says which files a workspace lacks, where each would go and how
much room they and the build need. Nothing here runs unless a user asks for it.

An export file holds each post's tags and details as they were when the site wrote
it. It holds no image and no video: those reach the disk only when posts are saved.

The list is read as untrusted data, whoever serves it:

* an entry counts only when it names a table the site's profile reads, so a table
  nothing reads (e621 lists one of 10 GB) is never fetched;
* its file is saved under a name made here from the table and the date,
  ``posts-2026-12-17.csv.gz``, never under a name the list gives;
* its address must be https, on the list's own host or one the profile names;
* the list is asked for without the account's key, which a list of public files has
  no use for.
"""

from __future__ import annotations

import datetime as _dt
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

from .._aio import blocking
from ..db.common import POSTS_BUILD_ROOM
from ..db.resolve import (
    EXPORT_KINDS,
    db_status,
    export_files,
    exports_in,
    file_key,
    find_export,
    has_date,
    same_file,
)
from ..errors import ApiError, ConfigError, NotEnoughSpaceError, StateError
from ..events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from ..file_lock import try_lock
from ..i18n import msg
from ..json_paths import get_path
from ..paths import free_space, retry_while_blocked
from ..units import GB, size_text

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.tables import ExportList

log = logging.getLogger(__name__)

__all__ = [
    "ExportDownload",
    "ExportListing",
    "ExportPlan",
    "PlannedExport",
    "RemoteExport",
    "download_exports",
    "download_exports_async",
    "list_exports",
    "list_exports_async",
    "plan_exports",
    "plan_exports_async",
    "what_a_database_holds",
]

#: The file that marks a workspace as having a download of export files under way.
LOCK_NAME = ".export-download.lock"

#: How long a checksum of each kind is, in hex digits.
_HEX_DIGITS = {"sha256": 64, "md5": 32}


def what_a_database_holds(date: str | None = None) -> str:
    """The one sentence said wherever a user chooses to get a site's exports: what a
    database holds and what it does not. ``date`` is the exports' date."""
    if date:
        return msg(
            "A database holds each post's tags and details as they were on {date}. It holds no images or videos: those are downloaded only when you save posts.",
            date=date,
        )
    return msg(
        "A database holds each post's tags and details as they were when the site wrote its exports. It holds no images or videos: those are downloaded only when you save posts."
    )


@dataclass(frozen=True, slots=True)
class RemoteExport:
    """One export file a site lists, for a table BooruLab reads."""

    #: The table it builds: ``posts``, ``tags``, or an extra table's name.
    table: str
    #: The table's file-name stem in the site's profile.
    stem: str
    url: str
    #: Its size in bytes, or None when the list does not say.
    size: int | None
    #: Its checksum in lower-case hex, or None when the list gives none.
    checksum: str | None
    checksum_kind: str
    #: When the site wrote it, as the list says it, or None.
    updated: str | None
    #: The date in its file name: the day the site wrote it, by the site's own clock.
    date: str

    @property
    def file_name(self) -> str:
        """The name the file is saved under, which the build reads the date from."""
        return f"{self.stem}-{self.date}.csv.gz"

    def as_dict(self) -> dict[str, Any]:
        """The entry as plain values, for JSON."""
        return {
            "table": self.table,
            "file_name": self.file_name,
            "url": self.url,
            "size": self.size,
            "checksum": self.checksum,
            "checksum_kind": self.checksum_kind,
            "updated": self.updated,
            "date": self.date,
        }


@dataclass(frozen=True, slots=True)
class ExportListing:
    """What a site's export list said, read against the site's profile."""

    site: str
    #: The list's own address.
    address: str
    #: The files taken, by table.
    exports: dict[str, RemoteExport] = field(default_factory=dict)
    #: Tables whose entry was refused, and why.
    refused: dict[str, str] = field(default_factory=dict)
    #: Names the list has that no table of the profile reads.
    unread: tuple[str, ...] = ()
    #: The hosts a file may be on: the list's own, and those the profile names.
    hosts: tuple[str, ...] = ()


#: The tables a database cannot be built without.
NEEDED = ("posts", "tags")


def _stems(site: Site) -> dict[str, str]:
    """``{stem: table}`` for every export the site's profile, or an extension, reads."""
    stems: dict[str, str] = {}
    for kind in EXPORT_KINDS:
        spec = site.table_spec(kind)
        if spec is not None:
            stems[spec.stem] = kind
    for name, table in site.extra_tables().items():
        if table.stem is not None:
            stems.setdefault(table.stem, name)
    return stems


def _listed_sites() -> list[str]:
    from ..sites import SITES

    return sorted(site.name for site in SITES if site.export_list is not None)


def _export_list(site: Site) -> ExportList:
    if site.export_list is not None:
        return site.export_list
    others = _listed_sites()
    raise ConfigError(
        msg(
            "{title} lists no export files to download. Sites that do: {sites}. A search's posts can be fetched through its API with 'boorulab api fetch --site {name}'",
            title=site.title or site.name,
            sites=", ".join(others) or msg("none"),
            name=site.name,
        ),
        field_path=("site",),
        input_value=site.name,
    )


def _list_address(site: Site, spec: ExportList) -> str:
    if spec.path.startswith("/"):
        return site.api_spec().base_url + spec.path
    return spec.path


def _file_address(value: Any, list_url: Any, hosts: Iterable[str]) -> str:
    """``value`` as a file's address, or a ValueError saying why it is refused."""
    from yarl import URL

    if not isinstance(value, str) or not value.strip():
        raise ValueError(msg("it gives no address"))
    try:
        url = URL(value.strip())
    except ValueError:
        raise ValueError(msg("its address is not valid")) from None
    # Plain http only where the list itself is this computer's: the tests' stand-in.
    local = list_url.scheme == "http" and url.scheme == "http" and url.host == list_url.host
    if url.scheme != "https" and not local:
        raise ValueError(msg("its address is not https"))
    if url.user is not None or url.password is not None:
        raise ValueError(msg("its address holds a login"))
    host = (url.host or "").lower()
    if host != (list_url.host or "").lower() and host not in hosts:
        raise ValueError(
            msg(
                "its address is on {host}, which the site's profile does not name",
                host=host or "?",
            )
        )
    return str(url)


def _size(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(msg("its size is not a valid number"))
    if isinstance(value, str) and not value.isascii():
        raise ValueError(msg("its size is not a valid number"))
    try:
        size = int(value)
    except ValueError:
        raise ValueError(msg("its size is not a valid number")) from None
    if size < 0:
        raise ValueError(msg("its size is not a valid number"))
    return size


def _checksum(value: Any, kind: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(
        rf"[0-9a-fA-F]{{{_HEX_DIGITS[kind]}}}", value.strip()
    ):
        raise ValueError(msg("its checksum is not a valid {kind} checksum", kind=kind))
    return value.strip().lower()


def _date(value: Any, today: str) -> tuple[str | None, str]:
    """``(the time as given, the date for the file's name)``. The date is the site's
    own: 23:50 at -05:00 on the 17th is the 17th, whatever the day is here."""
    if value is None:
        return None, today
    if not isinstance(value, str):
        raise ValueError(msg("its date and time are not valid"))
    try:
        when = _dt.datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(msg("its date and time are not valid")) from None
    return value.strip(), when.date().isoformat()


def read_listing(site: Site, answer: Any, *, today: str | None = None) -> ExportListing:
    """The export list ``answer``, as ``site``'s profile reads it. ``today`` dates a
    file whose entry gives no time (by default, today in UTC)."""
    from yarl import URL

    spec = _export_list(site)
    address = _list_address(site, spec)
    items = get_path(answer, spec.items) if spec.items else answer
    if not isinstance(items, list):
        raise ApiError(
            msg(
                "{name}'s export list is not the list of files its profile describes",
                name=site.name,
            ),
            site=site.name,
            endpoint=spec.path,
        )
    today = today or _dt.datetime.now(_dt.timezone.utc).date().isoformat()
    stems = _stems(site)
    list_url = URL(address)
    exports: dict[str, RemoteExport] = {}
    refused: dict[str, str] = {}
    unread: list[str] = []
    for entry in items:
        if not isinstance(entry, Mapping):
            continue
        name = entry.get(spec.name)
        if not isinstance(name, str) or name not in stems:
            if isinstance(name, str):
                unread.append(name)
            continue
        table = stems[name]
        if table in exports or table in refused:
            continue  # listed twice: the first stands
        try:
            updated, date = _date(entry.get(spec.updated) if spec.updated else None, today)
            exports[table] = RemoteExport(
                table=table,
                stem=name,
                url=_file_address(entry.get(spec.url), list_url, spec.hosts),
                size=_size(entry.get(spec.size) if spec.size else None),
                checksum=_checksum(
                    entry.get(spec.checksum) if spec.checksum else None, spec.checksum_kind
                ),
                checksum_kind=spec.checksum_kind,
                updated=updated,
                date=date,
            )
        except ValueError as why:
            refused[table] = str(why)
    return ExportListing(
        site=site.name,
        address=address,
        exports=exports,
        refused=refused,
        unread=tuple(sorted(set(unread))),
        hosts=tuple(dict.fromkeys(((list_url.host or "").lower(), *spec.hosts))),
    )


async def list_exports_async(
    site: Site | str | None = None,
    *,
    rate: float | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    session: Any = None,
    max_retry_after: float = 300.0,
) -> ExportListing:
    """Ask ``site`` for the list of its export files: one request, without the
    account's key.

    ``site`` is a name, a Site, or None for the default site. ``rate`` lowers the
    site's requests a second. ``max_retry_after`` is the longest wait, in seconds, the
    site may ask for: for a longer one an ApiError says until when, at once. A site whose
    profile names no list raises a ConfigError that says which sites have one.
    """
    from ..sites import get_site
    from .client import ApiClient

    site = get_site(site)
    spec = _export_list(site)
    async with ApiClient(
        site,
        None,
        rate=rate,
        reporter=reporter,
        cancel=cancel,
        session=session,
        max_retry_after=max_retry_after,
    ) as client:
        answer = await client.request(spec.path)
    return read_listing(site, answer)


list_exports = blocking(list_exports_async)


@dataclass(frozen=True, slots=True)
class PlannedExport:
    """One listed file, and what a workspace has of it."""

    remote: RemoteExport
    #: Where the file goes, or is.
    target: Path
    #: Whether a file of that name, and that size where the list gives one, is there.
    present: bool
    #: Bytes of it an earlier try saved, in the part beside where it goes.
    saved: int = 0

    def as_dict(self) -> dict[str, Any]:
        """The file as plain values, for JSON."""
        return {
            **self.remote.as_dict(),
            "target": str(self.target),
            "present": self.present,
            "saved": self.saved,
        }


@dataclass(frozen=True)
class ExportPlan:
    """Which of a site's export files a workspace lacks, and what getting them takes."""

    root: Path
    site: str
    title: str
    #: The list's own address.
    address: str
    files: tuple[PlannedExport, ...]
    #: Tables asked for that the list does not have.
    missing: tuple[str, ...] = ()
    #: Tables asked for whose entry was refused, and why.
    refused: Mapping[str, str] = field(default_factory=dict)
    #: Names the list has that nothing here reads.
    unread: tuple[str, ...] = ()
    #: Whether a build follows, which needs room of its own.
    build: bool = False
    #: Bytes free where the workspace is.
    free: int = 0
    #: The hosts a file may be on, and so the only ones a redirect may lead to.
    hosts: tuple[str, ...] = ()

    @property
    def to_fetch(self) -> tuple[PlannedExport, ...]:
        """The files the workspace lacks."""
        return tuple(f for f in self.files if not f.present)

    @property
    def download_bytes(self) -> int:
        """The bytes still to download, as far as the list gives sizes."""
        return sum(f.remote.size or 0 for f in self.to_fetch)

    @property
    def saved_bytes(self) -> int:
        """The bytes of those files an earlier try saved. They have their room already:
        a part carried on keeps it, and one that is dropped gives it back first."""
        return sum(f.saved for f in self.to_fetch)

    @property
    def unsized(self) -> tuple[str, ...]:
        """The tables to download whose size the list does not give."""
        return tuple(f.remote.table for f in self.to_fetch if f.remote.size is None)

    @property
    def build_bytes(self) -> int:
        """The room the build needs beside the files: what reading the posts takes,
        when the posts are among the files to download. Posts already here are the
        build's own to ask room for, if it has to read them again."""
        if not self.build:
            return 0
        posts = next((f for f in self.to_fetch if f.remote.table == "posts"), None)
        if posts is None or posts.remote.size is None:
            return 0
        return int(posts.remote.size * POSTS_BUILD_ROOM)

    @property
    def needed(self) -> int:
        """Bytes of room the downloads and the build need together, beyond what an
        earlier try's parts hold already."""
        return max(0, self.download_bytes - self.saved_bytes) + self.build_bytes

    @property
    def date(self) -> str | None:
        """The exports' date: the posts file's, else the newest among the files."""
        for f in self.files:
            if f.remote.table == "posts":
                return f.remote.date
        return max((f.remote.date for f in self.files), default=None)

    @property
    def mixed_dates(self) -> bool:
        """Whether the posts and the tags are of different days: the list was read
        while the site was writing the day's files."""
        dates = {f.remote.date for f in self.files if f.remote.table in ("posts", "tags")}
        return len(dates) > 1

    def require_space(self) -> None:
        """Raise a NotEnoughSpaceError when the disk cannot hold the files and the build."""
        if self.free < self.needed:
            raise NotEnoughSpaceError(
                msg(
                    "not enough free space for the export files: need about {needed:.1f} GB, {available:.1f} GB available at {path}",
                    needed=self.needed / GB,
                    available=self.free / GB,
                    path=self.root,
                ),
                needed=self.needed,
                free=self.free,
                path=str(self.root),
            )

    def as_dict(self) -> dict[str, Any]:
        """The plan as plain values, for JSON."""
        return {
            "root": str(self.root),
            "site": self.site,
            "title": self.title,
            "address": self.address,
            "date": self.date,
            "files": [f.as_dict() for f in self.files],
            "missing": list(self.missing),
            "refused": dict(self.refused),
            "unread": list(self.unread),
            "build": self.build,
            "download_bytes": self.download_bytes,
            "saved_bytes": self.saved_bytes,
            "unsized": list(self.unsized),
            "build_bytes": self.build_bytes,
            "needed": self.needed,
            "free": self.free,
            "enough_space": self.free >= self.needed,
            "mixed_dates": self.mixed_dates,
            "holds": what_a_database_holds(self.date),
        }

    def lines(self) -> list[str]:
        """The plan as the lines ``boorulab db download --dry-run`` prints."""
        out = [f"workspace: {self.root}", f"site: {self.site}", ""]
        out.append(f"export files {self.title} lists ({self.address}):")
        wide = max((len(f.remote.table) for f in self.files), default=5)
        for f in self.files:
            size = size_text(f.remote.size) if f.remote.size is not None else "size not given"
            state = "already here" if f.present else "to download"
            out.append(f"  {f.remote.table:<{wide}} {size:>12}  {f.remote.date}  {state}")
            out.append(f"      from {f.remote.url}")
            out.append(f"      as   {f.target}")
        if not self.files:
            out.append("  none of the tables asked for")
        for table in self.missing:
            out.append(f"  {table:<{wide}} not in the list")
        for table, why in self.refused.items():
            out.append(f"  {table:<{wide}} refused: {why}")
        if self.unread:
            out += ["", f"also listed, and read by nothing here: {', '.join(self.unread)}"]
        out.append("")
        if self.mixed_dates:
            out.append(
                "note: the posts and the tags are of different days. The site may be "
                "writing today's files; asking again later gives one day's set."
            )
        fetch = self.to_fetch
        if not fetch:
            out.append("nothing to download: every listed file is already here.")
        else:
            count = f"{len(fetch)} file" + ("" if len(fetch) == 1 else "s")
            unsized = f", and {', '.join(self.unsized)} of a size not given" if self.unsized else ""
            saved = (
                f", {size_text(self.saved_bytes)} of it saved by an earlier try"
                if self.saved_bytes
                else ""
            )
            out.append(
                f"to download: {size_text(self.download_bytes)} of export files "
                f"in {count}{saved}{unsized}"
            )
            rest = max(0, self.download_bytes - self.saved_bytes)
            room = (
                f" ({size_text(rest)} of export files, {size_text(self.build_bytes)} for the build)"
                if self.build_bytes
                else ""
            )
            out.append(
                f"space: needs about {size_text(self.needed)}{room}; "
                f"{size_text(self.free)} free at {self.root}"
            )
            if self.free < self.needed:
                out.append("NOT ENOUGH SPACE for these files" + (" and the build" if room else ""))
        out += ["", what_a_database_holds(self.date)]
        return out


def _saved(target: Path, remote: RemoteExport) -> int:
    """The bytes an earlier try saved of the file that goes to ``target``."""
    from ..download.single import part_of

    try:
        size = part_of(target).stat().st_size
    except OSError:
        return 0
    return size if remote.size is None else min(size, remote.size)


def _site_of(root: Path, site: Site | str | None) -> Site:
    """The site named, else the one the workspace's database was built from, else the
    default site."""
    from ..sites import get_site

    if site is not None:
        return get_site(site)
    recorded = db_status(root).site if (root / "db").is_dir() else ""
    return get_site(recorded or None)


def _wanted(site: Site, tables: Iterable[str] | None) -> list[str]:
    known = list(_stems(site).values())
    if tables is None:
        return known
    wanted = [t.strip() for t in tables if t.strip()]
    unknown = [t for t in wanted if t not in known]
    if unknown:
        raise ConfigError(
            msg(
                "{title} has no export of {unknown}; its tables are {known}",
                title=site.title or site.name,
                unknown=", ".join(unknown),
                known=", ".join(known),
            ),
            field_path=("tables",),
            input_value=unknown,
        )
    return list(dict.fromkeys(wanted))


def _place(root: Path, remote: RemoteExport) -> tuple[Path, bool]:
    """Where ``remote`` goes in the workspace, and whether it is there already.

    The build reads the first folder that has any export of a table, and no other. So
    the file is there only when that folder has it: under the name it would be saved
    as, of the listed size where the list gives one; or, downloaded by hand, under the
    site's own undated name and of exactly the listed size, where that is the file the
    build would read, and not under an older day's name. The same file in a folder the
    build passes over is not there: a new one goes beside the table's export, and into
    the workspace's folder where the table has none."""
    current = find_export(root, remote.table, remote.stem)
    folder = current.path.parent if current is not None else root
    dated = folder / remote.file_name
    # Beside a file with no date in its name the build reads whichever was written
    # last, dated or not. Where that is another file than the listed one, the listed
    # one is passed over: downloaded again, it is the last written, and the one the
    # build reads. (Where every name has its date the build goes by the dates, and
    # reads the listed file or a newer one.)
    # Which file is which is asked of the disk, never of the names: one file may be
    # in the folder under two (a link beside it).
    passed_over = (
        current is not None
        and not same_file(current.path, dated)
        # Looked for in the folder as it is named: it may be a link to another place.
        and any(not has_date(path) for path in exports_in(folder, remote.stem))
    )
    if (
        dated.is_file()
        and not passed_over
        and (remote.size is None or dated.stat().st_size == remote.size)
    ):
        return dated, True
    by_hand = folder / f"{remote.stem}.csv.gz"
    if (
        remote.size is not None
        and current is not None
        and same_file(current.path, by_hand)
        # The build dates the database by the name it reads the file under. Where that
        # is an older day's name leading to this file, the database would be given that
        # day: downloaded under its own date, it is the last written, and the one read.
        and (current.date is None or current.date >= remote.date)
        and by_hand.stat().st_size == remote.size
    ):
        return by_hand, True
    return dated, False


def tables_held(root: str | Path, site: Site | str | None = None) -> list[str]:
    """The tables of ``site`` an update of the workspace at ``root`` keeps up to date:
    those it has an export file of, those its database was built with (the export files
    may have been deleted since), and the posts and the tags, which every database
    needs. A table left out when the database was built stays out."""
    from ..db.common import BuildReport
    from ..paths import DbPaths

    root = Path(root).resolve()
    site = _site_of(root, site)
    meta = DbPaths.of(root).meta
    built = set(BuildReport.load(meta).exports) if meta.exists() else set()
    return [
        table
        for stem, table in _stems(site).items()
        if table in NEEDED or table in built or find_export(root, table, stem) is not None
    ]


async def plan_exports_async(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = False,
    listing: ExportListing | None = None,
    rate: float | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> ExportPlan:
    """Which of ``site``'s export files the workspace at ``root`` lacks, where each
    would go, and the room they need. It asks the site for its list (one request)
    unless ``listing`` is given, and downloads nothing.

    ``site`` is a name or a Site; None is the site the workspace's database was built
    from, else the default site. ``tables`` narrows the plan to those tables: by
    default, every table the site's profile and the enabled extensions read. ``build``
    adds the room a build of the posts needs. ``rate`` is how many requests a second
    the list may be asked at, at most the site's own limit.

    A file counts as here when one of its name, and of its size where the list gives
    it, is in the folder the build reads that table from. Naming a table the site has
    no export of raises a ConfigError.
    """
    root = Path(root).resolve()
    site = _site_of(root, site)
    wanted = _wanted(site, tables)
    if listing is None:
        listing = await list_exports_async(site, rate=rate, reporter=reporter, cancel=cancel)
    files = []
    for table in wanted:
        remote = listing.exports.get(table)
        if remote is not None:
            target, present = _place(root, remote)
            saved = 0 if present else _saved(target, remote)
            files.append(PlannedExport(remote=remote, target=target, present=present, saved=saved))
    return ExportPlan(
        root=root,
        site=site.name,
        title=site.title or site.name,
        address=listing.address,
        files=tuple(files),
        missing=tuple(t for t in wanted if t not in listing.exports and t not in listing.refused),
        refused={t: why for t, why in listing.refused.items() if t in wanted},
        unread=listing.unread,
        build=build,
        free=free_space(root),
        hosts=listing.hosts,
    )


plan_exports = blocking(plan_exports_async)


class _Lock:
    """One download of export files at a time in a workspace, whichever program runs
    it: two would write the same part. Held by the system, so a program that died
    holds nothing (:mod:`boorulab.file_lock`). Unlike a ledger's, its file is deleted
    after: it stands among the user's own files, for the length of a download."""

    def __init__(self, root: Path) -> None:
        self.path = root / LOCK_NAME
        self._handle: Any = None

    def __enter__(self) -> _Lock:
        for _ in range(5):
            # On Windows a file its last holder is just deleting can't be opened yet.
            handle = retry_while_blocked(lambda: open(self.path, "a+b"))
            if not try_lock(handle):
                handle.close()
                break
            if self._is_the_file(handle):
                self._handle = handle
                return self
            handle.close()  # locked a file its last holder had just deleted: once more
        raise StateError(
            msg(
                "export files are already being downloaded into {root}: wait for that to end, or stop it first",
                root=self.path.parent,
            )
        )

    def _is_the_file(self, handle: Any) -> bool:
        """Whether the file locked is still the one at the path."""
        try:
            return os.path.samestat(os.fstat(handle.fileno()), os.stat(self.path))
        except OSError:
            return False

    def __exit__(self, *exc: object) -> None:
        if sys.platform != "win32":
            # While still held, so that whoever locks next locks a new file.
            self.path.unlink(missing_ok=True)
        self._handle.close()
        if sys.platform == "win32":
            try:
                self.path.unlink()
            except OSError:  # another download opened it in between: theirs now
                pass


@dataclass(frozen=True)
class ExportDownload:
    """What a download of a site's export files did."""

    plan: ExportPlan
    #: The files fetched, as they are now named.
    fetched: tuple[Path, ...] = ()
    #: Bytes fetched by this run.
    bytes: int = 0
    #: Tables whose file was carried on from an earlier try's part.
    carried_on: tuple[str, ...] = ()
    #: Tables whose earlier part was of another file, and was fetched from the start.
    started_over: tuple[str, ...] = ()
    #: Other export files of the same tables in the workspace, and their size.
    older: tuple[Path, ...] = ()
    older_bytes: int = 0
    #: Whether those were deleted, but for any in ``left``.
    removed: bool = False
    #: Those that could not be deleted, as another program has them open or they are
    #: read-only, and their size.
    left: tuple[Path, ...] = ()
    left_bytes: int = 0

    def as_dict(self) -> dict[str, Any]:
        """What was done as plain values, for JSON."""
        return {
            "plan": self.plan.as_dict(),
            "fetched": [str(p) for p in self.fetched],
            "bytes": self.bytes,
            "carried_on": list(self.carried_on),
            "started_over": list(self.started_over),
            "older": [str(p) for p in self.older],
            "older_bytes": self.older_bytes,
            "removed": self.removed,
            "left": [str(p) for p in self.left],
            "left_bytes": self.left_bytes,
        }

    def describe(self) -> str:
        """What happened, as the lines ``boorulab db download`` prints."""
        out = []
        if self.fetched:
            count = f"{len(self.fetched)} export file" + ("" if len(self.fetched) == 1 else "s")
            out.append(f"downloaded {count}, {size_text(self.bytes)}, into {self.plan.root}")
        else:
            out.append("nothing to download: every listed file is already here.")
        if self.carried_on:
            out.append(f"carried on from an earlier try: {', '.join(self.carried_on)}")
        if self.started_over:
            out.append(
                "started from the beginning, as the site has replaced the file since "
                f"the earlier try: {', '.join(self.started_over)}"
            )
        if self.plan.missing:
            out.append(f"not in {self.plan.title}'s list: {', '.join(self.plan.missing)}")
        for table, why in self.plan.refused.items():
            out.append(
                f"{table} left out: {self.plan.title}'s list gives its file in a way "
                f"that is refused ({why})"
            )

        def files_of(paths: Sequence[Path]) -> str:
            return f"{len(paths)} older export file" + ("" if len(paths) == 1 else "s")

        if self.removed:
            gone = [path for path in self.older if path not in self.left]
            size = size_text(self.older_bytes - self.left_bytes)
            out.append(f"removed {files_of(gone)} of these tables, {size}")
            out += [f"  {path}" for path in gone]
        elif self.older and not self.left:
            out.append(
                f"{files_of(self.older)} of these tables take {size_text(self.older_bytes)}; "
                "--remove-older deletes them"
            )
            out += [f"  {path}" for path in self.older]
        if self.left:
            it, them = ("it", "it") if len(self.left) == 1 else ("they", "them")
            out.append(
                f"{files_of(self.left)} could not be deleted, {size_text(self.left_bytes)}: "
                f"another program may have {them} open, or {it} may be read-only"
            )
            out += [f"  {path}" for path in self.left]
        return "\n".join(out)


def _others(plan: ExportPlan) -> list[Path]:
    """The export files of the plan's tables that are not the ones it lists: what
    ``remove_older`` deletes.

    Two questions, answered in two ways. *Which to keep* is asked of the files on the
    disk: a path that leads to a listed file is kept, whatever it is called and however
    it gets there (the same folder under two names, a link to the file). *What to
    delete* is a path in the workspace: of a link, the link, never the file it points
    to, which may be one kept elsewhere. A name that two folder paths lead to, the
    folders being one place, is given once; two names of one file are both given.
    """
    keep = {f.target for f in plan.files} | {file_key(f.target) for f in plan.files}
    others: dict[Path, None] = {}
    seen: set[tuple[object, str]] = set()
    for f in plan.files:
        for path in export_files(plan.root, f.remote.stem):
            entry = (file_key(path.parent), path.name)
            if path in keep or file_key(path) in keep or entry in seen:
                continue
            seen.add(entry)
            others[path] = None
    return list(others)


async def download_exports_async(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = False,
    remove_older: bool = False,
    plan: ExportPlan | None = None,
    rate: float | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    session: Any = None,
) -> ExportDownload:
    """Download the export files of ``site`` that the workspace at ``root`` lacks.

    It brings each post's tags and details as they were when the site wrote the
    files, and no image or video. One file at a time, on one connection, each to a
    ``.part`` that a later run carries on from if the site still lists the same file,
    each checked against the list's size and checksum before it takes its name.

    ``site`` and ``tables`` are as :func:`plan_exports` takes them, and ``plan`` is a
    plan made already. ``build`` says a build follows, whose room is then asked for
    too. ``remove_older`` deletes the other export files of the same tables once the
    new ones are checked. A stop leaves the part being written, to be carried on.

    An entry the list gives in a way that is refused stops it when it is the posts' or
    the tags', or a table named in ``tables``; another table's is left out and said.

    Raises a NotEnoughSpaceError before anything is fetched when the disk cannot hold
    the files, an ApiError when a file cannot be had or is not the one listed, and a
    StateError when another download is running in the workspace.
    """
    import aiohttp

    from ..download.single import FetchError, WantedFile, fetch_file
    from ..sites import get_site
    from .client import ApiClient

    root = Path(root).resolve()
    if plan is None:
        plan = await plan_exports_async(
            root, site, tables=tables, build=build, rate=rate, reporter=reporter, cancel=cancel
        )
    site = get_site(plan.site)
    # A table asked for by name, or one no database is built without. Any other is
    # left out, and the report says so.
    stops = {t: why for t, why in plan.refused.items() if tables is not None or t in NEEDED}
    if stops:
        table, why = next(iter(stops.items()))
        raise ApiError(
            msg(
                "{title}'s export list gives its {table} file in a way that is refused: {why}",
                title=plan.title,
                table=table,
                why=why,
            ),
            site=plan.site,
            endpoint=plan.address,
        )
    if tables is not None and plan.missing:
        raise ApiError(
            msg(
                "{title}'s export list has no file for {tables}",
                title=plan.title,
                tables=", ".join(plan.missing),
            ),
            site=plan.site,
            endpoint=plan.address,
        )
    reporter = reporter or NullReporter()
    fetched: list[Path] = []
    carried_on: list[str] = []
    started_over: list[str] = []
    written = 0
    to_fetch = plan.to_fetch
    if to_fetch:
        plan.require_space()
        root.mkdir(parents=True, exist_ok=True)
        headers = {"User-Agent": ApiClient(site, None).user_agent(), "Accept-Encoding": "identity"}
        own = session is None
        if own:
            # No limit on the whole transfer, which takes as long as it takes; a limit
            # on silence, which is how a dead connection shows.
            session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=120),
                auto_decompress=False,
            )
        total = None if plan.unsized else plan.download_bytes
        try:
            with (
                _Lock(root),
                Stage(
                    msg("download the export files"),
                    reporter,
                    total=total,
                    unit=msg("bytes"),
                    cancel=cancel,
                ) as stage,
            ):
                for planned in to_fetch:
                    remote = planned.remote
                    seen = 0

                    def progress(done: int, name: str = remote.file_name) -> None:
                        nonlocal seen
                        stage.advance(done - seen, name)
                        seen = done

                    try:
                        result = await fetch_file(
                            session,
                            WantedFile(
                                url=remote.url,
                                target=planned.target,
                                size=remote.size,
                                checksum=remote.checksum,
                                checksum_kind=remote.checksum_kind,
                                hosts=frozenset(plan.hosts),
                            ),
                            headers=headers,
                            cancel=cancel,
                            progress=progress,
                        )
                    except FetchError as failed:
                        raise _not_fetched(plan, remote, failed) from None
                    fetched.append(planned.target)
                    written += result.written
                    if result.resumed:
                        carried_on.append(remote.table)
                    if result.restarted:
                        started_over.append(remote.table)
        finally:
            if own:
                await session.close()
    older = _others(plan)
    # A link takes no room itself, and a file of two names takes its room once.
    sizes = {file_key(p): p.stat().st_size for p in older if p.is_file() and not p.is_symlink()}
    older_bytes = sum(sizes.values())
    left: list[Path] = []
    if remove_older:
        cancel.check()  # stopped as the last file ended, it deletes nothing
        for path in older:
            try:
                path.unlink(missing_ok=True)  # of a link, the link alone
            except OSError as err:
                # The new files are here and checked: the build goes on without its room.
                log.info("the older export file %s stays: %s", path, err)
                left.append(path)
    stays = {file_key(p) for p in left if p.is_file() and not p.is_symlink()}
    return ExportDownload(
        plan=plan,
        fetched=tuple(fetched),
        bytes=written,
        carried_on=tuple(carried_on),
        started_over=tuple(started_over),
        older=tuple(older),
        older_bytes=older_bytes,
        removed=remove_older and len(left) < len(older),
        left=tuple(left),
        left_bytes=sum(sizes.get(key, 0) for key in stays),
    )


def _not_fetched(plan: ExportPlan, remote: RemoteExport, failed: Any) -> ApiError:
    if failed.changed:
        text = msg(
            "{title}'s {table} export is not the file its list describes ({why}). The site may have just replaced it: run this again",
            title=plan.title,
            table=remote.table,
            why=str(failed),
        )
    else:
        text = msg(
            "{title}'s {table} export could not be downloaded: {why}",
            title=plan.title,
            table=remote.table,
            why=str(failed),
        )
    return ApiError(text, site=plan.site, endpoint=remote.url)


download_exports = blocking(download_exports_async)
