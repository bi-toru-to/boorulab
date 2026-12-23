"""Operations for programs that use the app's server rather than its page -- ComfyUI's
nodes, and later an MCP server: a search's posts in one call from its text, their
files in a variant (a thumbnail, a sample, the original), their tags as text, and one
job's state. Each works on a database and on a live source alike.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

import polars as pl
from pydantic import BaseModel, Field

from ..errors import ConfigError
from .ops import _ARGS, DbArgs, NoArgs, jsonable, operation
from .rows import post_rows
from ..i18n import msg

if TYPE_CHECKING:
    from . import Service
    from ..events import Cancellation
    from ..events import Reporter
    from ..options.query import QueryBase
    from ..sites.base import Site

#: The most posts one call selects, fetches or renders.
MOST = 1000


class SelectArgs(DbArgs):
    """A search's posts in one call, read from its text."""

    text: str = Field(
        default="",
        description="Booru search text, as typed in the app: "
        "forest -night rating:safe order:score.",
    )
    offset: int = Field(default=0, ge=0, description="Posts to skip.")
    limit: int = Field(default=20, ge=1, le=MOST, description="Posts to return.")
    order: Literal["newest", "oldest"] | None = Field(
        default=None,
        description="A live source's direction; by default from the "
        "search's order (oldest for order:id_asc and order:date_asc). For a "
        "database, the order by upload date when the search names none; "
        "without it, the order the database keeps its posts in.",
    )


class PostsArgs(DbArgs):
    """Posts of a database, by id."""

    ids: list[int] = Field(
        min_length=1, max_length=MOST, description="Post ids, as select or page gave them."
    )


class FilesArgs(PostsArgs):
    """Posts' files to fetch into the cache."""

    variant: str = Field(
        default="sample",
        description="Which file: thumbnail, sample "
        "(the site's resized copy), original, or another of the site's "
        "CDN variants.",
    )
    fallback: str | None = Field(
        default=None,
        description="The variant to fetch for a "
        "post the site has no such file for: sites make samples "
        "only of large pictures, so 'original' for a sample.",
    )


class TextsArgs(PostsArgs):
    """Posts' tags as the lines a tag file would hold."""

    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Tag file options "
        "(TagFileOptions): categories and their order, "
        "escaping, tags left out, text before a category.",
    )


class ShareArgs(DbArgs):
    """A search to share with other clients, such as ComfyUI's nodes."""

    text: str = Field(default="", max_length=20_000, description="The search text.")


class JobArgs(BaseModel):
    """A job a client started, by its id."""

    model_config = _ARGS
    id: int = Field(ge=1, description="The job's id, as starting it gave it.")


def _live(db: str | None) -> bool:
    return (db or "").startswith("live:")


@operation("select", SelectArgs, group="query")
def _select(svc: Service, args: SelectArgs) -> dict[str, Any]:
    """A search's posts in one call, from its text: read (a term that cannot be read
    is refused, not left out, which would widen the search), counted and paged. A live
    source is read page by page from the site until there are enough."""
    from .. import syntax

    site = svc.site(args.db)
    parsed = syntax.parse(args.text, site, svc.aliases(args.db))
    unread = [p for p in parsed.problems if p.severity == "error"]
    if unread:
        raise ConfigError(
            msg("{message}; correct or remove that term", message=unread[0].message),
            field_path=("text",),
            input_value=unread[0].term,
        )
    query = svc.query(parsed, db=args.db)
    notes = [p.message for p in parsed.problems]
    if _live(args.db):
        return _select_live(svc, args, site, query, notes)
    if args.order and not query.sort_by:
        query = query.model_copy(
            update={"sort_by": "date_desc" if args.order == "newest" else "date_asc"}
        )
    ws = svc.workspace(args.db)
    posts = ws.page(query, args.offset, args.limit).posts
    # What count says of a search (an old name followed, a rare tag's slip), said here too.
    said = [d.message for d in ws.diagnose(query)]
    return jsonable(
        {
            "posts": post_rows(site, posts, svc.db_name(args.db)),
            "count": ws.count(query),
            "total": ws.total_posts(),
            "text": args.text,
            "notes": list(dict.fromkeys([*notes, *said])),
        }
    )


