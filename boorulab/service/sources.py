"""The Sources operations: which databases the app opens, building them, keeping them
current by what their site offers, and the accounts those requests use.

Building, downloading a site's export files, fetching and updating are jobs. While one
runs, its database is closed (:meth:`Service.busy`) so its files can be replaced, and
opens afresh after. A database is a site's records: each post's tags and details. No
operation here downloads an image or a video.
A key goes in through ``account_set`` and never comes back out: every answer says
*where* credentials are and whether they work, never what they are.
"""

from __future__ import annotations

import logging
import time

from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, SecretStr

from .. import site_waits
from ..errors import ConfigError
from .ops import _ARGS, DbArgs, NoArgs, jsonable, operation
from ..i18n import msg

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from . import Service
    from ..events import Cancellation
    from ..events import Reporter
    from ..sites.base import Site


class PathArgs(BaseModel):
    """A folder, by its whole path."""

    model_config = _ARGS
    path: str = Field(min_length=1, description="A folder's whole path.")


class AddArgs(PathArgs):
    """A folder of exports or a built database for the app to open."""

    name: str = Field(default="", description="What to call it; by default its site's name.")


class ForgetArgs(BaseModel):
    """A database the app should stop opening; its files are kept."""

    model_config = _ARGS
    name: str = Field(min_length=1)


class BuildArgs(DbArgs):
    """Building, or rebuilding, a database from its exports."""

    force: bool = Field(
        default=False, description="Rebuild every table, even those whose export has not changed."
    )


class FetchArgs(BaseModel):
    """A new database fetched from a site's API."""

    model_config = _ARGS
    site: str = Field(min_length=1, description="The site to fetch from.")
    path: str = Field(min_length=1, description="The new database's folder.")
    name: str = Field(default="", description="What to call it; by default the site's name.")
    search: str = Field(
        default="", description="The site's own search text; empty for its newest posts."
    )
    query: dict[str, Any] = Field(
        default_factory=dict,
        description="A query as plain "
        "data, said in the site's syntax as far as it goes and "
        "checked on each page for the rest -- as a live search does.",
    )
    order: Literal["newest", "oldest"] = Field(
        default="newest", description="Newest first, or oldest first: a limit keeps that end."
    )
    limit: int | None = Field(default=1000, ge=1, description="The most posts to fetch.")
    max_requests: int | None = Field(
        default=None,
        ge=1,
        description="The most pages of posts; by default the number in the site's profile.",
    )
    tag_counts: Literal["site", "local"] = Field(
        default="site",
        description="'site' asks the site for every tag's count and "
        "category; 'local' counts within the fetched posts, at no cost in requests.",
    )
    aliases: bool = Field(default=False, description="Also fetch the tag aliases.")
    pools: bool = Field(
        default=True, description="Also fetch the pools the posts are in, where the site says."
    )


class UpdateArgs(DbArgs):
    """Topping up a database with the posts its site added since."""

    max_requests: int | None = Field(default=None, ge=1)


class ExportsArgs(BaseModel):
    """Whose export files to ask about: a database's site's, or a site's for a folder."""

    model_config = _ARGS
    db: str | None = Field(
        default=None, description="A database: what an update of it would download."
    )
    site: str = Field(default="", description="Else a site that lists its export files.")
    path: str = Field(
        default="",
        description="The folder a new database would go in: says what is there "
        "already and the room free. Empty when none is chosen yet.",
    )


class DownloadArgs(BaseModel):
    """A new database built from the export files a site lists."""

    model_config = _ARGS
    site: str = Field(min_length=1, description="A site that lists its export files.")
    path: str = Field(min_length=1, description="The new database's folder.")
    name: str = Field(default="", description="What to call it; by default the site's name.")
    tables: list[str] | None = Field(
        default=None,
        description="Only these tables' export files, the posts and the tags always "
        "among them; by default every table that is read.",
    )
    topup: bool = Field(
        default=True,
        description="After the build, add the tags and details of posts newer than "
        "the exports, through the site's API where it has one.",
    )
    max_requests: int | None = Field(
        default=None,
        ge=1,
        description="The most pages of posts to ask the API for; by default the number in "
        "the site's profile.",
    )


