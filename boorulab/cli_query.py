"""The ``query`` subcommand.

Its flags are generated from the filter registry rather than listed here, so a new
filter becomes a new command-line option with no edit in this file -- the same
single-source-of-truth rule that gives it a ``Query`` keyword and a JSON Schema entry.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import TYPE_CHECKING, Any

from ._registry import plain_annotation
from .registry import POST, REGISTRY, cli_flag
from .cli_logs import report_error
from .units import megabytes

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    from .options.query import QueryBase
    from .sites.base import Site
    from .workspace import Workspace
    from .gallery import GalleryReport
    from .registry import FilterSpec
    import polars as pl


def _coerce(spec: FilterSpec, raw: str) -> Any:
    """Turn a command-line string into the value the filter expects."""
    from .options import coerce_text

    return coerce_text(spec, raw)


def add_filter_flags(parser: argparse.ArgumentParser, entity: str = POST) -> None:
    """Add a flag for each of ``entity``'s registered filters to ``parser``."""
    group = parser.add_argument_group(
        f"{entity} filters",
        "Generated from the filter registry; see 'boorulab filters' for details.",
    )
    for spec in REGISTRY.for_entity(entity):
        unit = f" ({spec.field.unit})" if spec.field.unit else ""
        scope = f" [applies to {', '.join(sorted(spec.media))} only]" if spec.media else ""
        annotation = plain_annotation(spec.field.annotation)
        metavar = {
            frozenset: "A,B,C",
            tuple: "A,B,C",
            int: "N",
            float: "X",
            bool: "yes|no",
        }.get(annotation, "TEXT")
        text = (spec.field.help or spec.field.label or spec.name) + unit + scope
        group.add_argument(
            cli_flag(spec.name),
            dest=f"f_{spec.name}",
            metavar=metavar,
            default=None,
            # argparse renders help through %-formatting, so a literal percent in a
            # filter's help text is a format specifier to it. min_up_ratio's "90% of
            # votes" reads as "%o" and made --help raise for every command that shows
            # registry flags. Help text is authored for humans; doubling it here keeps
            # the escaping out of the filter definitions.
            help=text.replace("%", "%%"),
        )


def build_query(args: argparse.Namespace, entity: str = POST) -> QueryBase:
    """The query the filter flags given on the command line describe."""
    from .options import query_model

    model = query_model(entity)
    values: dict[str, Any] = {}
    for spec in REGISTRY.for_entity(entity):
        raw = getattr(args, f"f_{spec.name}", None)
        if raw is not None:
            values[spec.name] = _coerce(spec, raw)
    for name in ("sort_by", "top_n", "seed", "on_missing"):
        value = getattr(args, name, None)
        if value is not None:
            values[name] = value
    return model(**values)


def _render_explain(rows: list[dict[str, Any]]) -> str:
    # The step column is as wide as its widest entry, so the header has to be built to
    # match rather than written as a fixed string.
    width = max(len(r["description"]) for r in rows)
    lines = ["", f"  {'':>2}  {'step':<{width}}  {'remaining':>12}  {'removed':>9}"]
    for row in rows:
        scope = f"  [{', '.join(row['media'])}]" if row.get("media") else ""
        lines.append(
            f"  {row['order']:>2}. {row['description']:<{width}}  "
            f"{row['rows']:>12,}  {row['removed']:>9,}{scope}"
        )
    return "\n".join(lines)


def _render_preview(frame: pl.DataFrame, vocab: TagVocab, limit_tags: int = 6) -> str:
    lines = [
        "",
        f"{'id':>9}  {'score':>6}  {'rating':<6}  {'media':<9}  {'size':>9}  tags",
    ]
    for row in frame.iter_rows(named=True):
        tags = [vocab.name_of(i) for i in row["tags"][:limit_tags]]
        more = "" if len(row["tags"]) <= limit_tags else f" (+{len(row['tags']) - limit_tags})"
        size = "?" if row["file_size"] is None else megabytes(row["file_size"])
        lines.append(
            f"{row['id']:>9}  {row['score']:>6}  {str(row['rating']):<6}  "
            f"{str(row['media_type']):<9}  {size:>9}  {' '.join(tags)}{more}"
        )
    return "\n".join(lines)


def report_diagnostics(workspace: Workspace, query: QueryBase, *, as_json: bool = False) -> list:
    """Print what the library found worth saying about a query, and return it.

    The command line renders diagnostics itself -- one ``warning:`` line each on
    stderr -- which is why ``main`` silences the equivalent Python warnings: otherwise
    a terminal user would read every message twice, once in each format.
    """

    found = workspace.diagnose(query)
    if not as_json:
        for item in found:
            print(f"warning: {item.message}", file=sys.stderr)
    return found


