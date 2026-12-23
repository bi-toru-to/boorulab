"""``boorulab lists``: post lists from the command line -- for now, a list made from the
files already in a folder, so a search can find them or leave them out.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def _cmd_from_files(args: argparse.Namespace) -> int:
    from .filehash import files_in
    from .lists import PostLists
    from .options.query import query_model
    from .registry import POST
    from .workspace import Workspace

    folder = Path(args.folder).expanduser().resolve()
    if not folder.is_dir():
        print(f"no folder at {folder}")
        return 2
    paths = files_in(folder, recursive=not args.flat)
    made = PostLists().from_files(args.name, paths)
    print(
        f"{made['files']:,} files read ({made['unreadable']:,} could not be), "
        f"{made['count']:,} distinct md5s in the list {args.name!r}"
    )
    found = Workspace(args.root).load_db().count(query_model(POST)(in_lists=[args.name]))
    print(
        f"  the database has {found:,} of those posts: search list:{args.name} for "
        f"them, or -list:{args.name} to leave them out"
    )
    return 0


def add_lists_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab lists`` to the command line."""
    parser = subparsers.add_parser(
        "lists", help="post lists: named files of ids or md5s that a search can name"
    )
    subs = parser.add_subparsers(dest="lists_command", required=True)
    files = subs.add_parser(
        "from-files",
        help="make a list of the posts a folder's files are",
        description=(
            "Reads every file under FOLDER and keeps its md5, which is the same on every site, "
            "in the list NAME, replacing what it held. 'list:NAME' then searches those "
            "posts, and '-list:NAME' leaves out what is already on disk. Tag files, "
            "reports, unfinished transfers and hidden files are skipped."
        ),
    )
    files.add_argument("folder", help="the folder of files")
    files.add_argument("--name", required=True, help="the list's name")
    files.add_argument(
        "--flat", action="store_true", help="only the folder's own files, not its folders'"
    )
    files.add_argument("--root", default=".", help="workspace directory, to count the posts")
    files.set_defaults(func=_cmd_from_files)