class BringUpToDateArgs(DbArgs):
    """Bringing a database up to date, using whatever its site offers."""

    exports: bool = Field(
        default=True, description="Download the site's newer export files and rebuild."
    )
    posts: bool = Field(
        default=True,
        description="Add the tags and details of newer posts, through the site's API.",
    )
    remove_older: bool = Field(
        default=False,
        description="Delete the older export files of the same tables once the "
        "new ones are checked.",
    )
    max_requests: int | None = Field(default=None, ge=1)


class SiteArgs(BaseModel):
    """One site, by name."""

    model_config = _ARGS
    site: str = Field(min_length=1)


class AccountArgs(SiteArgs):
    """A site account's login and API key, to keep."""

    login: str = Field(min_length=1, description="The account's login (Gelbooru: its user id).")
    api_key: SecretStr = Field(
        description="The account's API key. Kept in the system "
        "keychain, else the credentials file; never returned."
    )
    store: Literal["auto", "keyring", "file"] = "auto"


# ----------------------------------------------------------------------- databases


def _status(root: Path) -> dict[str, Any]:
    from ..db import db_status

    return jsonable(db_status(root).__dict__)


@operation("databases", NoArgs, group="sources", light=True)
def _databases(svc: Service, args: NoArgs) -> dict[str, Any]:
    """The databases the app opens, each with the export files there and what is built from them."""
    out = []
    for item in svc.databases():
        try:
            item["status"] = _status(Path(item["root"]))
        except Exception as exc:  # a folder gone missing is shown, not fatal
            log.info("database %s: %s", item.get("root"), exc)
            item["status"] = {"error": str(exc)}
        out.append(item)
    return {"databases": out, "default_db": svc.default_db}


@operation("database_check", PathArgs, group="sources", light=True)
def _database_check(svc: Service, args: PathArgs) -> dict[str, Any]:
    """What a folder holds, before it is added: exports, a built database, its site,
    and the name it would get."""
    from .databases import name_for

    root = Path(args.path).expanduser()
    if not root.is_dir():
        raise ConfigError(
            msg("no folder at {root}", root=root), field_path=("path",), input_value=args.path
        )
    taken = {d["name"] for d in svc.databases()}
    status = _status(root)
    if not status.get("site") and status.get("exports", {}).get("posts"):
        try:
            from ..db import choose_site

            status["detected_site"] = choose_site(root).name
        except Exception as exc:  # an export no site recognises: said by the build
            log.debug("no site recognised the exports in %s: %s", root, exc)
            status["detected_site"] = ""
    return {"path": str(root.resolve()), "name": name_for(root, taken), "status": status}


@operation("database_add", AddArgs, group="sources", light=True)
def _database_add(svc: Service, args: AddArgs) -> dict[str, Any]:
    """Open a folder as a database, and remember it for next time."""
    from .databases import name_for

    taken = {d["name"] for d in svc.databases()}
    name = svc.add_database(args.name or name_for(args.path, taken), args.path)
    return {"name": name, "databases": svc.databases()}


@operation("database_forget", ForgetArgs, group="sources", light=True)
def _database_forget(svc: Service, args: ForgetArgs) -> dict[str, Any]:
    """Stop offering a database. Nothing on the disk is deleted."""
    return {"forgotten": svc.forget_database(args.name), "default_db": svc.default_db}


def _root(svc: Service, args: BuildArgs) -> Path:
    return svc.root(args.db)


def _check_build(svc: Service, args: BuildArgs) -> None:
    from ..db.resolve import db_status

    name = svc.db_name(args.db)
    status = db_status(svc.root(name))
    if status.source:
        raise ConfigError(
            msg("{name} was fetched through a site's API: update it instead", name=name),
            field_path=("db",),
            input_value=name,
        )
    if "posts" not in status.exports or "tags" not in status.exports:
        raise ConfigError(
            msg("{name}'s folder holds no posts and tags exports to build from", name=name),
            field_path=("db",),
            input_value=name,
        )
    _not_busy(svc, name)


def _not_busy(svc: Service, name: str) -> None:
    busy = next((d["busy"] for d in svc.databases() if d["name"] == name), None)
    if busy:
        raise ConfigError(
            msg("{name} is busy ({busy})", name=name, busy=busy),
            field_path=("db",),
            input_value=name,
        )


