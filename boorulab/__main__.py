"""Command-line entry point.

Deliberately thin. Recipes are the real interface -- this exists for the things that
are awkward to write a script for: building the database, checking what is present,
inspecting the registries, one-off queries and downloads, and running a profile that
a recipe or a GUI saved (``boorulab run profile.json``).
"""

from __future__ import annotations

import argparse
import errno
from contextlib import nullcontext
import json
import os
import sys
from pathlib import Path


# The package's __init__ has already applied --threads (boorulab/_threads.py): it has
# to happen before polars is imported, and the package is imported before this module.

from .registry import POST, REGISTRY, schema_rows  # noqa: E402
from .cli_logs import add_log_flags, configure, report_error, take_log_flags  # noqa: E402
from .units import EXIT_INTERRUPTED
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Reporter
    from .events import Cancellation


def _cmd_db_status(args: argparse.Namespace) -> int:
    from .db import db_status

    status = db_status(args.root)
    if args.json:
        import dataclasses

        print(json.dumps(dataclasses.asdict(status), indent=2, default=str))
        return 0
    print("\n".join(status.lines()))
    return 0 if status.ready else 1


def _cmd_db_build(args: argparse.Namespace) -> int:
    from .db import build_database
    from .errors import ConfigError, DbNotFoundError, MalformedExportError
    from .events import Cancellation
    from .reporters import PlainReporter, RichReporter

    reporter = PlainReporter() if args.plain else RichReporter()
    cancel = Cancellation()
    if args.from_export:
        return _build_from_export(args, reporter, cancel)
    try:
        with reporter if isinstance(reporter, RichReporter) else nullcontext():
            build_database(
                args.root,
                posts=Path(args.posts) if args.posts else None,
                tags=Path(args.tags) if args.tags else None,
                pools=Path(args.pools) if args.pools else None,
                reporter=reporter,
                cancel=cancel,
                force=(True if args.force == [] else tuple(args.force or ())),
                keep_csv=args.keep_csv,
                keep_intermediate=args.keep_intermediate,
                count_lines=not args.no_line_count,
                memory=args.memory,
                site=args.site,
            )
    except (DbNotFoundError, MalformedExportError, ConfigError) as exc:
        report_error(exc)
        return 2
    except KeyboardInterrupt:
        cancel.cancel()
        print("\ncancelled; partial work left in .work/ and can be resumed", file=sys.stderr)
        return EXIT_INTERRUPTED
    return 0


def _build_from_export(args: argparse.Namespace, reporter: Reporter, cancel: Cancellation) -> int:
    from .db.from_export import build_from_export
    from .errors import BooruLabError
    from .reporters import RichReporter

    try:
        with reporter if isinstance(reporter, RichReporter) else nullcontext():
            built = build_from_export(
                args.root,
                args.from_export,
                reporter=reporter,
                cancel=cancel,
                force=args.force is not None,
                memory=args.memory,
                keep_intermediate=args.keep_intermediate,
                site=args.site,
            )
    except BooruLabError as exc:
        report_error(exc)
        return 2
    except KeyboardInterrupt:
        cancel.cancel()
        print("\ncancelled", file=sys.stderr)
        return EXIT_INTERRUPTED
    if built:
        print(f"built {', '.join(built)} from {args.from_export}")
    return 0


def _cmd_filters(args: argparse.Namespace) -> int:
    """List registered filters -- the registry's contents, as data or as a table."""
    entity = args.entity
    if entity not in REGISTRY.entities():
        print(
            f"no filters registered for entity {entity!r}; "
            f"known entities: {', '.join(REGISTRY.entities())}",
            file=sys.stderr,
        )
        return 1

    rows = schema_rows(entity)
    if args.json:
        print(json.dumps(list(rows), indent=2))
        return 0

    width = max(len(r["name"]) for r in rows)
    print(f"{len(rows)} filters for {entity!r}, in the order they are applied:\n")
    for row in rows:
        scope = f" [{', '.join(row['media'])} only]" if row["media"] else ""
        unit = f" ({row['unit']})" if row["unit"] else ""
        print(f"  {row['cost']:>4}  {row['name']:<{width}}{unit}{scope}")
        if row["help"]:
            print(f"        {row['help']}")
    return 0


