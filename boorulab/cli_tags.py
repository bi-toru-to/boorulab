"""The ``tags`` and ``prompt`` subcommands: the vocabulary, as a prompt writer uses it.

``tags search`` finds tags, ``tags related`` lists what goes with a selection, and
``tags export`` writes autocomplete and wildcard files. ``prompt check`` reads a prompt
against the site's tags, ``prompt post`` writes a post's tags as a prompt.
"""

from __future__ import annotations

import argparse
import json
import sys
from .cli_logs import report_error
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import Workspace


def _workspace(args: argparse.Namespace) -> Workspace:
    from .workspace import Workspace

    return Workspace(args.root).load_db()


def _has_criteria(args: argparse.Namespace) -> bool:
    """Whether any filter flag was given on the command line."""
    from .registry import POST, REGISTRY

    return any(
        getattr(args, f"f_{spec.name}", None) is not None for spec in REGISTRY.for_entity(POST)
    )


def _fail(exc: BaseException | str) -> int:
    if isinstance(exc, str):  # a refusal of the command's own, with no exception
        print(f"error: {exc}", file=sys.stderr)
    else:
        report_error(exc)
    return 2


# --------------------------------------------------------------------------- tags


def _cmd_tags_search(args: argparse.Namespace) -> int:
    from .errors import BooruLabError

    try:
        rows = _workspace(args).search_tags(args.needle, limit=args.limit)
    except BooruLabError as exc:
        return _fail(exc)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print(f"no tag contains {args.needle!r}")
        return 1
    width = max(len(str(r["name"])) for r in rows)
    for row in rows:
        print(f"  {row['name']:<{width}}  {row['post_count']:>10,}  {row['category']}")
    return 0


def _cmd_tags_related(args: argparse.Namespace) -> int:
    from .cli_query import build_query
    from .errors import BooruLabError

    try:
        workspace = _workspace(args)
        query = build_query(args)
        if args.tags:
            joined = ", ".join(args.tags)
            current = query.filter_values().get("require")
            query = query.where(require=f"{current}, {joined}" if current else joined)
        frame = workspace.associated_tags(
            query,
            n=args.n,
            category=args.category or None,
            min_posts=args.min_posts,
            min_share=args.min_share,
            sample=args.sample,
        )
    except (BooruLabError, ValueError) as exc:
        return _fail(exc)
    if args.json:
        print(frame.write_json())
        return 0
    if frame.is_empty():
        print("nothing stands out: no tag is both common here and rarer elsewhere")
        return 1
    width = max(len(name) for name in frame["name"])
    print(f"{'tag':<{width}}  {'category':<11} {'here':>6}  {'site':>7}  {'lift':>7}")
    for row in frame.iter_rows(named=True):
        print(
            f"{row['name']:<{width}}  {row['category']:<11} {row['share']:>6.1%}  "
            f"{row['site_share']:>7.2%}  {row['lift']:>6.1f}x"
        )
    return 0


def _cmd_tags_export(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .exports import write_autocomplete, write_wildcards

    try:
        workspace = _workspace(args)
        if args.kind == "autocomplete":
            report = write_autocomplete(
                workspace.vocab,
                args.target,
                min_count=args.min_count,
                categories=args.category or None,
                spaces=args.spaces,
            )
        else:
            if not args.category:
                return _fail("wildcards needs --category: one file is written per category")
            from .cli_query import build_query

            query = build_query(args)
            source = (
                workspace.tag_counts(query, sample=args.sample)
                if _has_criteria(args)
                else workspace.vocab
            )
            report = write_wildcards(
                source,
                args.target,
                categories=args.category,
                vocab=workspace.vocab,
                min_count=args.min_count,
                limit=args.limit,
                syntax=None if args.syntax == "none" else args.syntax,
            )
    except (BooruLabError, ValueError) as exc:
        return _fail(exc)
    print(json.dumps(report.as_dict()) if args.json else report.describe())
    return 0


# ------------------------------------------------------------------------- prompt


def _cmd_prompt_check(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .prompts import check_prompt, format_prompt
    from .text_input import read_stdin

    text = read_stdin() if args.text == "-" else args.text
    try:
        result = check_prompt(
            text, _workspace(args).vocab, syntax=args.syntax, rare_below=args.rare_below
        )
    except BooruLabError as exc:
        return _fail(exc)
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False))
        return 0 if result.ok else 1
    print(result.summary())
    for term in result.terms:
        if term.kind != "tag":
            print(f"  {term.text}  ({term.kind}, not checked)")
            continue
        weight = f" x{term.weight:g}" if term.weight != 1 else ""
        close = ", ".join(s["name"] for s in term.suggestions) or "nothing close"
        if term.problem == "unescaped":
            print(
                f"  ( {term.text}{weight}: its brackets are read as a weight; the tag "
                f"is {term.meant}, written {format_prompt([term.meant or ''], args.syntax)}"
            )
        elif term.problem == "unknown":
            print(f"  ? {term.text}{weight}: unknown; closest: {close}")
        elif term.problem == "unused":
            print(
                f"  ? {term.text}{weight}: on no post (a typo or a retired name); closest: {close}"
            )
        elif term.problem == "duplicate":
            print(f"  = {term.text}{weight}: repeated")
        else:
            flag = "!" if term.problem == "rare" else " "
            note = f"; rare (under {args.rare_below:,} posts)" if term.problem else ""
            print(f"  {flag} {term.text}{weight}: {term.category}, {term.post_count:,} posts{note}")
    cleaned = result.cleaned(fix=args.fix)
    if cleaned != text.strip():
        print("\ncleaned:\n" + cleaned)
    return 0 if result.ok else 1


