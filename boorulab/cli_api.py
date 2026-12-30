"""The ``auth`` and ``api`` subcommands, and ``db export`` / ``db append``.

``boorulab auth set e621`` keeps a login and API key in the system keychain (or the
credentials file); the key is typed at a hidden prompt, never given as an argument,
where it would land in the shell's history. ``boorulab api fetch`` runs a search through
a site's API into a BooruLab export and builds a database from it; ``api sync`` adds
what the site has gained since; ``api topup`` adds the posts newer than a database
built from the site's exports. ``db export`` writes part of a database as an export.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from .cli_logs import report_error
from .units import EXIT_INTERRUPTED
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Reporter
    from .options.query import QueryBase
    from .sites.base import Site


def _fail(exc: BaseException | str) -> int:
    if isinstance(exc, str):  # a refusal of the command's own, with no exception
        print(f"error: {exc}", file=sys.stderr)
    else:
        report_error(exc)
    return 2


def _reporter(args: argparse.Namespace) -> Reporter:
    from .reporters import PlainReporter, RichReporter

    return PlainReporter() if getattr(args, "plain", False) else RichReporter()


class _Quiet:
    def __enter__(self) -> _Quiet:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _running(reporter: Reporter) -> AbstractContextManager[Any]:
    from .reporters import RichReporter

    return reporter if isinstance(reporter, RichReporter) else _Quiet()


# ------------------------------------------------------------------------- auth


def _cmd_auth_set(args: argparse.Namespace) -> int:
    import getpass

    from .credentials import env_names, save_credentials
    from .errors import BooruLabError
    from .sites import get_site

    try:
        site = get_site(args.site)
        api = site.api
        if api is not None and not api.keys:
            return _fail(
                f"{site.title or site.name} answers anyone and takes no key: nothing to store"
            )
        label = api.login_label if api else "login"
        if api and api.key_help:
            print(api.key_help)
        if api is not None:
            _say_where_the_key_goes(site)
        login = args.login or input(f"{site.title or site.name} {label}: ").strip()
        key = getpass.getpass(f"{site.title or site.name} API key (hidden): ").strip()
        if not login or not key:
            return _fail("both a login and a key are needed; nothing was stored")
        where = save_credentials(
            site.name, login, key, store=args.store, host=api.base_url if api else None
        )
    except (BooruLabError, EOFError, KeyboardInterrupt) as exc:
        return _fail(str(exc) or "cancelled")
    print(f"stored for {site.name} in {where}")
    if where.endswith(".toml"):
        print(
            "note: that file is plain text; 'pip install keyring' keeps keys in the "
            "system keychain instead"
        )
    login_name, key_name = env_names(site.name)
    if os.environ.get(login_name, "").strip() and os.environ.get(key_name, "").strip():
        print(f"note: {login_name} and {key_name} are set, and are used before what is stored")
    return 0


def _say_where_the_key_goes(site: Site) -> None:
    """Name the address the key will be sent to, and say so loudly when a site file has
    moved a built-in site's API: a key for the site goes there from now on."""
    from .credentials import api_host
    from .sites import BUILT_IN_API_HOSTS, SITE_FILES

    if site.api is None:
        return
    here = api_host(site.api.base_url)
    print(f"the key is sent to {here} only")
    built_in = BUILT_IN_API_HOSTS.get(site.name)
    if built_in is not None and built_in != here:
        print(
            f"warning: {site.name} is not the built-in site: "
            f"{SITE_FILES.get(site.name) or 'a site module'} moved its API from {built_in} "
            f"to {here}. Store the key only if you trust that file."
        )