@operation(
    "database_build",
    BuildArgs,
    job=True,
    group="sources",
    folder=_root,
    check=_check_build,
    title=lambda a: msg("Build {db}", db=a.db or msg("the database")),
)
def _database_build(
    svc: Service, args: BuildArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Build (or bring up to date) a database from the exports in its folder."""
    from ..db import build_database

    with svc.busy(svc.db_name(args.db), "building") as root:
        reports = build_database(root, reporter=reporter, cancel=cancel, force=args.force)
    return jsonable({name: report.__dict__ for name, report in reports.items()})


def _fetch_folder(svc: Service, args: FetchArgs) -> Path:
    return Path(args.path).expanduser()


def _fetch_plan(svc: Service, args: FetchArgs) -> tuple[Any, Path, str]:
    """The site, folder and name a fetch would use; raises if it cannot start."""
    from ..api.fetch import _resolve, check_oldest_first
    from ..sites import get_site
    from .databases import check_name, holds_database, unique

    site = get_site(args.site)
    _resolve(site, None, anonymous=False)  # no API, or an account it needs and lacks
    if args.order == "oldest":
        check_oldest_first(site)
    root = Path(args.path).expanduser().resolve()
    taken = {d["name"] for d in svc.databases()}
    name = check_name(args.name) if args.name else unique(site.name, taken)
    if name in taken:
        raise ConfigError(
            msg("a database named {name} is open already", name=name),
            field_path=("name",),
            input_value=name,
        )
    if holds_database(root):
        raise ConfigError(
            msg(
                "{root} holds a database already: choose an empty folder, or update that one",
                root=root,
            ),
            field_path=("path",),
            input_value=str(root),
        )
    return site, root, name


@operation(
    "database_fetch",
    FetchArgs,
    job=True,
    group="sources",
    folder=_fetch_folder,
    check=lambda svc, args: _fetch_plan(svc, args) and None,
    title=lambda a: msg(
        "Fetch {site}: {search}", site=a.site, search=a.search or msg("newest posts")
    ),
)
def _database_fetch(
    svc: Service, args: FetchArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Make a new database from a site's API: run a search into an export in the
    folder, build from it, and open it."""
    from ..api import fetch
    from ..db.from_export import build_from_export

    site, root, name = _fetch_plan(svc, args)
    export = root / "exports" / f"{site.name}-api"
    report = fetch(
        site,
        export,
        search=args.search,
        limit=args.limit,
        order=args.order,
        query=svc.query(args, own=True) if args.query else None,
        max_requests=args.max_requests,
        tag_counts=args.tag_counts,
        aliases=args.aliases,
        pools=args.pools,
        reporter=reporter,
        cancel=cancel,
        replace=True,
    )  # a fetch stopped before is started over
    out = {"fetch": report.as_dict(), "name": None}
    if report.posts and not cancel.is_cancelled:
        build_from_export(root, export, reporter=reporter, cancel=cancel)
        out["name"] = svc.add_database(name, root)
    return jsonable(out)


def _source_export(svc: Service, args: UpdateArgs) -> str:
    from ..db.common import BuildReport
    from ..db.resolve import source_export
    from ..paths import DbPaths

    name = svc.db_name(args.db)
    root = svc.root(name)
    meta = DbPaths.of(root).meta
    directory = source_export(root, BuildReport.load(meta).notes if meta.exists() else {})
    if not directory:
        raise ConfigError(
            msg("{name} was not fetched through a site's API: update it instead", name=name),
            field_path=("db",),
            input_value=name,
        )
    _not_busy(svc, name)
    return str(directory)


@operation(
    "database_sync",
    UpdateArgs,
    job=True,
    group="sources",
    folder=_root,
    check=lambda svc, args: _source_export(svc, args) and None,
    title=lambda a: msg("Sync {db}", db=a.db or msg("the database")),
)
def _database_sync(
    svc: Service, args: UpdateArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Run again the search a database was fetched with, through its site's API, add the
    tags and details of the newer posts it finds, and rebuild."""
    from ..api import sync
    from ..api.update import export_is_ahead
    from ..db.from_export import build_from_export

    name = svc.db_name(args.db)
    directory = _source_export(svc, args)
    report = sync(directory, max_requests=args.max_requests, reporter=reporter, cancel=cancel)
    # Also when nothing was new, if an earlier sync fetched and did not rebuild.
    ahead = report.posts or export_is_ahead(svc.root(name), directory)
    if ahead and not cancel.is_cancelled:
        with svc.busy(name, "rebuilding") as root:
            build_from_export(root, Path(directory), reporter=reporter, cancel=cancel)
    return jsonable({"fetch": report.as_dict()})


def _check_topup(svc: Service, args: UpdateArgs) -> None:
    from ..api.fetch import _resolve
    from ..sites import UNRECORDED_SITE
    from .databases import holds_database, recorded_site

    name = svc.db_name(args.db)
    root = svc.root(name)
    if not holds_database(root):
        raise ConfigError(
            msg("{name} is not built yet", name=name), field_path=("db",), input_value=name
        )
    _resolve(recorded_site(root) or UNRECORDED_SITE, None, anonymous=False)
    _not_busy(svc, name)


@operation(
    "database_topup",
    UpdateArgs,
    job=True,
    group="sources",
    folder=_root,
    check=_check_topup,
    title=lambda a: msg("Top up {db}", db=a.db or msg("the database")),
)
def _database_topup(
    svc: Service, args: UpdateArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Add the site's posts newer than a database built from its exports."""
    from ..api.account import topup

    name = svc.db_name(args.db)
    with svc.busy(name, "adding new posts") as root:
        report, added = topup(
            root, max_requests=args.max_requests, reporter=reporter, cancel=cancel
        )
    return jsonable({"fetch": report.as_dict(), "added": added.rows if added is not None else 0})


# ------------------------------------------------- a site's exports, and an update

#: A site's export list, kept for a short while: a dialog asks about it more than once
#: (a site chosen, then a folder), and the site is asked once.
_LISTINGS: dict[str, tuple[float, Any]] = {}
_LISTING_KEPT = 120.0


def _listing(site: Site) -> Any:
    """``site``'s export list, asked for at most once in a while."""
    from ..api.site_exports import _export_list, _list_address, list_exports

    key = f"{site.name}\n{_list_address(site, _export_list(site))}"
    kept = _LISTINGS.get(key)
    if kept is not None and time.monotonic() - kept[0] < _LISTING_KEPT:
        return kept[1]
    listing = list_exports(site, max_retry_after=site_waits.WHILE_WATCHED)
    _LISTINGS[key] = (time.monotonic(), listing)
    return listing


def _plan_dict(plan: Any, *, folder: bool = True) -> dict[str, Any]:
    out = plan.as_dict()
    if not folder:  # no folder chosen yet: nothing is known of where the files go
        out.update(root=None, free=None, enough_space=None)
        for item in out["files"]:
            item["target"] = None
    return out


@operation("database_exports", ExportsArgs, group="sources", light=True)
def _database_exports(svc: Service, args: ExportsArgs) -> dict[str, Any]:
    """The export files a site lists, and what a folder lacks of them: each file's size
    and date, the room they and a build need, and the room free. For a database: what
    an update of it would do. One request to the site, and nothing is downloaded."""
    import uuid

    from ..api.site_exports import plan_exports, tables_held
    from ..api.update import update_way
    from ..sites import get_site

    if args.db:
        name = svc.db_name(args.db)
        way = update_way(svc.root(name))
        site = get_site(way.site)
        out: dict[str, Any] = {
            "db": name,
            "site": site.name,
            "title": way.title,
            "api": site.api is not None,
            "steps": list(way.steps),
            "why_not": way.why_not,
            "plan": None,
        }
        if "exports" in way.steps:
            plan = plan_exports(
                way.root,
                site,
                tables=tables_held(way.root, site),
                build=True,
                listing=_listing(site),
            )
            out["plan"] = _plan_dict(plan)
        return jsonable(out)
    if not args.site:
        raise ConfigError(msg("name a database or a site"), field_path=("site",))
    site = get_site(args.site)
    chosen = bool(args.path.strip())
    # With no folder chosen, a folder that cannot exist: every file is to download.
    root = (
        Path(args.path).expanduser() if chosen else Path.home() / f".no-folder-{uuid.uuid4().hex}"
    )
    plan = plan_exports(root, site, build=True, listing=_listing(site))
    return jsonable(
        {
            "db": None,
            "site": site.name,
            "title": site.title or site.name,
            "api": site.api is not None,
            "steps": ["exports", "posts"] if site.api is not None else ["exports"],
            "why_not": "",
            "plan": _plan_dict(plan, folder=chosen),
        }
    )


def _download_folder(svc: Service, args: DownloadArgs) -> Path:
    return Path(args.path).expanduser()


def _left_unfinished(svc: Service, root: Path, site: Site) -> bool:
    """Whether the database under ``root`` is the one an earlier run of this download
    made before it was stopped or failed: built from ``site``'s export files, with the
    newer posts still to add. Running the download again carries on from there."""
    from .databases import recorded_site

    def here(job: Any) -> bool:
        return (
            job.operation == "database_download"
            and job.folder is not None
            and Path(job.folder).expanduser().resolve() == root
            and job.state not in ("queued", "running")  # not this run itself
        )

    earlier = [job for job in svc.jobs.list() if here(job)]
    if not earlier or max(earlier, key=lambda job: job.id).state not in ("cancelled", "failed"):
        return False
    return recorded_site(root) == site.name


def _download_plan(svc: Service, args: DownloadArgs) -> tuple[Site, Path, str, list[str] | None]:
    """The site, folder, name and tables a download would use; raises if it cannot
    start."""
    from ..api.site_exports import _export_list, _wanted
    from ..sites import get_site
    from .databases import check_name, holds_database, unique

    site = get_site(args.site)
    _export_list(site)  # a site that lists none: said, with the sites that do
    tables = None
    if args.tables is not None:
        tables = _wanted(site, ["posts", "tags", *args.tables])
    root = Path(args.path).expanduser().resolve()
    open_now = {d["name"]: Path(d["root"]) for d in svc.databases()}
    # Run again after a stop, the folder is open already under the name it was given.
    here = next((name for name, there in open_now.items() if there == root), None)
    name = here or (check_name(args.name) if args.name else unique(site.name, set(open_now)))
    if here is None and name in open_now:
        raise ConfigError(
            msg("a database named {name} is open already", name=name),
            field_path=("name",),
            input_value=name,
        )
    if holds_database(root) and not _left_unfinished(svc, root, site):
        raise ConfigError(
            msg(
                "{root} holds a database already: add that folder, and update it from its card",
                root=root,
            ),
            field_path=("path",),
            input_value=str(root),
        )
    if here is not None:
        _not_busy(svc, here)
    return site, root, name, tables


@operation(
    "database_download",
    DownloadArgs,
    job=True,
    group="sources",
    folder=_download_folder,
    check=lambda svc, args: _download_plan(svc, args) and None,
    title=lambda a: msg("Build {site}'s database from its exports", site=a.site),
)
def _database_download(
    svc: Service, args: DownloadArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Make a new database from the export files a site lists: download them into the
    folder, build, and add the tags and details of newer posts through the site's API.
    No image or video is downloaded. A stopped download is carried on when run again."""
    from ..api.update import download_database

    site, root, name, tables = _download_plan(svc, args)
    root.mkdir(parents=True, exist_ok=True)
    # Open from the start, so that its card shows the progress and what is there.
    name = svc.add_database(name, root)
    with svc.busy(name, "downloading and building"):
        report = download_database(
            root,
            site,
            tables=tables,
            build=True,
            topup=args.topup and site.api is not None,
            max_requests=args.max_requests,
            reporter=reporter,
            cancel=cancel,
        )
    return jsonable({"name": name, **report.as_dict()})


def _check_update(svc: Service, args: BringUpToDateArgs) -> None:
    from ..api.fetch import _resolve
    from ..api.update import update_way
    from ..sites import get_site

    name = svc.db_name(args.db)
    way = update_way(svc.root(name), exports=args.exports, posts=args.posts)
    if not way.steps:
        raise ConfigError(way.why_not, field_path=("db",), input_value=name)
    if "exports" not in way.steps:
        # Only the API is left: no API, or an account it needs and lacks, is said now.
        _resolve(get_site(way.site), None, anonymous=False)
    _not_busy(svc, name)


@operation(
    "database_update",
    BringUpToDateArgs,
    job=True,
    group="sources",
    folder=_root,
    check=_check_update,
    title=lambda a: msg("Update {db}", db=a.db or msg("the database")),
)
def _database_update(
    svc: Service, args: BringUpToDateArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Bring a database up to date, using whatever its site offers: its newer export files
    and a rebuild of what changed where it lists them, then the tags and details of newer
    posts through its API. For a database fetched through the API: the same search again,
    the tags and details of the newer posts it finds, and a rebuild. Saved images and videos are not touched, and none is downloaded."""
    from ..api.update import update_database

    with svc.busy(svc.db_name(args.db), "updating") as root:
        report = update_database(
            root,
            exports=args.exports,
            posts=args.posts,
            remove_older=args.remove_older,
            max_requests=args.max_requests,
            reporter=reporter,
            cancel=cancel,
        )
    return jsonable(report.as_dict())


# ------------------------------------------------------------------ sites, accounts


def _site_row(site: Site) -> dict[str, Any]:
    from ..credentials import api_host, credential_status
    from ..sites import BUILT_IN_API_HOSTS, SITE_FILES

    api = site.api
    host = api_host(api.base_url) if api else ""
    built_in = BUILT_IN_API_HOSTS.get(site.name, "")
    return {
        "name": site.name,
        "title": site.title or site.name,
        "description": site.description,
        "exports": site.exports is not None,
        # Whether it lists its export files, so that they can be downloaded from here.
        "export_list": site.export_list is not None,
        "aliases": [
            {"key": key, "text": text, "from": source}
            for key, (text, source) in sorted(site.aliases(sources=True).items())
        ],
        "file": SITE_FILES.get(site.name),
        "api": api is not None,
        "requires_auth": bool(api and api.requires_auth),
        "keys": bool(api and api.keys),
        "login_label": api.login_label if api else "",
        "key_help": api.key_help if api else "",
        "bulk_note": api.bulk_note if api else "",
        "accounts": credential_status(site.name) if api else [],
        # Where a key stored now is sent, and the built-in's own address when a site
        # file moved this site's API: the app says both before it takes a key.
        "api_host": host,
        "moved_from": built_in if built_in and host and built_in != host else "",
        # Why the key in use is not sent, in the app's own words: the address it is held
        # to, or the one kept with it that is no address.
        **_key_not_sent(site, host),
    }


def _key_not_sent(site: Site, host: str) -> dict[str, str]:
    """``key_for``: the address the key in use is held to, when it is not the site's API
    address (``host``), so the client will not send it; ``key_bad_host``: what is kept
    with that key when it is no address. Both "" when the key goes, or none is used."""
    from ..api.client import key_host
    from ..credentials import find_credentials

    out = {"key_for": "", "key_bad_host": ""}
    if site.api is None or not site.api.keys:  # a site that takes no key is sent none
        return out
    try:
        credentials = find_credentials(site.name)
    except ConfigError:  # an unreadable file: its account row says so
        return out
    try:
        stored = key_host(site.name, credentials)
    except ConfigError:
        out["key_bad_host"] = (credentials.host or "") if credentials else ""
        return out
    if stored is not None and stored != host:
        out["key_for"] = stored
    return out


#: The words of a site's row: its profile's texts, for the language of the request.
SITE_WORDS = frozenset({"description", "bulk_note", "key_help", "login_label", "where", "help"})


@operation("sites", NoArgs, group="sources", light=True, words=SITE_WORDS)
def _sites(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """The sites the library knows: exports, API, and where each one's credentials
    are found (never the key)."""
    from ..sites import listed_sites

    return [_site_row(site) for site in listed_sites()]


@operation("account_set", AccountArgs, group="sources", light=True, words=SITE_WORDS)
def _account_set(svc: Service, args: AccountArgs) -> dict[str, Any]:
    """Keep a site's login and API key: in the system keychain, else the credentials
    file. The key is never sent back."""
    from ..credentials import save_credentials
    from ..sites import get_site

    site = get_site(args.site)
    if site.api is None:
        raise ConfigError(
            msg("{title} declares no API", title=site.title or site.name), field_path=("site",)
        )
    if not site.api.keys:
        raise ConfigError(
            msg(
                "{title} answers anyone and takes no key: nothing to store",
                title=site.title or site.name,
            ),
            field_path=("site",),
        )
    where = save_credentials(
        site.name,
        args.login,
        args.api_key.get_secret_value(),
        store=args.store,
        host=site.api.base_url,
    )
    return {"stored_in": where, "site": _site_row(site)}


@operation("account_clear", SiteArgs, group="sources", light=True, words=SITE_WORDS)
def _account_clear(svc: Service, args: SiteArgs) -> dict[str, Any]:
    """Remove a site's stored credentials. Environment variables stay yours to unset."""
    from ..credentials import clear_credentials
    from ..sites import get_site

    site = get_site(args.site)
    return {"removed_from": clear_credentials(site.name), "site": _site_row(site)}


@operation("account_test", SiteArgs, group="sources", light=True, words=SITE_WORDS)
def _account_test(svc: Service, args: SiteArgs) -> dict[str, Any]:
    """Make one request with a site's stored credentials, to see that they work."""
    from ..api.account import test_account

    return test_account(args.site)
