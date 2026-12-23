"""``boorulab update``: whether a newer BooruLab is out, and for the portable zip, getting
it ready for ``update.bat`` (:mod:`boorulab.updates`); with ``--extensions``, whether
newer versions of the installed extensions are out (:mod:`boorulab.extension_updates`)."""

from __future__ import annotations

import argparse
import sys

from .cli_logs import report_error


def add_update_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab update`` to the command line."""
    parser = subparsers.add_parser(
        "update",
        help="see whether a newer BooruLab is out, and update the portable zip",
        description="Asks GitHub for the latest release and says how this BooruLab "
        "updates. In the portable zip, double-click update.bat instead: it runs this "
        "with --stage, then puts the new version in place once BooruLab is closed.",
    )
    parser.add_argument(
        "--stage",
        action="store_true",
        help="portable zip: download the latest release, check it against its SHA256SUMS "
        "and unpack it beside this one, for update.bat to put in place",
    )
    parser.add_argument(
        "--extensions",
        action="store_true",
        help="instead: see whether newer versions of the installed extensions are out, "
        "each asked of the GitHub repository it says it is published in; nothing is "
        "downloaded or installed",
    )
    parser.set_defaults(func=_update)


#: What ``--extensions`` says of an extension with no newer version, by its status
#: (:data:`boorulab.extension_updates.STATUSES`).
_SAYS = {
    "current": "the latest",
    "unreleased": "no release of it where it is published",
    "unreadable": "{latest} is the latest, but the version here can't be compared with it",
    "no_repository": "doesn't say where it is published",
    "unsupported": "published somewhere other than GitHub",
    "off": "switched off, so not checked",
    "not_loaded": "didn't load, so not checked",
    "error": "{error}",
}


def _extensions(args: argparse.Namespace) -> int:
    """``--extensions``: a line for each installed extension. 0 even when some are newer:
    the answer is what is printed."""
    from .cli_app import configured_extensions
    from .extension_updates import check

    if getattr(args, "no_extensions", False):
        print("Run without --no-extensions: an extension is checked by what it says of itself.")
        return 0
    rows = check(configured_extensions())
    if not rows:
        print("No extensions are installed.")
        return 0
    for row in rows:
        name = f"{row['id']} {row['version']}".strip()
        if row["status"] == "newer":
            print(f"{name}: {row['latest']} is out -- {row['page'] or row['repository']}")
        else:
            print(f"{name}: {_SAYS[row['status']].format(**row)}")
    newer = sum(1 for row in rows if row["newer"])
    if newer:
        print(f"{newer} can be updated: install the newer one as you installed this one.")
    return 0


def _update(args: argparse.Namespace) -> int:
    from . import updates

    try:
        if args.extensions:
            return _extensions(args)
        found = updates.check()
        print(f"This BooruLab: {found['current']}. The latest: {found['latest']}.")
        if not found["newer"]:
            print("You have the latest.")
            return 0
        if not found["portable"]:
            get, pipx, uv = found["commands"]
            print(f"Update it as you installed it: in the boorulab folder, {get}, then")
            print(f"  {pipx}\nor\n  {uv}")
            print(f"What's new: {found['page']}")
            return 0
        if not args.stage:
            print("Double-click update.bat in the BooruLab folder to update.")
            return 0

        def progress(done: int, total: int | None) -> None:
            of = f" of {total / 1e6:.0f}" if total else ""
            print(f"\r  {done / 1e6:.0f}{of} MB", end="", file=sys.stderr, flush=True)

        staged = updates.stage(progress=progress)
        print(file=sys.stderr)
        print(f"BooruLab {staged['version']} is checked and ready to put in place.")
        return 0
    except Exception as exc:
        report_error(exc)
        return 1