def _cmd_attributes(args: argparse.Namespace) -> int:
    """List what a post has, for naming templates and tag files."""
    from .attributes import attribute_rows
    from .cli_sites import _site_for
    from .template import filter_rows

    site = _site_for(args)[0]
    rows = attribute_rows(args.entity, site=site)
    if args.json:
        print(json.dumps({"attributes": rows, "filters": filter_rows()}, indent=2, default=str))
        return 0
    width = max(len(r["name"]) for r in rows)
    print(
        f"{len(rows)} attributes for a {args.entity} on {site.name}; use them as "
        "{name} in --filename, --subdir and tag templates:"
    )
    print()
    for row in rows:
        kind = f"{row['dtype']}, {row['source']}"
        print(f"  {row['name']:<{width}}  ({kind})")
        if row["help"]:
            print(f"  {'':<{width}}  {row['help']}")
    print()
    print("filters, applied after formatting as {name|filter} or {name|filter:arg}:")
    print()
    filters = [
        (
            "|"
            + row["name"]
            + ("" if row["argument"] == "none" else ":" + row["argument"].upper()),
            row["help"],
        )
        for row in filter_rows()
    ]
    width = max(len(usage) for usage, _ in filters)
    for usage, text in filters:
        print(f"  {usage:<{width}}  {text}")
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    """Emit a JSON Schema: a query's, which a UI generates its form from; a collection's
    file; or a site profile's, for an editor or a tool that writes them."""
    if args.of == "collection":
        from . import formats
        from .options import Profile

        schema = Profile.model_json_schema()
        schema.setdefault("properties", {})[formats.KEY] = {
            "type": "integer",
            "minimum": 1,
            "description": "The file's format; written by BooruLab, read as 1 when absent.",
        }
    elif args.of == "site":
        from .sites.base import Site

        schema = Site.model_json_schema()
    else:
        from .options import build_query_model

        schema = build_query_model(args.entity, f"{args.entity.title()}Query").model_json_schema()
    print(json.dumps(schema, indent=2))
    return 0


class _Parser(argparse.ArgumentParser):
    """An argument parser that reads a command's optional positionals around its options
    on every Python BooruLab runs on.

    Before 3.12, argparse fills two optional positionals in a row, such as ``call``'s
    operation and input, from the first run of words alone: ``boorulab call count --root
    X '{...}'`` gives the operation, leaves the input empty and calls the JSON an
    unrecognized argument. Here such a leftover word fills the next optional positional
    still empty, in the order they were declared, as 3.12 and later do themselves. A word
    that looks like an option stays unrecognized, and so does one with no place left.
    Subparsers are made of this class too (``add_subparsers`` uses the parser's own)."""

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        namespace, extras = super().parse_known_args(args, namespace)
        return namespace, self._place_left_over(namespace, extras)

    def _place_left_over(self, namespace: argparse.Namespace, extras: list[str]) -> list[str]:
        """Put each leftover word into the next optional positional still empty, read as
        argparse reads one it places itself: through the positional's ``type`` and
        ``choices``, a word they refuse an error. Returns the words with no place."""
        empty = [
            action
            for action in self._actions
            if not action.option_strings
            and action.nargs == argparse.OPTIONAL
            and getattr(namespace, action.dest, None) is action.default
        ]
        kept: list[str] = []
        for word in extras:
            if empty and (word == "-" or not word.startswith(tuple(self.prefix_chars))):
                action = empty.pop(0)
                try:
                    value = self._get_values(action, [word])
                except argparse.ArgumentError as refused:
                    self.error(str(refused))
                setattr(namespace, action.dest, value)
            else:
                kept.append(word)
        return kept