def _select_live(
    svc: Service, args: SelectArgs, site: Site, query: QueryBase, notes: list
) -> dict[str, Any]:
    from ..api.live import live_page
    from .live import live_order

    order, said = live_order(query, site)
    order = args.order or order
    want, frames, cursor = args.offset + args.limit, [], None
    # limit:N is the first N here too: left to "later", as a fetch leaves it, the page
    # asked for came back whole, the search wider than its words.
    first = getattr(query, "top_n", None)
    if first:
        want = min(want, first)
    held = 0
    # Each page asks the site at most a few times; a search that filters out most of
    # what the site returns stops after a bounded number of pages.
    for _ in range(max(4, want // 100 + 4)):
        page = live_page(site, query, order=order, cursor=cursor, size=min(320, want - held))
        if page.posts.height:
            svc.remember_live(site.name, page.posts, page.categories)
            frames.append(page.posts)
            held += page.posts.height
        cursor = page.cursor
        if held >= want or cursor is None:
            break
    frame = pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()
    if frame.height:
        frame = (frame.head(first) if first else frame).slice(args.offset, args.limit)
    return jsonable(
        {
            "posts": post_rows(site, frame, args.db or "") if frame.height else [],
            "count": None,
            "total": None,
            "text": args.text,
            "notes": notes + said,
            "order": order,
        }
    )


def _frame(svc: Service, db: str | None, ids: list[int]) -> tuple[pl.DataFrame, Any, Site]:
    """These posts as a frame, in the order asked, with what renders them: (frame,
    vocabulary or None, the site)."""
    from ..options.query import query_model
    from ..registry import POST

    if _live(db):
        site = svc.site(db)
        rows, categories = [], {}
        for post_id in ids:
            found = svc.live_post(site.name, post_id)
            if found is None:
                raise ConfigError(
                    msg("post {post_id} is no longer at hand: search again", post_id=post_id),
                    field_path=("ids",),
                    input_value=post_id,
                )
            rows.append(found[0])
            categories.update(found[1])
        return pl.concat(rows, how="diagonal_relaxed"), categories, site
    ws = svc.workspace(db)
    frame = ws.collect(query_model(POST)(only_ids=tuple(str(i) for i in ids))).df
    order = pl.DataFrame({"id": pl.Series(ids, dtype=frame["id"].dtype)}).with_row_index("at")
    frame = order.join(frame, on="id", how="inner").sort("at").drop("at")
    return frame, None, ws.site


@operation(
    "post_files",
    FilesArgs,
    job=True,
    group="query",
    check=lambda svc, args: (
        [svc.file_folder(args.db, v) for v in (args.variant, args.fallback) if v] and None
    ),
    title=lambda a: msg("Fetch {n} {variant} files", n=len(a.ids), variant=a.variant),
)
def _post_files(
    svc: Service, args: FilesArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """These posts' files in a variant, fetched into a cache on first use (named by
    md5, so every search shares one copy): where each is, or why it is not."""
    from ..download import download
    from .site_only import SiteOnly

    frame, _, site = _frame(svc, args.db, args.ids)
    folder, options = svc.file_folder(args.db, args.variant)
    # The cache is BooruLab's own folder: a damaged file there is fetched again.
    report = download(
        frame,
        folder,
        options=options,
        reporter=reporter,
        cancel=cancel,
        vocab=SiteOnly(site),
        replaceable=True,
    )
    landed = {
        int(i): (status, path, reason)
        for i, status, path, reason in report.df.select(
            "id", "status", "path", "reason"
        ).iter_rows()
    }
    missing = [i for i, (status, _, _) in landed.items() if status == "missing"]
    if args.fallback and missing and not cancel.is_cancelled:
        other, options = svc.file_folder(args.db, args.fallback)
        again = download(
            frame.filter(pl.col("id").is_in(missing)),
            other,
            options=options,
            reporter=reporter,
            cancel=cancel,
            vocab=SiteOnly(site),
            replaceable=True,
        )
        landed.update(
            {
                int(i): (status, path, reason)
                for i, status, path, reason in again.df.select(
                    "id", "status", "path", "reason"
                ).iter_rows()
            }
        )
    files = []
    for row in frame.select("id", "md5", "file_ext").iter_rows(named=True):
        status, path, reason = landed.get(int(row["id"]), ("cancelled", "", ""))
        ok = status in ("ok", "skipped") and bool(path)
        files.append(
            {
                "id": row["id"],
                "md5": row["md5"],
                "path": path if ok else None,
                "ext": (path.rpartition(".")[2] if ok else row["file_ext"]),
                "reason": None if ok else (reason or status),
            }
        )
    return jsonable({"files": files, "folder": str(folder), "variant": args.variant})


@operation("post_texts", TextsArgs, group="query")
def _post_texts(svc: Service, args: TextsArgs) -> dict[str, Any]:
    """Each post's tags as one line of text, as a tag file beside it would hold them:
    the categories in order, escaped for a prompt syntax, tags left out."""
    from pydantic import ValidationError

    from ..db.tags import TagVocab
    from ..options import TagFileOptions

    try:
        options = TagFileOptions.model_validate(args.options)
    except ValidationError as exc:
        from .ops import _first_error

        raise ConfigError(
            msg("options: {first_error}", first_error=_first_error(exc)), field_path=("options",)
        ) from None
    frame, categories, site = _frame(svc, args.db, args.ids)
    options.check(site, field_path=("options",))
    if categories is None:
        vocab = svc.workspace(args.db).vocab
    else:  # a live search's posts carry their tags as names
        names = []
        if "tags" in frame.columns:
            names = frame["tags"].explode(empty_as_null=False).drop_nulls().unique().to_list()
        categories = svc.live_categories(site, names, categories)
        vocab = TagVocab.from_names(names, categories, site)
        mapping = {name: i for i, name in enumerate(dict.fromkeys(names))}
        frame = frame.with_columns(
            pl.col("tags").list.eval(pl.element().replace_strict(mapping, return_dtype=pl.UInt32))
        )
    lines = options.to_pipeline().lines(frame, vocab)
    text = dict(zip(lines["id"].to_list(), lines["line"].to_list(), strict=True))
    return jsonable({"texts": [{"id": i, "text": text.get(i, "")} for i in args.ids]})


@operation("share_search", ShareArgs, group="query", light=True)
def _share_search(svc: Service, args: ShareArgs) -> dict[str, Any]:
    """Say what the app searches now, for programs following it: a ComfyUI Posts node
    set to follow the app runs again when this changes."""
    return svc.share_search(svc.db_name(args.db), args.text)


@operation("shared_search", NoArgs, group="query", light=True)
def _shared_search(svc: Service, args: NoArgs) -> dict[str, Any]:
    """What the app searches now: its database, its text, and a revision that moves
    each time either changes."""
    return svc.shared_search()


@operation("job", JobArgs, group="app", light=True)
def _job(svc: Service, args: JobArgs) -> dict[str, Any]:
    """One job: its state, its result or error, and its latest progress."""
    try:
        job = svc.jobs.get(args.id)
    except KeyError:
        raise ConfigError(
            msg("no job {id}: it finished long ago or never ran", id=args.id),
            field_path=("id",),
            input_value=args.id,
        ) from None
    return jsonable(job.as_dict())
