"""The ``resize`` subcommand: resize and convert a directory of downloaded files.

Works on any directory, so it needs no database -- the files and their tag sidecars
are all it reads. ``--dry-run`` lists where each output would go.
"""

from __future__ import annotations

import argparse
import json
import sys
from .cli_logs import report_error
from .units import EXIT_INTERRUPTED
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .options import ImagePolicy


def _policy(args: argparse.Namespace) -> ImagePolicy:
    from .options import ImagePolicy

    return ImagePolicy(
        max_short_side=args.max_short_side,
        ext=args.ext,
        quality=args.quality,
        webp_lossless=args.webp_lossless,
        linear_light=not args.no_linear_light,
        on_no_work=args.on_no_work,
        delete_original=args.delete_original,
        output_dir=args.out,
        sidecars=args.sidecars,
        overwrite=args.overwrite,
        threads=args.workers,
    )


def _cmd_resize(args: argparse.Namespace) -> int:
    from pydantic import ValidationError

    from .errors import BooruLabError
    from .events import Cancellation
    from .images import plan_images, resize_images
    from .reporters import PlainReporter, RichReporter

    try:
        policy = _policy(args)
        if args.dry_run:
            plan = plan_images(args.source, policy)
            if args.json:
                print(plan.write_json())
            else:
                for source, output in plan.head(args.show).iter_rows():
                    print(f"  {source}\n    -> {output}")
                if plan.height > args.show:
                    print(f"  ... and {plan.height - args.show:,} more")
                print(f"\n{plan.height:,} files; dry run: nothing was written")
            return 0
        reporter = PlainReporter() if args.plain else RichReporter()
        cancel = Cancellation()
        try:
            if isinstance(reporter, RichReporter):
                with reporter:
                    report = resize_images(args.source, policy, reporter=reporter, cancel=cancel)
            else:
                report = resize_images(args.source, policy, reporter=reporter, cancel=cancel)
        except KeyboardInterrupt:
            cancel.cancel()
            print("\ncancelled; finished files are kept, the next run skips them", file=sys.stderr)
            return EXIT_INTERRUPTED
    except ValidationError as exc:
        item = exc.errors()[0]
        where = ".".join(str(p) for p in item.get("loc", ())) or "options"
        print(f"error: {where}: {item.get('msg', exc)}", file=sys.stderr)
        return 2
    except BooruLabError as exc:
        report_error(exc)
        return 2

    if args.json:
        print(json.dumps({"summary": report.summary(), "elapsed": report.elapsed}, indent=2))
    else:
        print(f"\n{report.describe()}")
        for row in report.failed.head(10).iter_rows(named=True):
            print(f"  failed: {row['source']}: {row['reason']}")
    if args.report:
        print(f"  report saved to {report.save(args.report)}")
    return 0 if report.failed.is_empty() else 1


def add_resize_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab resize`` to the command line."""
    parser = subparsers.add_parser(
        "resize",
        help="resize and convert downloaded images, keeping alpha, depth and profiles",
        description=(
            "Downscales images whose shorter side exceeds --max-short-side and/or "
            "converts them with --ext. Files that need neither are copied byte for "
            "byte (or left alone in place). Video and flash are passed over. Tag "
            "sidecars (.txt) follow their images."
        ),
    )
    parser.add_argument("source", help="directory of downloaded files (walked recursively)")
    parser.add_argument(
        "--out",
        metavar="DIR",
        default=None,
        help="where outputs go, mirroring the source layout (default: in place)",
    )
    parser.add_argument(
        "--max-short-side",
        type=int,
        default=None,
        metavar="N",
        help="downscale so the shorter side is at most N pixels",
    )
    parser.add_argument(
        "--ext",
        default="same",
        choices=["same", "png", "jpg", "webp"],
        help="output format (default: keep each file's own)",
    )
    parser.add_argument(
        "--quality", type=int, default=90, metavar="Q", help="for jpg and lossy webp (default 90)"
    )
    parser.add_argument("--webp-lossless", action="store_true", help="encode webp losslessly")
    parser.add_argument(
        "--no-linear-light",
        action="store_true",
        help="resample gamma-encoded values: faster, darkens fine detail",
    )
    parser.add_argument(
        "--on-no-work",
        default="passthrough",
        choices=["passthrough", "reencode"],
        help="what to do with a file needing neither resize nor conversion",
    )
    parser.add_argument(
        "--delete-original",
        action="store_true",
        help="remove each source once its output is written",
    )
    parser.add_argument(
        "--sidecars",
        default="copy",
        choices=["copy", "move", "leave"],
        help="what happens to each image's .txt tag file (default copy)",
    )
    parser.add_argument("--overwrite", action="store_true", help="redo outputs that already exist")
    parser.add_argument(
        "--workers", type=int, default=None, metavar="N", help="files processed at once (default 4)"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="list where each output would go, write nothing"
    )
    parser.add_argument(
        "--show", type=int, default=10, metavar="N", help="list this many of the files in the plan"
    )
    parser.add_argument(
        "--report", metavar="FILE", help="write the per-file outcome to a parquet file"
    )
    parser.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=_cmd_resize)