def build_parser() -> argparse.ArgumentParser:
    """The ``boorulab`` command line: every subcommand, with its flags and help."""
    parser = _Parser(
        prog="boorulab",
        description=(
            "BooruLab: query and filter an imageboard's whole catalogue on your disk, "
            "then save exactly what you want. A database is built from a site's export "
            "files ('boorulab db download', or files you put there yourself) and holds "
            "each post's tags and details as of their date, not its image or video; a "
            "site without exports is reached through its API ('boorulab api')."
        ),
    )
    add_log_flags(parser)
    parser.add_argument(
        "--no-extensions",
        action="store_true",
        help="run without loading any extension (those in the config "
        "folder's extensions, and installed ones); a site module still runs",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    filters = subs.add_parser("filters", help="list the registered filters")
    filters.add_argument("--entity", default=POST, help="post, pool, ...")
    filters.add_argument("--json", action="store_true", help="machine-readable output")
    filters.set_defaults(func=_cmd_filters)

    attributes = subs.add_parser(
        "attributes", help="list what a post has, for filename and tag templates"
    )
    attributes.add_argument("--entity", default=POST, help="the kind of row: post, pool, ...")
    attributes.add_argument(
        "--site", dest="name", default=None, help="a registered site (default: the workspace's)"
    )
    attributes.add_argument("--root", default=".", help="workspace directory")
    attributes.add_argument("--json", action="store_true", help="machine-readable output")
    attributes.set_defaults(func=_cmd_attributes)

    schema = subs.add_parser(
        "schema", help="print the JSON Schema of a query, a collection's file or a site profile"
    )
    schema.add_argument(
        "--of",
        choices=("query", "collection", "site"),
        default="query",
        help="what the schema is of (default: a query, of the --entity)",
    )
    schema.add_argument("--entity", default=POST, help="the kind of row: post, pool, ...")
    schema.set_defaults(func=_cmd_schema)

    from .cli_download import add_get_parser
    from .cli_images import add_resize_parser
    from .cli_lists import add_lists_parser
    from .cli_locale import add_locale_parser
    from .cli_pools import add_pools_parser
    from .cli_query import add_query_parser
    from .cli_run import add_run_parser
    from .cli_sites import add_site_module_flag, add_sites_parsers
    from .cli_tags import add_prompt_parsers, add_tags_parsers

    from .cli_api import add_api_parsers, add_auth_parsers, add_db_exchange_parsers
    from .cli_agent import add_agent_parsers
    from .cli_app import add_app_parser
    from .cli_call import add_call_parser

    add_app_parser(subs)
    add_agent_parsers(subs)
    add_call_parser(subs)
    add_sites_parsers(subs)
    add_auth_parsers(subs)
    add_api_parsers(subs)
    add_query_parser(subs)
    add_tags_parsers(subs)
    add_prompt_parsers(subs)
    add_get_parser(subs)
    add_resize_parser(subs)
    add_pools_parser(subs)
    add_lists_parser(subs)
    add_locale_parser(subs)
    add_run_parser(subs)
    from .cli_update import add_update_parser

    add_update_parser(subs)

    db = subs.add_parser("db", help="build and inspect the local database")
    db_subs = db.add_subparsers(dest="db_command", required=True)

    status = db_subs.add_parser(
        "status", help="which export files are there, and what is built from them"
    )
    status.add_argument("--root", default=".", help="workspace directory")
    status.add_argument("--json", action="store_true", help="machine-readable output")
    status.set_defaults(func=_cmd_db_status)

    build = db_subs.add_parser(
        "build",
        help="build the database from the export files in the workspace",
        description=(
            "Builds from the posts-*.csv.gz and tags-*.csv.gz under the workspace (or "
            "./samples): put there by 'boorulab db download' where the site lists its "
            "exports, or by you. Nothing is asked of a site. The site is recognised "
            "from the posts header; --site names it instead."
        ),
    )
    build.add_argument("--root", default=".", help="workspace directory")
    build.add_argument(
        "--site",
        default=None,
        metavar="NAME",
        help="read the exports as this site ('boorulab sites' lists them)",
    )
    add_site_module_flag(build)
    build.add_argument("--posts", help="explicit path to the posts export")
    build.add_argument("--tags", help="explicit path to the tags export")
    build.add_argument("--pools", help="explicit path to the pools export (optional)")
    build.add_argument(
        "--force",
        nargs="*",
        metavar="TABLE",
        default=None,
        help="rebuild even if current: alone, every table; or name tables "
        "(tags, posts, pools); the tables that depend on them are rebuilt with them",
    )
    build.add_argument(
        "--keep-csv", action="store_true", help="keep the decompressed CSV instead of deleting it"
    )
    build.add_argument(
        "--keep-intermediate", action="store_true", help="keep the stage-1 parquet, for debugging"
    )
    build.add_argument(
        "--no-line-count",
        action="store_true",
        help="skip counting physical lines (one extra pass over the CSV)",
    )
    build.add_argument(
        "--memory",
        default="50%",
        metavar="SPEC",
        help=(
            "how much memory the ingest may use: a percentage of what is currently "
            "free (default 50%%) or an absolute size such as 4GB. Bigger means fewer, "
            "larger batches and a faster build; memory is measured during every "
            "batch, so the next one shrinks rather than swapping if the budget is optimistic."
        ),
    )
    build.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool (each worker holds buffers)",
    )
    build.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )
    build.add_argument(
        "--from",
        dest="from_export",
        metavar="DIR",
        help="build from a BooruLab export (an API fetch, or 'db export') "
        "instead of the site's exports",
    )
    build.set_defaults(func=_cmd_db_build)
    add_db_exchange_parsers(db_subs)

    return parser


