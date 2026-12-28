"""The ``get`` subcommand: query and download in one call.

Recipes remain the real interface for anything repeated -- this exists so a one-off
job does not need a file, and so the download path can be exercised straight after a
``query`` that looked right.

Its filter flags come from the same registry walk as ``query``, so the two commands
cannot drift apart, and a new filter appears in both at once.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import sys

from .cli_query import _seeded, add_filter_flags, build_query
from .cli_logs import report_error
from .units import DOWNLOAD_CONCURRENCY, DOWNLOAD_SPLITS, EXIT_INTERRUPTED, megabytes
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pydantic import ValidationError

    from .options import DownloadOptions
    from .workspace import Workspace
    import polars as pl
    from .collect import PostSet
    from .download import DownloadReport


def _options(args: argparse.Namespace) -> DownloadOptions:
    from .options import CdnLayout, DownloadOptions

    layout = CdnLayout(base_url=args.base_url, variant=args.variant)
    # Only what was actually given is passed, so the model's own rule for the old
    # shorthands applies unchanged: --filename-from and --filename together is an
    # error there, not something this file has to re-implement.
    naming = {
        key: getattr(args, key)
        for key in ("filename", "subdir", "filename_from", "subdir_by", "on_collision")
        if getattr(args, key) is not None
    }
    return DownloadOptions(
        cdn=layout,
        concurrency=args.concurrency,
        split_large_files=args.splits,
        adaptive_concurrency=not args.fixed_concurrency,
        max_retries=args.retries,
        try_alt_sources=not args.no_alt_sources,
        verify_size=not args.no_verify_size,
        verify_md5=not args.no_verify_md5,
        check_free_space=not args.no_space_check,
        max_speed=args.max_speed,
        skip_existing=not args.overwrite,
        **naming,
    )


def _render_plan(plan: pl.DataFrame, limit: int) -> str:
    import polars as pl

    sizes = plan["expected_size"].cast(pl.Int64)
    lines = [
        "",
        f"{plan.height:,} posts, {megabytes(int(sizes.sum() or 0), plan.height, sizes.null_count())}",
        "",
    ]
    for row in plan.head(limit).iter_rows(named=True):
        size = "?" if row["expected_size"] is None else megabytes(row["expected_size"])
        lines.append(f"  {size:>9}  {row['url']}")
        lines.append(f"  {'':>9}  -> {row['path']}")
    if plan.height > limit:
        lines.append(f"  ... and {plan.height - limit:,} more")
    return "\n".join(lines)


def _cmd_get(args: argparse.Namespace) -> int:

    from pydantic import ValidationError
    from .errors import BooruLabError
    from .workspace import Workspace

    try:
        workspace = Workspace(args.root).load_db()
        query = _seeded(build_query(args))
        options = _options(args)
        options.cdn.check(workspace.site, field_path=("variant",))
    except ValidationError as exc:
        print(f"error: {_first_error(exc)}", file=sys.stderr)
        return 2
    except (BooruLabError, ValueError) as exc:
        report_error(exc)
        return 2

    from .cli_query import report_diagnostics

    try:  # a misspelt tag is found here, when the query first meets the database
        report_diagnostics(workspace, query, as_json=args.json)
        if not args.json:
            from .diagnostics import naming_diagnostics

            for item in naming_diagnostics(options):
                print(f"warning: {item.message}", file=sys.stderr)
        posts = workspace.collect(query)
    except BooruLabError as exc:
        report_error(exc)
        return 2
    if not posts:
        print("no posts match; nothing to download", file=sys.stderr)
        return 1

    try:
        plan = workspace.plan_download(posts, args.out, options)
    except BooruLabError as exc:
        report_error(exc)
        return 2
    if args.dry_run:
        if args.json:
            print(plan.write_json())
        else:
            print(_render_plan(plan, args.show))
            print("\ndry run: nothing was downloaded")
        return 0

    report = _download(args, workspace, posts, options)
    if report is None:
        return EXIT_INTERRUPTED
    _print_download(args, report)
    if args.tag_files or args.tag_counts:
        _write_tag_files(args, workspace, posts, report)
    return 0 if report.failed.is_empty() else 1


def _download(
    args: argparse.Namespace, workspace: Workspace, posts: PostSet, options: DownloadOptions
) -> DownloadReport | None:
    """Download with a progress display; None when Ctrl+C stopped it."""
    from .events import Cancellation
    from .reporters import PlainReporter, RichReporter

    reporter = PlainReporter() if args.plain else RichReporter()
    cancel = Cancellation()
    try:
        with reporter if isinstance(reporter, RichReporter) else nullcontext():
            return workspace.download(
                posts, args.out, options=options, reporter=reporter, cancel=cancel
            )
    except KeyboardInterrupt:
        cancel.cancel()
        print(
            "\ncancelled; partial files are kept as .part and the next run resumes them",
            file=sys.stderr,
        )
        return None


def _print_download(args: argparse.Namespace, report: DownloadReport) -> None:
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print(f"\n{report.describe()}")
        print(f"  written to {args.out}")
        if not report.failed.is_empty():
            print(f"  {report.failed.height} failed; re-run to retry them")
        if not report.missing.is_empty():
            print(f"  {report.missing.height} unavailable from every known source")
    if args.report:
        path = report.save(args.report)
        print(f"  report saved to {path}")


def _write_tag_files(
    args: argparse.Namespace, workspace: Workspace, posts: PostSet, report: DownloadReport
) -> None:
    from .tagfiles import TagPipeline

    tags = workspace.write_tag_files(posts, TagPipeline.default(), report=report)
    print(f"  tag files: {tags.describe()}")
    if args.tag_counts:
        written = tags.save_counts(args.tag_counts)
        print(f"  tag counts: {len(written)} CSVs in {args.tag_counts}")


def _first_error(exc: ValidationError) -> str:
    """The message a person needs from a pydantic error, without its boilerplate."""
    item = exc.errors()[0]
    where = ".".join(str(p) for p in item.get("loc", ())) or "options"
    message = str(item.get("msg", exc)).removeprefix("Value error, ")
    return f"{where}: {message}"


def add_get_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab get`` to the command line."""
    parser = subparsers.add_parser(
        "get",
        help="query and download matching posts",
        description=(
            "Downloads post files from the static CDN. Use 'query' first to check a "
            "selection, or --dry-run here to see exactly what would be fetched."
        ),
    )
    parser.add_argument("--root", default=".", help="workspace directory")
    parser.add_argument("--out", "-o", required=True, metavar="DIR", help="where the files go")
    parser.add_argument(
        "--dry-run", action="store_true", help="print the URLs and destinations, download nothing"
    )
    parser.add_argument(
        "--show", type=int, default=10, metavar="N", help="how many rows --dry-run prints"
    )
    parser.add_argument(
        "--report", metavar="FILE", help="write the per-post outcome to a parquet file"
    )

    parser.add_argument(
        "--sort-by", dest="sort_by", default=None, help="score_desc, date_asc, random, ..."
    )
    parser.add_argument(
        "--top-n",
        dest="top_n",
        type=int,
        default=None,
        help="download only the first N after sorting",
    )
    parser.add_argument("--seed", type=int, default=None, help="makes --sort-by random repeatable")
    parser.add_argument(
        "--on-missing",
        dest="on_missing",
        default=None,
        choices=["keep", "drop"],
        help="what to do with posts whose value is unknown (default keep)",
    )

    transfer = parser.add_argument_group("transfer")
    transfer.add_argument(
        "--concurrency",
        type=int,
        default=DOWNLOAD_CONCURRENCY,
        metavar="N",
        help=f"ceiling on simultaneous transfers "
        f"(default {DOWNLOAD_CONCURRENCY}); reduced "
        f"automatically while the server pushes back",
    )
    transfer.add_argument(
        "--splits",
        type=int,
        default=DOWNLOAD_SPLITS,
        metavar="N",
        help=f"range connections to open within one large file, "
        f"aria2's -x (default {DOWNLOAD_SPLITS}; "
        f"1 disables)",
    )
    transfer.add_argument(
        "--fixed-concurrency",
        action="store_true",
        help="never reduce concurrency in response to 429/503",
    )
    transfer.add_argument(
        "--retries", type=int, default=4, metavar="N", help="tries per file after the first"
    )
    transfer.add_argument(
        "--base-url",
        default=None,
        help="static file host, without a trailing slash (default: the "
        "site's own; e621's is https://static1.e621.net/data)",
    )
    transfer.add_argument(
        "--variant",
        default="original",
        help="which of the site's files: 'original', or on e621 "
        "'sample', the CDN's smaller preview, where one exists",
    )

    naming = parser.add_argument_group(
        "naming",
        "Templates over post attributes; 'boorulab attributes' lists them.",
    )
    naming.add_argument(
        "--filename",
        metavar="TEMPLATE",
        default=None,
        help="e.g. '{artist|slug}/{id:07d}_{score}' (default '{id}'); "
        "the extension is appended automatically",
    )
    naming.add_argument(
        "--subdir",
        metavar="TEMPLATE",
        default=None,
        help="a subdirectory template, e.g. '{ext}' or '{rating}/{year}'",
    )
    naming.add_argument(
        "--on-collision",
        dest="on_collision",
        default=None,
        choices=["suffix", "error"],
        help="when two posts render to the same name (default suffix)",
    )
    naming.add_argument(
        "--filename-from",
        default=None,
        choices=["id", "md5"],
        dest="filename_from",
        help="shorthand for --filename '{id}'/'{md5}'",
    )
    naming.add_argument(
        "--subdir-by",
        default=None,
        choices=["none", "ext", "media"],
        dest="subdir_by",
        help="shorthand for --subdir '{file_ext}' / '{media}'",
    )
    transfer.add_argument(
        "--overwrite", action="store_true", help="re-download files already present"
    )
    transfer.add_argument(
        "--no-verify-size",
        action="store_true",
        help="accept a file whose length differs from the database",
    )
    transfer.add_argument(
        "--no-verify-md5",
        action="store_true",
        help="keep an original whose md5 differs from the site's",
    )
    transfer.add_argument(
        "--no-space-check",
        action="store_true",
        help="start even when the folder's disk looks too full",
    )
    transfer.add_argument(
        "--max-speed",
        type=int,
        default=None,
        metavar="BYTES",
        help="bytes per second at most, across every transfer (default: no limit)",
    )
    transfer.add_argument(
        "--no-alt-sources",
        action="store_true",
        help="do not fall back to the links in a post's source column",
    )
    transfer.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )

    tagging = parser.add_argument_group(
        "tag files", "A .txt beside each file that landed, named to match it."
    )
    tagging.add_argument(
        "--tag-files",
        action="store_true",
        help="write a tag sidecar beside each file after downloading; a "
        "profile's tag_files options say more",
    )
    tagging.add_argument(
        "--tag-counts",
        metavar="DIR",
        default=None,
        help="write tags.csv and per-category counts here (implies --tag-files)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool; the first scan of a session holds about "
        "75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB, 60%% slower)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    add_filter_flags(parser)
    parser.set_defaults(func=_cmd_get)