def _cmd_auth_show(args: argparse.Namespace) -> int:
    from .credentials import credential_status
    from .errors import BooruLabError
    from .sites import get_site, listed_sites

    try:
        names = (
            [get_site(args.site).name]
            if args.site
            else [s.name for s in listed_sites() if s.api is not None]
        )
    except BooruLabError as exc:
        return _fail(exc)
    rows = {name: credential_status(name) for name in names}
    for name, sources in rows.items():
        # Found is not sent: a key held to another address is refused by the client.
        reason = _not_sent(get_site(name)) if any(r["used"] for r in sources) else ""
        for row in sources:
            row["not_sent"] = reason if row["used"] else ""
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for name, sources in rows.items():
        used = next((r for r in sources if r["used"]), None)
        print(
            f"{name}: "
            + (
                f"using the {used['source']} ({used['where']})"
                if used
                else "no credentials (requests go out anonymously)"
            )
        )
        if used and used["not_sent"]:
            print(f"  warning: {used['not_sent']}")
        if used and used["source"] == "file" and any(r["unreadable"] for r in sources):
            print(
                "  note: if the keychain holds an older key, that one is used first once it "
                f"opens: remove it then with 'boorulab auth clear {name}', and store this one again"
            )
        for row in sources:
            state = "set" if row["set"] else ("only half set" if row["partial"] else "-")
            state = "unreadable" if row["unreadable"] else state
            print(f"  {row['source']:<12} {state:<14} {row['where']}")
    return 0


def _not_sent(site: Site) -> str:
    """Why the key ``site`` would use is not sent, or "": the client's own refusal."""
    from .api.client import key_refusal
    from .credentials import find_credentials
    from .errors import ConfigError, message_of

    if site.api is None or not site.api.keys:  # a site that takes no key is sent none
        return ""
    try:
        credentials = find_credentials(site.name)
    except ConfigError:  # an unreadable file: its own row says so
        return ""
    refusal = key_refusal(site, credentials)
    return message_of(refusal) if refusal is not None else ""


def _cmd_auth_clear(args: argparse.Namespace) -> int:
    from .credentials import clear_credentials, env_names
    from .errors import BooruLabError
    from .sites import get_site

    try:
        site = get_site(args.site)
        removed = clear_credentials(site.name)
    except BooruLabError as exc:
        return _fail(exc)
    print(f"removed from: {', '.join(removed)}" if removed else f"nothing stored for {site.name}")
    login, key = env_names(site.name)
    print(f"(environment variables {login} and {key}, if set, are yours to unset)")
    return 0


def _cmd_auth_test(args: argparse.Namespace) -> int:
    """One request, to see the key work: the account where the site has one, else a
    one-post search."""
    from .api.account import test_account
    from .errors import BooruLabError

    try:
        info = test_account(args.site)
    except BooruLabError as exc:
        return _fail(exc)
    print(f"{info['site']}: the site accepted the {info['source']}'s credentials")
    if info.get("term_limit"):
        print(f"  this account may search {info['term_limit']} tags at once")
    return 0


# -------------------------------------------------------------------------- api


def _query_from(args: argparse.Namespace) -> QueryBase | None:
    from .cli_query import build_query
    from .cli_tags import _has_criteria

    return build_query(args) if _has_criteria(args) else None