def _make_console_utf8_safe() -> None:
    """Stop non-ASCII tag names from crashing output on a Windows console.

    The tag vocabulary is genuinely multilingual -- the real export contains Japanese
    names among others -- and a Windows terminal defaults to an older codepage such as
    cp1252, where printing one raises UnicodeEncodeError and takes down the whole
    command. Reconfiguring to UTF-8 with replacement keeps output readable instead of
    fatal; a terminal that cannot render a glyph shows a placeholder rather than
    aborting.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # pragma: no cover - detached or odd stream
            pass
    # The process's own console streams only: a test's captured ones are left alone.
    if sys.stdout is sys.__stdout__ and sys.stdout is not None:
        sys.stdout = _PipeSafe(sys.stdout)
    if sys.stderr is sys.__stderr__ and sys.stderr is not None:
        sys.stderr = _PipeSafe(sys.stderr)


def _reader_gone(exc: OSError) -> bool:
    """The other end of a pipe has closed: ``| head`` read what it wanted. Windows says
    so with EINVAL rather than EPIPE."""
    return isinstance(exc, BrokenPipeError) or exc.errno in (errno.EPIPE, errno.EINVAL)


class _PipeSafe:
    """A console stream that outlives its reader.

    ``boorulab db build | head`` closes the pipe after a line, and the next write would
    raise and end the build half done. Once the reader has gone, what is written goes
    nowhere and the command finishes its work; any other failure is raised as before.
    """

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        try:
            return self._stream.write(text)
        except OSError as exc:
            if not _reader_gone(exc):
                raise
            self._discard()
            return len(text)

    def flush(self) -> None:
        try:
            self._stream.flush()
        except OSError as exc:
            if not _reader_gone(exc):
                raise
            self._discard()

    def _discard(self) -> None:
        # The stream's own descriptor now points at the null device, so what is still
        # buffered, and the flush at exit, go nowhere instead of failing again.
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, self._stream.fileno())
            os.close(null)
        except (OSError, ValueError):  # pragma: no cover - a stream with no descriptor
            pass

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def main(argv: list[str] | None = None) -> int:
    """Run ``boorulab`` with ``argv`` (the command line's own by default); returns the exit status."""
    import warnings

    from .diagnostics import BooruLabWarning

    _make_console_utf8_safe()
    # The commands print diagnostics themselves, in their own format.
    warnings.simplefilter("ignore", BooruLabWarning)
    from .errors import BooruLabError
    from .sites import load_site_folder, load_site_modules

    flags, argv = take_log_flags(sys.argv[1:] if argv is None else list(argv))
    configure(verbose=flags.verbose, debug=flags.debug, file=flags.log)
    try:
        # Sites defined outside the library, before any command asks for one: the sites
        # folder's files (one that does not load is said, and the rest go on), then the
        # modules named.
        for item in load_site_folder():
            if item["error"]:
                print(f"warning: {item['file']} was not read: {item['error']}", file=sys.stderr)
        load_site_modules(os.environ.get("BOORULAB_SITE_MODULES", "").split(os.pathsep))
    except (BooruLabError, ImportError) as exc:
        report_error(exc)
        return 2
    # Before the parser is built, so an extension's filters have their flags.
    if "--no-extensions" not in argv:
        _load_extensions()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        load_site_modules(getattr(args, "site_module", ()))
    except (BooruLabError, ImportError) as exc:
        report_error(exc)
        return 2
    return args.func(args)


def _load_extensions() -> None:
    """Every command runs with the extensions the app has, so a profile, filter or
    operation one adds works here too. One that does not load is said, and the rest go
    on; settings that cannot be read leave them all out, and say so."""
    from .errors import BooruLabError
    from .cli_app import configured_extensions

    try:
        loaded = configured_extensions()
    except BooruLabError as exc:
        print(f"warning: no extensions were loaded: {exc}", file=sys.stderr)
        return
    for ext in loaded:
        if ext.error:
            print(f"warning: extension {ext.id} did not load: {ext.error}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