def _cmd_prompt_post(args: argparse.Namespace) -> int:
    from . import Query
    from .errors import BooruLabError
    from .tagfiles import TagPipeline

    try:
        workspace = _workspace(args)
        posts = workspace.collect(Query(only_ids=tuple(args.ids)))
        lines = TagPipeline.prompt(args.syntax).lines(posts)
    except BooruLabError as exc:
        return _fail(exc)
    found = dict(lines.iter_rows())
    missing = [i for i in args.ids if i not in found]
    for post_id in args.ids:
        if post_id in found:
            print(found[post_id] if len(args.ids) == 1 else f"{post_id}: {found[post_id]}")
    if missing:
        print(f"error: no post {', '.join(map(str, missing))} in this database", file=sys.stderr)
        return 1
    return 0


def _cmd_prompt_syntaxes(args: argparse.Namespace) -> int:
    from .prompts import syntax_rows

    rows = syntax_rows()
    if args.json:
        print(json.dumps(rows))
        return 0
    for row in rows:
        print(f"  {row['name']:<15} escapes {row['escape']}\n  {'':<15} {row['help']}")
    return 0


# ------------------------------------------------------------------------ parsers


def _syntax_flag(parser: argparse.ArgumentParser, *, none: bool = False) -> None:
    from .prompts import SYNTAXES

    choices = SYNTAXES.names() + (["none"] if none else [])
    parser.add_argument(
        "--syntax",
        default="comfyui",
        choices=choices,
        help="the prompt syntax to escape for (default comfyui)",
    )


