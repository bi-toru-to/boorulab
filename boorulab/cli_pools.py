"""The ``pools`` subcommand: find pools, by what they are called or what is in them.

Its filter flags are generated from the ``pool`` entity in the registry, exactly as
``query``'s come from ``post`` -- a pool filter added later becomes a flag here with no
edit. To download a pool, name it on ``get``: ``boorulab get --pools NAME
--sort-by pool_order``.
"""

from __future__ import annotations

import argparse
import json

from .cli_query import add_filter_flags, build_query
from .registry import POOL
from .cli_logs import report_error
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    import polars as pl


def _render(frame: pl.DataFrame, vocab: TagVocab, top_tags: int = 5) -> str:
    lines = ["", f"{'id':>7}  {'posts':>5}  {'median':>6}  {'kind':<10}  {'':1}  name"]
    for row in frame.iter_rows(named=True):
        active = "+" if row.get("is_active") else " "
        median = row.get("median_score")
        median = f"{median:>6.0f}" if median is not None else f"{'-':>6}"
        lines.append(
            f"{row['id']:>7}  {row.get('present_count') or 0:>5}  {median}  "
            f"{str(row.get('category') or ''):<10}  {active}  {row['name']}"
        )
        tags = row.get("top_tags") or []
        if tags and vocab is not None:
            names = [vocab.name_of(t) for t in tags[:top_tags]]
            lines.append(f"{'':>36}about: {', '.join(names)}")
    lines.append("\n  + still being added to")
    return "\n".join(lines)


def _cmd_pools(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .workspace import Workspace

    try:
        workspace = Workspace(args.root).load_db()
        if args.for_post is not None:
            found = workspace.pools_for(args.for_post)
            if args.json:
                print(found.write_json())
            elif found.is_empty():
                print(f"post {args.for_post} is in no pool")
            else:
                for row in found.iter_rows(named=True):
                    print(
                        f"  page {row['position']:>4} of {row['post_count']:>4} in "
                        f"{row['name']}  (pool {row['id']}, {row['category']})"
                    )
            return 0
        query = build_query(args, POOL)
        if args.explain:
            rows = workspace.explain_pools(query)
            if args.json:
                print(json.dumps(rows, indent=2, default=str))
            else:
                from .cli_query import _render_explain

                print(_render_explain(rows))
        if args.count or not (args.explain or args.preview):
            total = workspace.count_pools(query)
            print(json.dumps({"count": total}) if args.json else f"\n{total:,} pools match")
        if args.preview:
            frame = workspace.preview_pools(query, args.preview)
            if args.json:
                print(frame.drop("description", "name_words", strict=False).write_json())
            elif frame.is_empty():
                print("\nno pools match")
            else:
                print(_render(frame, workspace.vocab))
    except (BooruLabError, ValueError) as exc:  # ValueError: flags that make no valid query
        report_error(exc)
        return 2
    return 0


def add_pools_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab pools`` to the command line."""
    parser = subparsers.add_parser(
        "pools",
        help="find pools by name, by what they are about, or by a post they contain",
        description=(
            "Read-only. --name matches words in any order ('fun circle' finds "
            "My_Pool_by_Tom/Fun_Circle); --any-top-tag finds pools *about* a tag; "
            "--for-post lists the pools a post is in. Download one with "
            "'boorulab get --pools NAME --sort-by pool_order'."
        ),
    )
    parser.add_argument("--root", default=".", help="workspace directory")
    parser.add_argument("--count", action="store_true", help="only count the pools")
    parser.add_argument(
        "--preview", type=int, metavar="N", default=0, help="show the first N matches"
    )
    parser.add_argument("--explain", action="store_true", help="show what each filter step removes")
    parser.add_argument(
        "--for-post",
        type=int,
        metavar="ID",
        default=None,
        help="list the pools this post belongs to, and its page in each",
    )
    parser.add_argument(
        "--sort-by",
        dest="sort_by",
        default=None,
        choices=[
            "post_count_desc",
            "post_count_asc",
            "median_score_desc",
            "median_score_asc",
            "date_desc",
            "date_asc",
            "id_desc",
            "id_asc",
            "name_asc",
            "random",
        ],
        help="the order pools are listed in",
    )
    parser.add_argument(
        "--top-n", dest="top_n", type=int, default=None, help="keep the first N after sorting"
    )
    parser.add_argument("--seed", type=int, default=None, help="makes --sort-by random repeatable")
    parser.add_argument(
        "--on-missing",
        dest="on_missing",
        default=None,
        choices=["keep", "drop"],
        help="what to do with pools whose value is unknown (default keep)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--threads", type=int, metavar="N", help="cap the polars thread pool, as on query and get"
    )
    add_filter_flags(parser, POOL)
    parser.set_defaults(func=_cmd_pools)
