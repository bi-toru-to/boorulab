"""Searching a site live: the Workbench's results, a page at a time, from the site's
API rather than a database (:mod:`boorulab.api.live`).

A live source is named ``live:<site>``. Its pages are cursor-paged -- each answer says
where the next one starts -- and its posts are kept for a while (:meth:`Service.
remember_live`), so their thumbnails and their full view work as a database's do.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import Field

from ..errors import ConfigError
from .ops import NoArgs, QueryArgs, RowArgs, jsonable, operation
from .rows import post_rows
from ..i18n import msg

if TYPE_CHECKING:
    from . import Service
    from ..options.query import QueryBase
    from ..sites.base import Site
    from ..workspace import Workspace

#: The orders a live search can keep, and the direction each lists in.
OLDEST_FIRST = frozenset({"id_asc", "date_asc"})
NEWEST_FIRST = frozenset({None, "id_desc", "date_desc"})


class LiveArgs(QueryArgs, RowArgs):
    """A page of a live search, from a cursor."""

    cursor: int | str | None = Field(
        default=None,
        description="Where this page starts: the previous page's cursor; none for the first.",
    )
    size: int = Field(default=60, ge=1, le=320, description="Posts wanted on the page.")
    order: Literal["newest", "oldest"] | None = Field(
        default=None,
        description="Newest or oldest first; by default from the query's "
        "order (oldest for order:id_asc and order:date_asc).",
    )


def live_order(query: QueryBase, site: Site) -> tuple[str, list[str]]:
    """The direction a live search of ``site`` lists in for ``query``, and what to say
    about an order it cannot keep. A site that lists in an order of its own keeps none:
    newest first, oldest first and every other order need a database. A site that can
    be listed newest first only (:attr:`~boorulab.sites.api.Paging.upward`) is shown so
    where oldest first was the order asked."""
    from ..api.live import own_order

    sort = getattr(query, "sort_by", None)
    if own_order(site):
        if sort is None:
            return "newest", []
        return "newest", [
            f"order:{sort} needs a database: {site.title or site.name} lists its posts in an "
            "order of its own. Keep them to sort them so."
        ]
    if sort in OLDEST_FIRST and not site.api_spec().posts.paging.upward:
        return "newest", [
            f"order:{sort} needs a database: {site.title or site.name} can't list its posts "
            "oldest first, so these come newest first. Keep them to sort them so."
        ]
    if sort in OLDEST_FIRST:
        return "oldest", []
    if sort in NEWEST_FIRST:
        return "newest", []
    return "newest", [
        f"order:{sort} needs a database: these come newest first. Keep them to sort them so."
    ]


@operation("live_page", LiveArgs, group="live", light=True)
def _live_page(svc: Service, args: LiveArgs) -> dict[str, Any]:
    """One page of a live search of a site: its posts, where the next page starts, and
    what was asked of the site and what was checked here."""
    from ..api.live import live_page

    if not (args.db or "").startswith("live:"):
        raise ConfigError(
            msg("a live search names a live source, such as live:e621"),
            field_path=("db",),
            input_value=args.db,
        )
    site = svc.site(args.db)
    query = svc.query(args)
    order, notes = live_order(query, site)
    page = live_page(site, query, order=args.order or order, cursor=args.cursor, size=args.size)
    if page.posts.height:
        svc.remember_live(site.name, page.posts, page.categories)
    out = page.as_dict()
    if not notes:  # the order is kept by listing newest or oldest first, or none was asked
        out["plan"]["later"] = [x for x in out["plan"]["later"] if not x.startswith("sort_by")]
    out["notes"] = notes + (
        [f"{page.filtered:,} on these pages were left out by what the site could not be asked"]
        if page.filtered
        else []
    )
    out["posts"] = post_rows(site, page.posts, args.db or "", args.attributes)
    out["referrer"] = {"open": "", "referrer": "origin", "never": ""}.get(site.cdn.embedding, "")
    return jsonable(out)


def _asked_of_the_site(svc: Service, site: Site, post_id: int) -> tuple:
    """A post no live search here showed: a page of one, the site's newest post below
    ``post_id + 1``, as its pages step down by id (after the account's term limit, the
    first time a key is used). Kept as a search's posts are; a site that answers with
    another post has none of that id it shows. A site that lists in an order of its own
    can't be stepped to a number: its cursor is its own, and a number sent as one asked
    for another post and answered "there is none"."""
    from ..api.live import live_page, own_order

    if own_order(site):
        raise ConfigError(
            msg(
                "{site} lists its posts in an order of its own, so post {post_id} can't be "
                "asked of it by its number: search for the post and open it from the results",
                site=site.title or site.name,
                post_id=post_id,
            ),
            field_path=("id",),
            input_value=post_id,
        )
    page = live_page(site, order="newest", cursor=post_id + 1, size=1)
    if page.posts.height:
        svc.remember_live(site.name, page.posts, page.categories)
    found = svc.live_post(site.name, post_id)
    if found is None:
        raise ConfigError(
            msg(
                "{site} shows no post {post_id}: there is none, or the site hides it",
                site=site.title or site.name,
                post_id=post_id,
            ),
            field_path=("id",),
            input_value=post_id,
        )
    return found


def live_post(svc: Service, db: str, post_id: int) -> dict[str, Any]:
    """A post of a live source, in the shape the ``post`` operation gives: one a live
    search showed, else asked of the site -- a post id the user pasted, or one shown
    long ago."""
    from ..collect import PostSet
    from .site_only import SiteOnly

    site = svc.site(db)
    found = svc.live_post(site.name, post_id) or _asked_of_the_site(svc, site, post_id)
    frame, categories = found
    if "tags" in frame.columns:
        categories = svc.live_categories(site, frame["tags"][0].to_list(), categories)
    posts = PostSet(
        df=frame, workspace=cast("Workspace", SiteOnly(site))
    )  # the site is all it needs
    row = post_rows(site, frame, db)[0]
    names = site.category_names()
    tags: dict[str, list[str]] = {}
    for name in frame["tags"][0].to_list() if "tags" in frame.columns else []:
        code = categories.get(name)
        tags.setdefault(names.get(code, "general") if code is not None else "general", []).append(
            name
        )
    order = [names[c] for c in sorted(names)] + ["other"]
    row["tags"] = [{"category": c, "tags": sorted(tags[c])} for c in order if c in tags]
    for column in ("source", "parent_id", "duration", "up_score", "down_score"):
        if column in frame.columns:
            row[column] = jsonable(frame[column].to_list()[0])
    row["file"] = jsonable(posts.urls("original")[0])
    row["embeddable"] = site.cdn.embedding != "never"
    row["sample"] = None
    if row["embeddable"]:
        try:
            row["sample"] = jsonable(posts.urls("sample")[0])
        except ConfigError:  # the site makes no sample: the post shows its original
            pass
    row["pools"] = []
    row["live"] = True
    return row


@operation("live_sources", NoArgs, group="live", light=True)
def _live_sources(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """The sites that can be searched live, and whether a key for each is stored."""
    return svc.live_sources()