def add_tags_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab tags`` -- search, related and export -- to the command line."""
    from .cli_query import add_filter_flags
    from .related import DEFAULT_SAMPLE

    tags = subparsers.add_parser(
        "tags", help="search the tags, find related ones, export autocomplete and wildcard files"
    )
    subs = tags.add_subparsers(dest="tags_command", required=True)

    search = subs.add_parser("search", help="tags containing some text, most used first")
    search.add_argument("needle", metavar="TEXT", help="part of a tag's name")
    search.add_argument("--root", default=".", help="workspace directory")
    search.add_argument("--limit", type=int, default=25, help="how many tags to list")
    search.add_argument("--json", action="store_true", help="machine-readable output")
    search.set_defaults(func=_cmd_tags_search)

    related = subs.add_parser(
        "related",
        help="tags that typically go with a selection",
        description="The tags most characteristic of what the criteria select: common "
        "there, and much more common than across the site. 'boorulab tags "
        "related some_character' answers 'what goes with this character?'.",
    )
    related.add_argument(
        "tags", nargs="*", metavar="TAG", help="required tags, added to any --require"
    )
    related.add_argument("--root", default=".", help="workspace directory")
    related.add_argument("-n", type=int, default=30, help="how many to list (default 30)")
    related.add_argument(
        "--category",
        nargs="+",
        metavar="NAME",
        help="only these tag categories, by the site's names",
    )
    related.add_argument(
        "--min-posts",
        dest="min_posts",
        type=int,
        default=3,
        help="leave out tags on fewer of the posts",
    )
    related.add_argument(
        "--min-share",
        dest="min_share",
        type=float,
        default=0.02,
        help="leave out tags on fewer than this share of the selection",
    )
    related.add_argument(
        "--sample",
        type=int,
        default=DEFAULT_SAMPLE,
        help=f"posts counted at most (default {DEFAULT_SAMPLE:,})",
    )
    related.add_argument("--json", action="store_true", help="machine-readable output")
    add_filter_flags(related)
    related.set_defaults(
        func=_cmd_tags_related, sort_by=None, top_n=None, seed=None, on_missing=None
    )

    export = subs.add_parser("export", help="files other tools read")
    kinds = export.add_subparsers(dest="kind", required=True)
    auto = kinds.add_parser(
        "autocomplete",
        help="the tags as a name,category,count,aliases CSV",
        description="For the ComfyUI custom-scripts autocompleter (save as "
        "custom_nodes/comfyui-custom-scripts/user/autocomplete.txt) and the "
        "A1111/Forge tag-autocomplete extension.",
    )
    auto.add_argument("target", metavar="FILE", help="the file to write")
    auto.add_argument(
        "--min-count",
        dest="min_count",
        type=int,
        default=20,
        help="leave out tags on fewer posts (default 20)",
    )
    auto.add_argument("--category", nargs="+", metavar="NAME", help="only tags of these categories")
    auto.add_argument(
        "--spaces", action="store_true", help="write 'blue sky' rather than 'blue_sky'"
    )
    wild = kinds.add_parser(
        "wildcards",
        help="one <category>.txt per category, one tag per line",
        description="From the whole vocabulary or, given any filter flags, from the "
        "posts those select (counted on a sample).",
    )
    wild.add_argument("target", metavar="DIR", help="the folder to write a file per category into")
    wild.add_argument(
        "--category",
        nargs="+",
        metavar="NAME",
        required=True,
        help="the categories to write a file for",
    )
    wild.add_argument(
        "--min-count", dest="min_count", type=int, default=1, help="leave out tags on fewer posts"
    )
    wild.add_argument("--limit", type=int, default=None, help="tags per file at most")
    wild.add_argument(
        "--sample", type=int, default=DEFAULT_SAMPLE, help="posts read to rank the tags"
    )
    _syntax_flag(wild, none=True)
    add_filter_flags(wild)
    wild.set_defaults(sort_by=None, top_n=None, seed=None, on_missing=None)
    for kind in (auto, wild):
        kind.add_argument("--root", default=".", help="workspace directory")
        kind.add_argument("--json", action="store_true", help="machine-readable output")
        kind.set_defaults(func=_cmd_tags_export)
    auto.set_defaults(sample=None, limit=None, syntax=None)


def add_prompt_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab prompt`` -- check, post and syntaxes -- to the command line."""
    prompt = subparsers.add_parser(
        "prompt", help="check a prompt against the site's tags; a post as a prompt"
    )
    subs = prompt.add_subparsers(dest="prompt_command", required=True)

    check = subs.add_parser(
        "check",
        help="each term: known or not, how common, the closest real tags",
        description="Reads the prompt as its tool does, with its (tag:1.2) weights and \\( escapes, "
        "and checks every term against the site's tags. Exits 1 when a "
        "tag is unknown, rare or repeated. TEXT '-' reads standard input.",
    )
    check.add_argument("text", metavar="TEXT", help="the prompt, as written")
    check.add_argument(
        "--rare-below",
        dest="rare_below",
        type=int,
        default=100,
        help="flag tags on fewer posts than this (default 100)",
    )
    check.add_argument(
        "--fix",
        action="store_true",
        help="in the cleaned prompt, replace unknown tags with the closest",
    )
    _syntax_flag(check)
    check.set_defaults(func=_cmd_prompt_check)

    post = subs.add_parser("post", help="posts' tags as prompts, by id")
    post.add_argument("ids", nargs="+", type=int, metavar="ID", help="post ids")
    _syntax_flag(post)
    post.set_defaults(func=_cmd_prompt_post)

    syntaxes = subs.add_parser("syntaxes", help="the prompt syntaxes known")
    syntaxes.add_argument("--json", action="store_true", help="machine-readable output")
    syntaxes.set_defaults(func=_cmd_prompt_syntaxes)

    for command in (check, post):
        command.add_argument("--root", default=".", help="workspace directory")
    check.add_argument("--json", action="store_true", help="machine-readable output")