def _cmd_query(args: argparse.Namespace) -> int:
    import time

    from .errors import BooruLabError
    from .workspace import Workspace

    try:
        workspace = Workspace(args.root).load_db()
        query = _seeded(build_query(args))
    except BooruLabError as exc:
        report_error(exc)
        return 2
    except ValueError as exc:
        report_error(exc)
        return 2

    try:
        diagnostics = report_diagnostics(workspace, query, as_json=args.json)
        if args.explain:
            rows = workspace.explain(query)
            if args.json:
                print(json.dumps(rows, indent=2, default=str))
            else:
                print(_render_explain(rows))

        total = None
        if args.count or not (args.explain or args.preview or args.gallery or args.prompts):
            started = time.perf_counter()
            total = workspace.count(query)
            elapsed = time.perf_counter() - started
            if args.json:
                print(
                    json.dumps(
                        {
                            "count": total,
                            "seconds": round(elapsed, 3),
                            "diagnostics": [item.as_dict() for item in diagnostics],
                        }
                    )
                )
            else:
                print(f"\n{total:,} posts match  ({elapsed:.2f}s)")

        if args.preview:
            frame = workspace.preview(query, args.preview)
            if args.json:
                print(frame.write_json())
            else:
                print(_render_preview(frame, workspace.vocab))

        if args.gallery:
            report = _write_query_gallery(args, workspace, query, total)
            print(json.dumps(report.as_dict()) if args.json else report.describe())

        if args.prompts:
            from .collect import PostSet
            from .exports import write_prompts
            from .tagfiles import TagPipeline

            posts = PostSet(
                df=workspace.preview(query, args.prompts_limit),
                query=query,
                workspace=workspace,
                origin="query",
            )
            prompts = write_prompts(
                posts, args.prompts, pipeline=TagPipeline.prompt(args.prompt_syntax)
            )
            print(json.dumps(prompts.as_dict()) if args.json else prompts.describe())
    except BooruLabError as exc:
        report_error(exc)
        return 2
    return 0


def _write_query_gallery(
    args: argparse.Namespace, workspace: Workspace, query: QueryBase, total: int | None
) -> GalleryReport:
    """The first ``--gallery-limit`` matches, in the query's order, as a contact sheet."""
    from .collect import PostSet
    from .gallery import write_gallery
    from .reporters import RichReporter

    if total is None:
        total = workspace.count(query)
    posts = PostSet(
        df=workspace.preview(query, args.gallery_limit),
        query=query,
        workspace=workspace,
        origin="query",
    )
    criteria = [row["description"] for row in query.explain()]
    warn_remote_gallery(args, workspace.site)
    if args.thumbnails == "remote":
        return write_gallery(
            posts, args.gallery, total=total, criteria=criteria, thumbnails="remote"
        )
    with RichReporter() as reporter:  # progress on stderr, so --json stays clean
        return write_gallery(posts, args.gallery, total=total, criteria=criteria, reporter=reporter)


def add_gallery_flags(parser: argparse.ArgumentParser, *, what: str) -> None:
    """``--gallery``, ``--gallery-limit`` and ``--thumbnails``, shared by query and run."""
    from .gallery import DEFAULT_LIMIT

    parser.add_argument("--gallery", metavar="PATH", default=None, help=what)
    parser.add_argument(
        "--gallery-limit",
        dest="gallery_limit",
        type=int,
        metavar="N",
        default=DEFAULT_LIMIT,
        help=f"posts per gallery, the first in order (default {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--thumbnails",
        choices=["local", "remote"],
        default="local",
        help="'local' (the default) fetches the thumbnails and stores them beside the "
        "gallery, so it opens from disk with no network; 'remote' links them to the "
        "site's CDN, for a page served over the web",
    )


def warn_remote_gallery(args: argparse.Namespace, site: Site) -> None:
    """Say so when a remote gallery will show nothing opened from disk."""

    if args.thumbnails == "remote" and site.cdn.embedding == "referrer":
        print(
            f"warning: {site.name}'s CDN shows its files on another page only when the "
            "browser sends a referrer, so this gallery's thumbnails appear only when it "
            "is served over http(s), not opened from disk",
            file=sys.stderr,
        )


def add_query_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab query`` to the command line."""
    parser = subparsers.add_parser(
        "query",
        help="count, preview and explain a query without downloading anything",
        description=(
            "Read-only: no image or video is downloaded, and nothing is written but the page "
            "--gallery asks for. This exists to try a query out before committing it "
            "to a recipe."
        ),
    )
    parser.add_argument("--root", default=".", help="workspace directory")
    parser.add_argument(
        "--count",
        action="store_true",
        help="how many posts match (the default if nothing else is asked)",
    )
    parser.add_argument(
        "--preview", type=int, metavar="N", default=0, help="show the first N matches"
    )
    parser.add_argument(
        "--explain", action="store_true", help="show what each filter step actually removes"
    )
    parser.add_argument(
        "--sort-by", dest="sort_by", default=None, help="score_desc, date_asc, random, ..."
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
        help="what to do with posts whose value is unknown (default keep)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool; the first scan of a session holds about "
        "75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB, 60%% slower)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    add_gallery_flags(
        parser,
        what="write the first matches as an HTML page of thumbnails, each "
        "linked to its post's page",
    )
    parser.add_argument(
        "--prompts",
        metavar="FILE",
        default=None,
        help="write the first matches' tags as prompts, one per line: for batch "
        "generation from a file, or held-out test prompts",
    )
    parser.add_argument(
        "--prompts-limit",
        dest="prompts_limit",
        type=int,
        default=1000,
        metavar="N",
        help="prompts written at most (default 1000)",
    )
    from .prompts import SYNTAXES

    parser.add_argument(
        "--prompt-syntax",
        dest="prompt_syntax",
        default="comfyui",
        choices=SYNTAXES.names(),
        help="the prompt syntax to escape for (default comfyui)",
    )
    add_filter_flags(parser)
    parser.set_defaults(func=_cmd_query)


def _seeded(query: QueryBase) -> QueryBase:
    """``query`` with a seed if it orders at random without one, said on stderr so the
    same order can be had again."""
    from .engine import with_seed

    drawn = with_seed(query)
    if drawn is not query:
        print(
            f"random order with seed {drawn.seed}; --seed {drawn.seed} gives it again",
            file=sys.stderr,
        )
    return drawn
