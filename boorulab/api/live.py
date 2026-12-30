"""Searching a site live through its API, a page at a time -- as on the site itself.

Nothing is written. Each call asks for one page (a few more when the query's other
filters leave most of a page out), newest first or oldest first, continuing from the
cursor the previous call returned -- the same id stepping a fetch uses, so there is no
depth limit and the site's oldest posts are one page away. The query is said in the
site's own syntax as far as the site takes it (:func:`~boorulab.api.search.translate`);
what it cannot say is checked on each page, so a page may hold fewer posts than were
asked for. Pools, shaping steps and other orders need a database: fetch the posts
(:func:`~boorulab.api.fetch`) to use them.

The posts come back in the canonical frame a fetch writes -- tags as names, the site's
category for each -- so a caller shows them as it shows a database's.
"""

from __future__ import annotations

import threading

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import polars as pl

from .. import site_waits
from ..credentials import Credentials
from ..errors import ConfigError
from .._aio import blocking
from .fetch import _resolve, check_oldest_first, page_params
from .mapping import posts_page
from .search import SearchPlan, page_filter, translate
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options.query import QueryBase
    from ..sites.base import Site
    from .mapping import PostsPage

__all__ = [
    "LivePage",
    "live_page",
    "live_page_async",
    "own_order",
    "tag_categories",
    "tag_categories_async",
]


def own_order(site: Site) -> bool:
    """Whether ``site`` lists its posts in an order of its own, paged by its own cursor
    (``Paging.kind == "cursor"``): it has no newest or oldest first to choose, and no
    post can be stepped to by its number."""
    return site.api_spec().posts.paging.kind == "cursor"


def _for_someone_waiting(client_options: dict[str, Any] | None) -> dict[str, Any]:
    """The client's options for a live search: ``client_options``, over a shorter wait."""
    return {"max_retry_after": site_waits.WHILE_WATCHED, **(client_options or {})}


class _TermLimits:
    """A logged-in account's search-term limit, by site, asked once per process --
    from whichever thread searches the site first."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_site: dict[str, int | None] = {}

    def known(self, site: str) -> bool:
        with self._lock:
            return site in self._by_site

    def get(self, site: str) -> int | None:
        with self._lock:
            return self._by_site.get(site)

    def set(self, site: str, limit: int | None) -> None:
        with self._lock:
            self._by_site[site] = limit


_TERM_LIMITS = _TermLimits()


@dataclass
class LivePage:
    """One page of a live search."""

    #: The posts, in the order asked for: tags as names, ``media_type`` added.
    posts: pl.DataFrame
    #: Pass back for the next page; None when the site has nothing further. A post's
    #: id, or the site's own cursor as text where it pages by one.
    cursor: int | str | None
    plan: SearchPlan
    #: "newest" or "oldest", or "site" where the site lists in an order of its own.
    order: str
    requests: int = 0
    #: Posts the site returned that the query's other filters left out.
    filtered: int = 0
    #: Posts the site listed without a file (hidden from this account).
    hidden: int = 0
    #: tag name -> the site's category code, where its posts say.
    categories: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """The page's cursor, order, requests and plan as plain data; the posts are separate."""
        return {
            "cursor": self.cursor,
            "order": self.order,
            "requests": self.requests,
            "filtered": self.filtered,
            "hidden": self.hidden,
            "plan": self.plan.as_dict(),
        }