def _cmd_api_fetch(args: argparse.Namespace) -> int:
    from .api import fetch
    from .errors import BooruLabError
    from .sites import get_site

    try:
        site = get_site(args.site)
        root = Path(args.root)
        into = Path(args.into) if args.into else root / "exports" / f"{site.name}-api"
        query = _query_from(args)
        reporter = _reporter(args)
        with _running(reporter):
            report = fetch(
                site,
                into,
                search=args.search or "",
                query=query,
                limit=args.limit,
                order="oldest" if args.oldest else "newest",
                anonymous=args.anonymous,
                rate=args.rate,
                max_requests=args.max_requests,
                tag_counts=args.tag_counts,
                aliases=args.aliases,
                pools=not args.no_pools,
                extra=not args.no_extra,
                format=args.format,
                replace=args.replace,
                reporter=reporter,
            )
        if args.json:
            print(json.dumps(report.as_dict(), indent=2, default=str))
        else:
            print(report.describe())
        if report.posts and not args.no_build:
            return _build_from(root, into, args, reporter)
    except BooruLabError as exc:
        return _fail(exc)
    except KeyboardInterrupt:
        print(
            "\ncancelled; the pages fetched so far are in the export directory "
            "without a manifest, so it will not be built",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    return 0


def _build_from(root: Path, directory: Path, args: argparse.Namespace, reporter: Reporter) -> int:
    from .db.from_export import build_from_export

    with _running(reporter):
        build_from_export(
            root, directory, reporter=reporter, force=getattr(args, "force_build", False)
        )
    print(f"database built in {root.resolve()}")
    return 0


def _cmd_api_sync(args: argparse.Namespace) -> int:
    from .api import sync
    from .api.update import export_is_ahead
    from .db.common import BuildReport
    from .db.resolve import source_export
    from .errors import BooruLabError
    from .paths import DbPaths

    try:
        root = Path(args.root)
        directory = args.export
        if directory is None:
            meta = DbPaths.of(root).meta
            notes = BuildReport.load(meta).notes if meta.exists() else {}
            directory = source_export(root, notes)
            if not directory:
                return _fail(
                    "this database was not built from an API export; give the "
                    "export directory, or use 'boorulab api topup' to add new "
                    "posts to a database built from the site's exports"
                )
        reporter = _reporter(args)
        with _running(reporter):
            report = sync(
                directory,
                anonymous=args.anonymous,
                rate=args.rate,
                max_requests=args.max_requests,
                reporter=reporter,
            )
        print(report.describe())
        # Also when nothing was new, if an earlier sync fetched into the export this
        # database was built from and did not build. Asked only when a build is wanted:
        # the folder may hold no database, or one built from something else.
        if not args.no_build and (report.posts or export_is_ahead(root, directory)):
            return _build_from(root, Path(directory), args, reporter)
    except BooruLabError as exc:
        return _fail(exc)
    return 0


def _cmd_api_topup(args: argparse.Namespace) -> int:
    from .api.account import topup
    from .errors import BooruLabError

    try:
        reporter = _reporter(args)
        with _running(reporter):
            report, added = topup(
                args.root,
                search=args.search or "",
                query=_query_from(args),
                into=args.into,
                anonymous=args.anonymous,
                rate=args.rate,
                max_requests=args.max_requests,
                reporter=reporter,
            )
        print(report.describe())
        if added is None:
            print("nothing new to add")
            return 0
        print(
            f"added {added.rows:,} posts and {added.notes['tags added']:,} new tags "
            f"to {Path(args.root).resolve()}"
        )
        if report.stopped != "end" and report.order == "oldest":
            print(
                f"note: the fetch stopped ({report.stopped}) before reaching the "
                "site's newest post; run topup again for the rest"
            )
        elif report.stopped != "end":
            # Not read oldest first: the fetch's note says what that means.
            print(f"note: the fetch stopped ({report.stopped}) before it had read every newer post")
    except BooruLabError as exc:
        return _fail(exc)
    return 0


# --------------------------------------------------------------------------- db


def _cmd_db_export(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .database_export import write_database_export
    from .options import query_model
    from .registry import POST
    from .workspace import Workspace

    try:
        workspace = Workspace(args.root).load_db()
        query = _query_from(args) or query_model(POST)()
        columns = [c.strip() for c in args.columns.split(",")] if args.columns else None
        reporter = _reporter(args)
        with _running(reporter):
            report = write_database_export(
                workspace,
                query,
                args.directory,
                columns=columns,
                format=args.format,
                tags=args.tags,
                pools=not args.no_pools,
                aliases=not args.no_aliases,
                replace=args.replace,
                reporter=reporter,
            )
    except BooruLabError as exc:
        return _fail(exc)
    print(json.dumps(report.as_dict(), indent=2) if args.json else report.describe())
    return 0


def _cmd_db_append(args: argparse.Namespace) -> int:
    from .db.append import append_export
    from .errors import BooruLabError

    try:
        reporter = _reporter(args)
        with _running(reporter):
            report = append_export(args.root, args.directory, reporter=reporter)
    except BooruLabError as exc:
        return _fail(exc)
    print(
        f"added {report.rows:,} posts and {report.notes['tags added']:,} new tags; "
        f"{report.notes['posts already present']:,} were already there"
    )
    return 0


def _cmd_db_download(args: argparse.Namespace) -> int:
    from .api.site_exports import plan_exports
    from .api.update import download_database
    from .errors import BooruLabError

    tables = [t for t in args.tables.split(",") if t.strip()] if args.tables else None
    if args.topup and not args.build:
        return _fail("--topup adds posts to a built database: give --build with it")
    try:
        plan = plan_exports(args.root, args.site, tables=tables, build=args.build, rate=args.rate)
        if args.dry_run:
            print(json.dumps(plan.as_dict(), indent=2) if args.json else "\n".join(plan.lines()))
            return 0
        reporter = _reporter(args)
        with _running(reporter):
            report = download_database(
                args.root,
                plan.site,
                tables=tables,
                build=args.build,
                topup=args.topup,
                remove_older=args.remove_older,
                plan=plan,
                memory=args.memory,
                anonymous=args.anonymous,
                rate=args.rate,
                max_requests=args.max_requests,
                reporter=reporter,
            )
    except BooruLabError as exc:
        return _fail(exc)
    except KeyboardInterrupt:
        print(
            "\nstopped; the file being downloaded is kept as a .part, and the same "
            "command carries on from it",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    print(json.dumps(report.as_dict(), indent=2) if args.json else report.describe())
    return 2 if report.posts_error else 0


def _cmd_db_update(args: argparse.Namespace) -> int:
    from .api.site_exports import plan_exports, tables_held
    from .api.update import update_database, update_way
    from .errors import BooruLabError

    try:
        way = update_way(args.root, exports=not args.posts_only, posts=not args.exports_only)
        if not way.steps:
            return _fail(way.why_not)
        if args.dry_run:
            plan = (
                plan_exports(
                    args.root,
                    way.site,
                    tables=tables_held(args.root, way.site),  # as the update itself
                    build=True,
                    rate=args.rate,
                )
                if "exports" in way.steps
                else None
            )
            if args.json:
                print(
                    json.dumps(
                        {
                            "root": str(way.root),
                            "site": way.site,
                            "steps": list(way.steps),
                            "exports": None if plan is None else plan.as_dict(),
                        },
                        indent=2,
                    )
                )
                return 0
            print(f"an update of {way.root} would:")
            print("\n".join(way.lines()))
            if plan is not None:
                print("")
                print("\n".join(plan.lines()))
            return 0
        reporter = _reporter(args)
        with _running(reporter):
            report = update_database(
                args.root,
                exports=not args.posts_only,
                posts=not args.exports_only,
                remove_older=args.remove_older,
                memory=args.memory,
                anonymous=args.anonymous,
                rate=args.rate,
                max_requests=args.max_requests,
                reporter=reporter,
            )
    except BooruLabError as exc:
        return _fail(exc)
    except KeyboardInterrupt:
        print(
            "\nstopped; a file being downloaded is kept as a .part, and the same "
            "command carries on from it",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    print(json.dumps(report.as_dict(), indent=2) if args.json else report.describe())
    return 2 if report.posts_error else 0


# ------------------------------------------------------------------------ parsers


def add_auth_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab auth`` -- set, show, clear and test a site's key -- to the command line."""
    from .sites import listed_sites

    names = ", ".join(s.name for s in listed_sites() if s.api is not None)
    auth = subparsers.add_parser(
        "auth",
        help="store, show and remove API keys",
        description="API keys are kept in the system keychain when the keyring package "
        "is installed, else in a plain-text file in your configuration "
        "folder, never in a workspace, a profile or a command line. "
        "BOORULAB_<SITE>_LOGIN and BOORULAB_<SITE>_API_KEY in the environment "
        "take precedence over both.",
    )
    subs = auth.add_subparsers(dest="auth_command", required=True)
    put = subs.add_parser("set", help="store a login and key (the key at a hidden prompt)")
    put.add_argument("site", help=f"the site: {names}")
    put.add_argument(
        "--login", help="the login (user name; Gelbooru: user id); asked for if left out"
    )
    put.add_argument(
        "--store",
        choices=("auto", "keyring", "file"),
        default="auto",
        help="where: the keychain if available (auto), or the file; this site's key in "
        "the other one is removed",
    )
    put.set_defaults(func=_cmd_auth_set)
    show = subs.add_parser(
        "show", help="where each site's credentials are found (never the key itself)"
    )
    show.add_argument("site", nargs="?", help="one site; every site when not given")
    show.add_argument("--json", action="store_true", help="machine-readable output")
    show.set_defaults(func=_cmd_auth_show)
    clear = subs.add_parser("clear", help="remove a site's stored credentials")
    clear.add_argument("site", help="the site whose key to remove")
    clear.set_defaults(func=_cmd_auth_clear)
    test = subs.add_parser("test", help="make one request to check the key works")
    test.add_argument("site", help="the site whose key to try")
    test.set_defaults(func=_cmd_auth_test)


def _common_api_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", default=".", help="workspace directory")
    parser.add_argument(
        "--rate",
        type=float,
        metavar="PER_SECOND",
        help="requests a second; at most the site's own limit",
    )
    parser.add_argument(
        "--max-requests",
        dest="max_requests",
        type=int,
        metavar="N",
        help="read at most this many pages of posts; a retry, or a request made to prepare "
        "the search, counts as a page (default: the site profile's number, 200 for the "
        "built-in sites)",
    )
    parser.add_argument(
        "--anonymous", action="store_true", help="send no credentials even if some are stored"
    )
    parser.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )


def add_api_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab api`` -- fetch, sync and topup -- to the command line."""
    from .cli_query import add_filter_flags
    from .sites import listed_sites

    names = ", ".join(s.name for s in listed_sites() if s.api is not None)
    api = subparsers.add_parser(
        "api",
        help="fetch posts' tags and details through a site's API",
        description="For a site with no bulk exports, or for posts newer than the last "
        "export. What is fetched is each post's tags and details as the site gives "
        "them now, never its image or video. Requests go one at a time, no faster "
        "than the site asks.",
    )
    subs = api.add_subparsers(dest="api_command", required=True)

    fetch = subs.add_parser(
        "fetch",
        help="run a search into a BooruLab export, and build a database from it",
        description="The query flags are sent as the site's own search terms where it "
        "can take them, within its term limit, and checked on each page "
        "otherwise. Posts come newest first.",
    )
    fetch.add_argument("--site", required=True, help=f"the site: {names}")
    fetch.add_argument(
        "--search", metavar="TERMS", help="search terms in the site's own syntax, sent as written"
    )
    fetch.add_argument("--limit", type=int, metavar="N", help="stop after N posts")
    fetch.add_argument(
        "--oldest",
        action="store_true",
        help="start from the site's oldest posts rather than its newest, so "
        "--limit keeps the oldest",
    )
    fetch.add_argument(
        "--into", metavar="DIR", help="the export directory (default <root>/exports/<site>-api)"
    )
    fetch.add_argument(
        "--tag-counts",
        dest="tag_counts",
        choices=("site", "local"),
        default="site",
        help="the site's own tag counts (a few extra requests), or counts within the fetched posts",
    )
    fetch.add_argument(
        "--aliases",
        action="store_true",
        help="also fetch the tag aliases pointing at the posts' tags",
    )
    fetch.add_argument(
        "--no-pools",
        dest="no_pools",
        action="store_true",
        help="do not look up the pools the posts belong to",
    )
    fetch.add_argument(
        "--no-extra",
        dest="no_extra",
        action="store_true",
        help="do not look up the site's extra tables (tag implications, "
        "say) that its profile or an extension fetches with the posts",
    )
    fetch.add_argument(
        "--format",
        choices=("parquet", "csv"),
        default="parquet",
        help="how the tables are written: parquet, or csv to open elsewhere",
    )
    fetch.add_argument(
        "--replace", action="store_true", help="overwrite an earlier export in the same directory"
    )
    fetch.add_argument(
        "--no-build",
        dest="no_build",
        action="store_true",
        help="write the export only; build later with 'db build --from'",
    )
    fetch.add_argument("--json", action="store_true", help="machine-readable output")
    _common_api_flags(fetch)
    add_filter_flags(fetch)
    fetch.set_defaults(func=_cmd_api_fetch, sort_by=None, top_n=None, seed=None, on_missing=None)

    sync = subs.add_parser(
        "sync",
        help="run an API export's search again, add the tags and details of newer posts, "
        "and rebuild",
    )
    sync.add_argument(
        "--export", metavar="DIR", help="the export (default: the one the database was built from)"
    )
    sync.add_argument(
        "--no-build",
        dest="no_build",
        action="store_true",
        help="fetch only; build the database later",
    )
    _common_api_flags(sync)
    sync.set_defaults(func=_cmd_api_sync)

    topup = subs.add_parser(
        "topup",
        help="add the tags and details of posts newer than a database built from "
        "the site's exports",
        description="Fetches the tags and details of the posts newer than the newest "
        "one in the database (all of them, or what the query flags select) and adds "
        "them without a rebuild.",
    )
    topup.add_argument("--search", metavar="TERMS", help="only posts this booru search finds")
    topup.add_argument(
        "--into", metavar="DIR", help="where the fetched export is kept (default <root>/exports/)"
    )
    _common_api_flags(topup)
    add_filter_flags(topup)
    topup.set_defaults(func=_cmd_api_topup, sort_by=None, top_n=None, seed=None, on_missing=None)


def add_db_exchange_parsers(db_subs: argparse._SubParsersAction) -> None:
    """Add ``boorulab db export``, ``db append``, ``db download`` and ``db update`` to the
    ``db`` command."""
    from .cli_query import add_filter_flags
    from .cli_sites import add_site_module_flag

    export = db_subs.add_parser(
        "export",
        help="write part of the database as a BooruLab export",
        description="What the query flags select (everything without them), with the "
        "tags, pools and aliases the posts use. 'db build --from DIR' turns "
        "it back into a database; parquet keeps types, csv opens anywhere.",
    )
    export.add_argument("directory", metavar="DIR", help="the folder to write the export into")
    export.add_argument("--root", default=".", help="workspace directory")
    export.add_argument(
        "--columns",
        metavar="A,B,C",
        help="optional post columns to keep (id, md5, rating, tags, "
        "file_ext and score are always written)",
    )
    export.add_argument(
        "--format",
        choices=("parquet", "csv"),
        default="parquet",
        help="parquet, or csv to open elsewhere",
    )
    export.add_argument(
        "--tags",
        choices=("used", "all"),
        default="used",
        help="the tags the posts use, or the whole vocabulary",
    )
    export.add_argument(
        "--no-pools", dest="no_pools", action="store_true", help="leave out the pools"
    )
    export.add_argument(
        "--no-aliases", dest="no_aliases", action="store_true", help="leave out the tag aliases"
    )
    export.add_argument(
        "--replace", action="store_true", help="overwrite an earlier export in the same directory"
    )
    export.add_argument("--plain", action="store_true", help="plain progress lines instead of bars")
    export.add_argument("--json", action="store_true", help="machine-readable output")
    add_filter_flags(export)
    export.set_defaults(func=_cmd_db_export, sort_by=None, top_n=None, seed=None, on_missing=None)

    append = db_subs.add_parser(
        "append", help="add a BooruLab export's new posts to the database, no rebuild"
    )
    append.add_argument(
        "directory", metavar="DIR", help="the export folder to add to this database"
    )
    append.add_argument("--root", default=".", help="workspace directory")
    append.add_argument("--plain", action="store_true", help="plain progress lines instead of bars")
    append.set_defaults(func=_cmd_db_append)

    download = db_subs.add_parser(
        "download",
        help="download the export files a site lists",
        description="Asks the site for the list of its export files and downloads those "
        "this workspace lacks, one at a time. Each is checked against the size and "
        "checksum the list gives. If a download is stopped, the same command carries it "
        "on. An export holds each post's tags and "
        "details as they were on its date. It holds no images or videos: those are "
        "downloaded only when you save posts. Only the files BooruLab reads are taken, "
        "and this command contacts the site only when you run it. With --build it then "
        "builds the database, and with --topup adds the tags and details of posts "
        "newer than the exports, through the site's API.",
    )
    download.add_argument("--root", default=".", help="workspace directory")
    download.add_argument(
        "--site",
        default=None,
        metavar="NAME",
        help="the site whose exports to get: by default the one this workspace's "
        "database was built from, else the default site ('boorulab sites' lists them)",
    )
    add_site_module_flag(download)
    download.add_argument(
        "--tables",
        metavar="A,B",
        help="only these tables, such as posts,tags: by default every table the site's "
        "profile and the enabled extensions read",
    )
    download.add_argument(
        "--build",
        action="store_true",
        help="build the database afterwards: only the tables whose export changed",
    )
    download.add_argument(
        "--topup",
        action="store_true",
        help="after the build, add the tags and details of posts newer than the "
        "exports, through the site's API",
    )
    _update_flags(download)
    download.set_defaults(func=_cmd_db_download)

    update = db_subs.add_parser(
        "update",
        help="bring a database up to date, using whatever its site offers",
        description="For a database built from a site's exports: downloads the "
        "site's current export files for the database's tables, where the site lists them "
        "and this workspace lacks them, rebuilds what changed, then adds the tags and details of newer posts through its API where it has one. "
        "For a database fetched through an API: runs the same search again, adds the "
        "tags and details of the newer posts it finds, and rebuilds. It updates tags and "
        "details only. Images and videos you saved are not touched, and none is "
        "downloaded.",
    )
    update.add_argument("--root", default=".", help="workspace directory")
    add_site_module_flag(update)
    only = update.add_mutually_exclusive_group()
    only.add_argument(
        "--exports-only",
        dest="exports_only",
        action="store_true",
        help="only the export files and the rebuild, nothing through the API: posts "
        "added through it earlier that the new files lack are removed from the database",
    )
    only.add_argument(
        "--posts-only",
        dest="posts_only",
        action="store_true",
        help="leave the export files as they are, and only add the tags and details of "
        "newer posts, through the API",
    )
    _update_flags(update)
    update.set_defaults(func=_cmd_db_update)


def _update_flags(parser: argparse.ArgumentParser) -> None:
    """The flags ``db download`` and ``db update`` share."""
    parser.add_argument(
        "--remove-older",
        dest="remove_older",
        action="store_true",
        help="delete the tables' other export files once the new ones are checked",
    )
    parser.add_argument(
        "--memory",
        default="50%",
        metavar="SPEC",
        help="how much memory the build may use, as 'boorulab db build' takes it",
    )
    parser.add_argument(
        "--rate",
        type=float,
        metavar="PER_SECOND",
        help="requests a second; at most the site's own limit",
    )
    parser.add_argument(
        "--max-requests",
        dest="max_requests",
        type=int,
        metavar="N",
        help="read at most this many pages of posts; a retry, or a request made to prepare "
        "the search, counts as a page (default: the site profile's number, 200 for the "
        "built-in sites)",
    )
    parser.add_argument(
        "--anonymous",
        action="store_true",
        help="send the API no credentials even if some are stored",
    )
    parser.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="say what would be done, with each file's address, and do nothing",
    )
    parser.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


__all__ = ["add_api_parsers", "add_auth_parsers", "add_db_exchange_parsers"]