async def live_page_async(
    site: Site,
    query: QueryBase | None = None,
    search: str = "",
    *,
    order: Literal["newest", "oldest"] = "newest",
    cursor: int | str | None = None,
    size: int | None = None,
    max_requests: int = 3,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    client_options: dict[str, Any] | None = None,
) -> LivePage:
    """The next page of ``query`` (and the site-syntax ``search``) on ``site``: up to
    ``size`` posts (the site's page size by default) from ``cursor`` on, in at most
    ``max_requests`` requests. A site that asks for a wait of more than 30 seconds
    (``max_retry_after`` in ``client_options``) is not waited for: that is an ApiError."""
    from .client import ApiClient

    if order not in ("newest", "oldest"):
        raise ConfigError(
            msg("order is 'newest' or 'oldest'"), field_path=("order",), input_value=order
        )
    site, creds = _resolve(site, credentials, anonymous=anonymous)
    spec = site.api_spec().posts
    size = min(size or spec.limit, spec.limit)
    oldest = order == "oldest"
    own = own_order(site)  # the site's own cursor, in the site's own order
    if oldest:
        check_oldest_first(site)
    async with ApiClient(site, creds, **_for_someone_waiting(client_options)) as client:
        if (
            creds is not None
            and site.api_spec().account is not None
            and not _TERM_LIMITS.known(site.name)
        ):
            _TERM_LIMITS.set(site.name, (await client.account()).get("term_limit"))
        plan = translate(site, query, search, term_limit=_TERM_LIMITS.get(site.name))
        check = page_filter(site, query, plan)
        found: list[pl.DataFrame] = []
        out = LivePage(posts=pl.DataFrame(), cursor=None, plan=plan, order="site" if own else order)
        at: int | str | None = cursor if cursor is not None else (0 if oldest else None)
        if not own and isinstance(at, str):  # an id that came as text
            at = int(at) if at.lstrip("-").isdigit() else None
        kept = 0
        while kept < size and client.requests < max_requests:
            items, onward = await client.page(
                spec,
                page_params(
                    spec,
                    plan.search,
                    at,
                    oldest=oldest,
                    size=spec.limit if check is not None else size - kept,
                ),
            )
            if not items:
                at = None
                break
            page = posts_page(items, site)
            frame = _kept(page, site, check, out, oldest=oldest, own=own)
            if not own:  # a site's own cursor cannot start mid-page: its page is kept whole
                frame = frame.head(size - kept)
            if frame.height:
                found.append(frame)
                kept += frame.height
            if own:
                at = None if onward == at else onward
            else:
                at = _next_cursor(
                    page,
                    frame,
                    at if isinstance(at, int) else None,
                    oldest=oldest,
                    full=kept >= size,
                )
            if at is None:
                break
        out.requests = client.requests
    out.posts = pl.concat(found, how="diagonal_relaxed") if found else pl.DataFrame()
    out.cursor = at
    return out


def _kept(
    page: PostsPage,
    site: Site,
    check: pl.Expr | None,
    out: LivePage,
    *,
    oldest: bool,
    own: bool = False,
) -> pl.DataFrame:
    """The page's posts in the order asked for, less those the filters leave out;
    ``out`` counts what was hidden and left out."""
    out.hidden += page.hidden
    out.categories.update(page.categories)
    frame = page.frame if own else page.frame.sort("id", descending=not oldest)
    frame = frame.with_columns(site.media_expr())
    if check is not None and frame.height:
        before = frame.height
        frame = frame.filter(check)
        out.filtered += before - frame.height
    return frame


def _next_cursor(
    page: PostsPage, frame: pl.DataFrame, at: int | None, *, oldest: bool, full: bool
) -> int | None:
    """Where the next page starts -- past the last post kept when the page is full,
    else past the whole page, since the filters left some of it out -- or None when
    the site gave nothing further."""
    edge = page.max_id if oldest else page.min_id
    if edge is None or (at is not None and (edge <= at if oldest else edge >= at)):
        return None
    return int(frame["id"][-1] if frame.height and full else edge)


async def tag_categories_async(
    site: Site,
    names: list[str],
    *,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    client_options: dict[str, Any] | None = None,
) -> dict[str, int]:
    """The site's category code for each of ``names`` it knows, from its tags route:
    for a site whose posts list their tags without categories (e621, Gelbooru)."""
    from ..events import NEVER_CANCELLED
    from .client import ApiClient
    from .fetch import _lookup
    from .mapping import frame_from

    site, creds = _resolve(site, credentials, anonymous=anonymous)
    endpoint = site.api_spec().tags
    if endpoint is None or not names:
        return {}
    async with ApiClient(site, creds, **_for_someone_waiting(client_options)) as client:
        found = await _lookup(client, endpoint, sorted(set(names)), cancel=NEVER_CANCELLED)
    if not found:
        return {}
    frame = frame_from(found, endpoint.columns, "tags", site).drop_nulls(["name", "category"])
    return dict(zip(frame["name"].to_list(), frame["category"].to_list(), strict=True))


#: The blocking forms, for recipes and the command line.
live_page = blocking(live_page_async)
tag_categories = blocking(tag_categories_async)
