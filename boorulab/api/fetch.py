"""Fetching posts' tags and details through a site's API into a BooruLab export.

``fetch`` runs a search page by page -- newest first, each page continuing below the
lowest id already seen, or with ``order="oldest"`` oldest first, each page continuing
above the highest -- and writes every page as it arrives, so memory follows one
page however many are fetched. Then it looks up what the posts refer to:

* **tags** -- the site's own counts and categories for every tag on the posts, in name
  batches, so "rarest" names and related-tag rankings behave as on a full database;
  with ``tag_counts="local"``, counted within the posts instead, at no cost in requests;
* **pools** the posts belong to, where the site's posts say (e621);
* **tag aliases** pointing at those tags, if asked (``aliases=True``);
* the site's **extra tables** its profile or an extension says its API answers --
  tag implications, say -- looked up by those tags' names, for an extension to read
  (``extra=False`` skips them).

The export it writes is the same format ``db export`` writes, built with
``boorulab db build --from DIR``. ``sync`` continues an export with the posts added
since, and :func:`boorulab.db.append.append_export` adds such posts to a database built
from the site's own exports.

A fetch is bounded: ``limit`` posts, and ``max_requests`` requests (the site profile's number
unless given). Both say so in the report when they stop it.
"""

from __future__ import annotations

from .._aio import blocking

import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Mapping, cast

import polars as pl

from ..credentials import Credentials, find_credentials
from ..errors import AuthError, ConfigError
from ..events import NEVER_CANCELLED, Cancellation, Note, NullReporter, Reporter, Stage
from .client import ApiClient
from .mapping import frame_from, lookup_batches, posts_page
from .search import SearchPlan, page_filter, translate
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options.query import QueryBase
    from ..sites.base import Site
    from .mapping import PostsPage
    from ..exchange import ExportWriter
    from ..sites.api import LookupEndpoint
    from ..sites.api import PostsEndpoint

TagCounts = Literal["site", "local"]


@dataclass
class FetchReport:
    """What a fetch did, as data for the command line, a GUI or a log."""

    site: str
    directory: str
    search: str
    posts: int = 0
    pages: int = 0
    requests: int = 0
    #: Why it stopped: "end" (no more posts), "limit", "max requests", "cancelled".
    stopped: str = ""
    checked_here: list[str] = field(default_factory=list)
    later: list[str] = field(default_factory=list)
    #: "newest" first, or "oldest": the way the pages were walked.
    order: str = "newest"
    #: Posts the site listed without a file (hidden from this account).
    hidden: int = 0
    #: Posts a page returned that the query's other filters left out.
    filtered: int = 0
    tags: int = 0
    tag_counts: str = "site"
    tags_counted_locally: int = 0
    aliases: int = 0
    pools: int = 0
    #: Rows of each extra table fetched, by name.
    extra: dict[str, int] = field(default_factory=dict)
    site_posts: int | None = None
    min_id: int | None = None
    max_id: int | None = None
    account: bool = False
    elapsed: float = 0.0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data."""
        return asdict(self)

    def describe(self) -> str:
        """The fetch as text for a person: its posts, pages and requests, the search,
        why it stopped, and what else it wrote."""
        lines = [
            f"{self.posts:,} posts from {self.site} in {self.pages:,} pages "
            f"({self.requests:,} requests, {self.elapsed:,.0f}s) -> {self.directory}",
            f"search: {self.search or '(every post)'}; stopped: {self.stopped}",
        ]
        if self.checked_here:
            lines.append("checked on each page: " + "; ".join(self.checked_here))
        if self.later:
            lines.append("applied when you query the database: " + "; ".join(self.later))
        extra = [f"{self.tags:,} tags ({self.tag_counts} counts)"]
        if self.pools:
            extra.append(f"{self.pools:,} pools")
        if self.aliases:
            extra.append(f"{self.aliases:,} aliases")
        extra.extend(f"{rows:,} {name}" for name, rows in self.extra.items())
        lines.append(", ".join(extra))
        if self.hidden:
            lines.append(
                f"{self.hidden:,} posts were listed without a file (hidden from "
                "this account) and left out"
            )
        lines.extend(self.notes)
        return "\n".join(lines)


def _resolve(
    site: Site | str, credentials: Credentials | None, *, anonymous: bool
) -> tuple[Site, Credentials | None]:
    from ..sites import get_site

    site = get_site(site)
    site.api_spec()  # one with no API is refused here
    # A site that takes no key is never sent one, whatever is stored or given.
    keys = site.api_spec().keys
    creds = None if anonymous or not keys else find_credentials(site.name, credentials)
    if creds is None and site.api_spec().requires_auth:
        raise AuthError(
            f"{site.title or site.name} answers only an account's requests: store your "
            f"{site.api_spec().login_label} and API key with 'boorulab auth set {site.name}', or "
            f"set {_env_hint(site.name)}. {site.api_spec().key_help}".strip(),
            site=site.name,
        )
    return site, creds


def _env_hint(site: str) -> str:
    from ..credentials import env_names

    return " and ".join(env_names(site))


async def fetch_async(
    site: Site | str,
    into: str | Path,
    *,
    search: str = "",
    query: QueryBase | None = None,
    limit: int | None = None,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    tag_counts: TagCounts = "site",
    aliases: bool = False,
    pools: bool = True,
    extra: bool = True,
    format: Literal["parquet", "csv"] = "parquet",
    replace: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    newer_than: int | None = None,
    order: Literal["newest", "oldest"] = "newest",
    client_options: dict[str, Any] | None = None,
    _resume: ExportWriter | None = None,
) -> FetchReport:
    """Fetch what ``search`` and ``query`` select from ``site`` into the export folder
    ``into``. ``order="oldest"`` starts from the site's first posts, so a ``limit``
    keeps the oldest. ``newer_than`` keeps only the posts above that post id, which is
    what bringing a database up to date needs: they are read from that id upward,
    oldest first whatever ``order`` says, so a fetch that stops at ``max_requests``
    has every post up to where it stopped and the next one carries on from there.
    A site whose profile gives no way to list upward
    (:attr:`~boorulab.sites.api.Paging.upward`) is read newest first down to that id,
    and one that lists posts in an order of its own is read whole: stopped at
    ``max_requests``, either may have passed posts over, and its report says so.
    ``site`` is a site or its name, such as ``"safebooru"``.

    For example::

        report = fetch("safebooru", "exports/sky", search="sky", limit=200)
        build_from_export("sky_workspace", "exports/sky")

    A site that takes a key is sent ``credentials``, if given, or else the key stored
    for it in the environment, the keyring or the credentials file.
    ``anonymous=True`` sends none. A site that answers only an account's requests
    raises an :class:`AuthError` when there is no key.

    The fetch stops after ``limit`` posts, or once ``max_requests`` requests have been
    made, whichever comes first, and the report says which. Retries, and requests that
    prepare the search, count. By default, ``max_requests`` is the number in the site's
    profile.
    ``rate`` is the most requests a second, at most the site's own rate, which is
    used without it. ``client_options`` are further settings for the HTTP client,
    such as ``timeout`` and ``max_retries``.

    ``tag_counts="site"`` looks up the site's own counts and categories for every tag
    on the posts. ``"local"`` counts within the posts, and costs no requests.
    ``aliases=True`` also fetches the tag aliases that point at those tags.
    ``pools=False`` leaves out the pools the posts belong to, and ``extra=False``
    leaves out the site's extra tables. ``format`` is the export's file format, and
    ``replace=True`` writes over an export already in ``into``.
    """
    from ..exchange import ExportWriter
    from ..options import query_data

    site, creds = _resolve(site, credentials, anonymous=anonymous)
    api = site.api_spec()
    _check_arguments(tag_counts=tag_counts, limit=limit, order=order)
    if order == "oldest":
        check_oldest_first(site)
    # Upward from the posts held, where the site can list them so: stopped anywhere,
    # what is kept has no gap below it. A site that can't is read as any fetch reads it.
    upward = order == "oldest" or (newer_than is not None and api.posts.paging.upward)
    reporter = reporter or NullReporter()
    started = time.monotonic()
    report = FetchReport(
        site=site.name,
        directory=str(Path(into)),
        search="",
        tag_counts=tag_counts,
        account=creds is not None,
        order="oldest" if upward else order,
    )
    writer = (
        ExportWriter(
            into,
            site,
            format=format,
            blank=site.absent("posts"),
            replace=replace,
            source={
                "kind": "api",
                "base_url": api.base_url,
                "search": search,
                "query": query_data(query) if query is not None else {},
                "account": creds is not None,
            },
        )
        if _resume is None
        else _resume
    )

    async with ApiClient(
        site, creds, rate=rate, reporter=reporter, cancel=cancel, **dict(client_options or {})
    ) as client:
        plan = await _plan(client, site, creds, query, search)
        report.search, report.checked_here, report.later = (
            plan.search,
            plan.checked_here,
            plan.later,
        )
        for line in plan.describe():
            reporter.emit(Note("api", line))
        names, categories, pool_ids, post_rows = await _pages(
            client,
            writer,
            plan,
            page_filter(site, query, plan),
            report,
            limit=limit,
            budget=max_requests or api.max_requests,
            floor=newer_than,
            reporter=reporter,
            cancel=cancel,
            site=site,
            oldest=upward,
            extra=extra,
        )
        report.requests = client.requests
        if report.posts == 0 and _resume is None:
            report.elapsed = time.monotonic() - started
            report.notes.append("the search found no posts; nothing was written")
            return report

        site_posts = None
        if tag_counts == "site" and api.total is not None:
            site_posts = await client.site_total()
        report.site_posts = site_posts
        await _write_lookups(
            client,
            writer,
            site,
            names,
            categories,
            pool_ids,
            report,
            tag_counts=tag_counts,
            aliases=aliases,
            pools=pools,
            extra=extra,
            post_rows=post_rows,
            cancel=cancel,
            reporter=reporter,
        )
        report.requests = client.requests

    resumed = _resume is not None
    estimated = False
    newest = writer._ids[1]
    if tag_counts == "site" and site_posts is None and newest:
        # No count from the site (e621): its newest id bounds it, since deleted posts
        # keep their ids. Close enough for ranking related tags; said so.
        site_posts, estimated = int(newest), True
        report.notes.append(
            "the site gives no post count; its newest id stands in "
            "for it when related tags are ranked"
        )
    manifest = writer.finish(
        tag_counts=writer.manifest.tag_counts if resumed else tag_counts,
        site_posts=site_posts,
        site_posts_estimated=estimated,
        cursor={
            "search": plan.search,
            "user_search": search,
            "query": query_data(query) if query is not None else {},
            "aliases": aliases,
            "pools": pools,
            "extra": extra,
            "order": order,
            "complete": report.stopped == "end"
            or (resumed and writer.manifest.cursor.get("complete", False)),
        },
    )
    if not resumed:
        report.posts = manifest.rows("posts")
    report.min_id, report.max_id = manifest.min_id, manifest.max_id
    report.elapsed = time.monotonic() - started
    return report


def check_oldest_first(site: Site) -> None:
    """Raise a ConfigError where ``site`` can't list its posts oldest first. Asked so
    anyway, a site paged by a search term alone answers with its newest page, and the
    reader, finding nothing above that, would call it the end."""
    paging = site.api_spec().posts.paging
    if paging.upward:
        return
    name = site.title or site.name
    raise ConfigError(
        msg("{name} lists posts in an order of its own; it has no oldest first", name=name)
        if paging.kind == "cursor"
        else msg(
            "{name} can't list its posts oldest first: its profile pages by a search term "
            "and names no term that orders the list so (paging.ascending)",
            name=name,
        ),
        field_path=("order",),
        input_value="oldest",
    )


def _check_arguments(*, tag_counts: str, limit: int | None, order: str) -> None:
    if tag_counts not in ("site", "local"):
        raise ConfigError(
            msg("tag_counts is 'site' or 'local'"),
            field_path=("tag_counts",),
            input_value=tag_counts,
        )
    if limit is not None and limit < 1:
        raise ConfigError(msg("limit must be at least 1"), field_path=("limit",), input_value=limit)
    if order not in ("newest", "oldest"):
        raise ConfigError(
            msg("order is 'newest' or 'oldest'"), field_path=("order",), input_value=order
        )


async def _plan(
    client: ApiClient, site: Site, creds: Credentials | None, query: QueryBase | None, search: str
) -> SearchPlan:
    """The search to send, within the account's term limit."""
    api = site.api_spec()
    term_limit = None
    if creds is not None and api.account is not None:
        term_limit = (await client.account()).get("term_limit")
    plan = translate(site, query, search, term_limit=term_limit)
    if (
        any("over the term limit" in c and c.startswith("require") for c in plan.checked_here)
        and api.tags is not None
    ):
        # Spend one request to send the rarest tags: the fewer posts the site
        # returns, the fewer pages are needed.
        plan = translate(
            site, query, search, term_limit=term_limit, counts=await _required_counts(client, query)
        )
    return plan


async def _required_counts(client: ApiClient, query: QueryBase | None) -> dict[str, int]:
    from ..filters.tags import parse_tag_groups

    endpoint = client.api.tags
    if endpoint is None or query is None:  # no tag lookup to count with, or nothing required
        return {}
    groups = parse_tag_groups(query.filter_values().get("require", ""))
    names = [t for t in (groups[0] if len(groups) == 1 else ()) if "*" not in t]
    found = await client.items(
        endpoint, {endpoint.by: endpoint.sep.join(names), endpoint.limit_param: endpoint.limit}
    )
    frame = frame_from(found, endpoint.columns, "tags", client.site)
    return {n: int(c or 0) for n, c in zip(frame["name"], frame["post_count"], strict=True)}


async def _pages(
    client: ApiClient,
    writer: ExportWriter,
    plan: SearchPlan,
    check: pl.Expr | None,
    report: FetchReport,
    *,
    limit: int | None,
    budget: int,
    floor: int | None,
    reporter: Reporter,
    cancel: Cancellation,
    site: Site,
    oldest: bool = False,
    extra: bool = True,
) -> tuple[Counter[str], dict[str, int], set[int], dict[str, list[pl.DataFrame]]]:
    """The paging loop: returns (tag name -> local count, name -> category, pool ids,
    extra table -> its rows read from the posts kept).
    Newest first steps below the lowest id seen; oldest first above the highest."""
    pager = _Pager(site, plan, check, report, limit=limit, floor=floor, oldest=oldest)
    if extra:
        pager.post_tables = {n: t for n, t in site.extra_tables().items() if t.posts}
    with Stage(
        msg("fetch posts' tags and details"),
        reporter,
        total=limit,
        unit=msg("posts"),
        cancel=cancel,
    ) as stage:
        while (stop := pager.stop(client.requests, budget, cancel)) is None:
            items, onward = await client.page(pager.spec, pager.params())
            report.pages += 1
            if not items:
                stop = "end"
                break
            page = posts_page(items, site)
            kept = pager.keep(page, items, writer)
            stage.advance(
                kept,
                detail=msg(
                    "page {pages}, id {oldest}",
                    pages=report.pages,
                    oldest=page.max_id if oldest else page.min_id,
                ),
            )
            if (stop := pager.step(page, onward)) is not None:
                break
    report.stopped = stop
    return pager.names, pager.categories, pager.pool_ids, pager.post_rows


class _Pager:
    """Where the next page starts, and what the posts kept so far hold."""

    def __init__(
        self,
        site: Site,
        plan: SearchPlan,
        check: pl.Expr | None,
        report: FetchReport,
        *,
        limit: int | None,
        floor: int | None,
        oldest: bool,
    ) -> None:
        self.site, self.plan, self.check, self.report = site, plan, check, report
        self.spec = site.api_spec().posts
        self.limit, self.floor, self.oldest = limit, floor, oldest
        #: The site pages by a cursor of its own, in its own order.
        self.own = self.spec.paging.kind == "cursor"
        if oldest:
            check_oldest_first(site)
        self.names: Counter[str] = Counter()
        self.categories: dict[str, int] = {}
        self.pool_ids: set[int] = set()
        #: The site's extra tables read from its posts, and each one's rows so far.
        self.post_tables: dict[str, Any] = {}
        self.post_rows: dict[str, list[pl.DataFrame]] = {}
        # Oldest first starts above the posts held, or at the site's first post.
        self.cursor: int | str | None = (floor or 0) if oldest else None
        self.kept = 0

    def stop(self, requests: int, budget: int, cancel: Cancellation) -> str | None:
        """Why no further page is fetched, or None to fetch one."""
        if self.limit is not None and self.kept >= self.limit:
            return "limit"
        if requests >= budget:
            note = f"stopped after {budget} requests; raise --max-requests to fetch more"
            if self.floor is not None and self.own:
                # Read in the site's order, not upward: what lies further on is unknown.
                note = (
                    f"stopped after {budget} requests, before the end of the site's list. "
                    "The site lists posts in an order of its own, so newer posts may lie "
                    "further on, and a later run does not go back for them. A higher "
                    "--max-requests reads further in one run, but does not bring back "
                    "posts already passed over"
                )
            elif self.floor is not None and self.oldest:
                # Read upward from the posts held: what is kept has no gap below it.
                note = (
                    f"stopped after {budget} requests, before the site's newest post; "
                    "update again for the rest"
                )
            elif self.floor is not None:
                # Newest first, on a site that can't list upward: a gap is left below.
                note = (
                    f"stopped after {budget} requests, before reaching the posts held. "
                    "The site's profile gives no way to list its posts oldest first, so the "
                    "posts between were not read, and a later run does not go back for "
                    "them. A higher --max-requests reads further in one run, but does not "
                    "bring back posts already passed over"
                )
            if self.site.api_spec().bulk_note:
                note += f". {self.site.api_spec().bulk_note}"
            self.report.notes.append(note)
            return "max requests"
        return "cancelled" if cancel.is_cancelled else None

    def params(self) -> dict[str, Any]:
        """The next page's request."""
        spec = self.spec
        # A small fetch asks for a small page; one checked here asks for whole pages,
        # since some of each may be left out.
        whole = self.limit is None or self.check is not None
        return page_params(
            spec,
            self.plan.search,
            self.cursor,
            oldest=self.oldest,
            size=spec.limit
            if whole or self.limit is None
            else min(spec.limit, self.limit - self.kept),
        )

    def keep(self, page: PostsPage, items: list, writer: ExportWriter) -> int:
        """Write the page's posts the fetch keeps; returns how many."""
        report = self.report
        report.hidden += page.hidden
        # A site may order a page either way; a limit keeps the end asked for.
        frame = page.frame if self.own else page.frame.sort("id", descending=not self.oldest)
        if self.floor is not None:
            frame = frame.filter(pl.col("id") > self.floor)
        if self.check is not None and frame.height:
            before = frame.height
            frame = frame.with_columns(self.site.media_expr()).filter(self.check).drop("media_type")
            report.filtered += before - frame.height
        if self.limit is not None:
            frame = frame.head(self.limit - self.kept)
        if frame.height:
            self._record(frame, page, items, writer)
        return frame.height

    def _record(
        self, frame: pl.DataFrame, page: PostsPage, items: list, writer: ExportWriter
    ) -> None:
        writer.add_posts(frame)
        self.kept += frame.height
        self.report.posts += frame.height
        for tags in frame["tags"].to_list():
            self.names.update(tags)
        for name in set(self.names) - set(self.categories):
            if name in page.categories:
                self.categories[name] = page.categories[name]
        if self.spec.pools:
            self.pool_ids |= _pools_of(items, self.spec.pools, set(frame["id"].to_list()))
        if self.post_tables:
            from ..db.extra import extra_from_api

            kept = _items_kept(items, self.spec.columns["id"].path, set(frame["id"].to_list()))
            for name, table in self.post_tables.items():
                self.post_rows.setdefault(name, []).append(
                    extra_from_api(kept, name, table, posts=True)
                )

    def step(self, page: PostsPage, onward: str | None = None) -> str | None:
        """Move the cursor past ``page``; returns why paging ends there, if it does.
        ``onward`` is where the site says the next page starts, for one paged its own way."""
        if self.own:
            if onward is None or onward == self.cursor:
                return "end"
            self.cursor = onward
            return None
        if not self.oldest and self.floor is not None:
            # Newest first down to the posts held: a page that reaches them is the last.
            if page.min_id is not None and page.min_id <= self.floor:
                return "end"
        edge = page.max_id if self.oldest else page.min_id
        at = self.cursor if isinstance(self.cursor, int) else None
        if edge is None or (at is not None and (edge <= at if self.oldest else edge >= at)):
            return "end"  # no progress: the site has nothing further that way
        self.cursor = edge
        return None


def page_params(
    spec: PostsEndpoint, search: str, cursor: int | str | None, *, oldest: bool, size: int
) -> dict[str, Any]:
    """A request for ``size`` posts of ``search`` past ``cursor``: below it newest
    first, above it oldest first, paged the way the endpoint ``spec`` pages."""
    params: dict[str, Any] = {spec.limit_param: size}
    paging = spec.paging
    if paging.kind == "cursor":  # the site's own: sent back as it was given
        if cursor is not None:
            params[paging.param] = cursor
        params[spec.search_param] = search
        return params
    if cursor is not None:
        step = (paging.after if oldest else paging.before).format(id=cursor)
        if paging.kind == "param":
            params[paging.param] = step
        else:
            search = f"{search} {step}".strip()
    if oldest and paging.ascending:
        search = f"{search} {paging.ascending}".strip()
    params[spec.search_param] = search
    return params


def _items_kept(items: list, id_path: str, keep: set[int]) -> list:
    """The items of a page whose posts the fetch kept, as the API answered them."""
    from .mapping import get_path

    out = []
    for item in items:
        try:
            if int(get_path(item, id_path)) in keep:
                out.append(item)
        except (TypeError, ValueError):  # no id: no post
            continue
    return out


def _pools_of(items: list, path: str, keep: set[int]) -> set[int]:
    from .mapping import get_path

    out: set[int] = set()
    for item in items:
        if item.get("id") not in keep:
            continue
        for value in get_path(item, path) or ():
            try:
                out.add(int(value))
            except (TypeError, ValueError):  # not a number: not an id
                continue
    return out


async def _lookup(
    client: ApiClient, endpoint: LookupEndpoint, keys: list[str], *, cancel: Cancellation
) -> list:
    """Every row ``endpoint`` holds for ``keys``: batched, and for an endpoint that
    pages, each batch read to its end."""
    found: list = []
    for batch in lookup_batches(
        keys, limit=endpoint.limit, sep=endpoint.sep, max_chars=endpoint.max_url
    ):
        params = {endpoint.by: endpoint.sep.join(batch), endpoint.limit_param: endpoint.limit}
        found.extend(await _lookup_batch(client, endpoint, params, cancel=cancel))
    return found


async def _lookup_batch(
    client: ApiClient, endpoint: LookupEndpoint, params: dict, *, cancel: Cancellation
) -> list:
    """One batch's rows, paging down by id while pages come back full; or, for a
    lookup paged by the site's own cursor, on to where each answer says the next starts."""
    from .mapping import get_path

    found: list = []
    paging = endpoint.paging
    own = paging is not None and paging.kind == "cursor"
    cursor: int | None = None  # the lowest id seen, for a lookup paged by id
    mark: str | None = None  # where the site said the next page starts, for its own
    while True:
        cancel.check()
        query = dict(params)
        if paging is not None and own and mark is not None:
            query[paging.param] = mark
        elif paging is not None and cursor is not None:
            query[paging.param] = paging.before.format(id=cursor)
        items, onward = await client.page(endpoint, query)
        found.extend(items)
        if own:
            if not items or onward is None or onward == mark:
                return found
            mark = onward
            continue
        if paging is None or len(items) < endpoint.limit:
            return found
        ids = [i for i in (get_path(item, "id") for item in items) if isinstance(i, int)]
        lowest = min(ids) if ids else None
        if lowest is None or (cursor is not None and lowest >= cursor):
            return found
        cursor = lowest


async def _write_lookups(
    client: ApiClient,
    writer: ExportWriter,
    site: Site,
    names: Counter,
    categories: dict,
    pool_ids: set,
    report: FetchReport,
    *,
    tag_counts: str,
    aliases: bool,
    pools: bool,
    extra: bool,
    cancel: Cancellation,
    reporter: Reporter,
    post_rows: Mapping[str, list[pl.DataFrame]] | None = None,
) -> None:
    from ..exchange import read_table

    api = site.api_spec()
    resumed = writer.manifest.tables.get("tags") is not None
    old_tags = read_table(writer.directory, writer.manifest, "tags") if resumed else None
    wanted = sorted(names)
    if old_tags is not None:
        known = set(old_tags["name"].to_list())
        wanted = [n for n in wanted if n not in known]

    local = pl.DataFrame(
        {
            "name": wanted,
            "category": pl.Series([categories.get(n, 0) for n in wanted], dtype=pl.UInt8),
            "post_count": pl.Series([names[n] for n in wanted], dtype=pl.UInt32),
        },
        schema={"name": pl.String, "category": pl.UInt8, "post_count": pl.UInt32},
    )
    tags = local
    if tag_counts == "site" and api.tags is not None and wanted:
        tags = await _site_counts(client, site, local, report, cancel=cancel, reporter=reporter)
    if old_tags is not None:
        tags = pl.concat([old_tags, tags], how="diagonal_relaxed")
    report.tags = writer.write_table("tags", tags)

    if aliases and api.aliases is not None:
        targets = sorted(set(tags["name"].to_list()) if old_tags is None else wanted)
        found = await _lookup(client, api.aliases, targets, cancel=cancel)
        frames = _with_old(writer, "tag_aliases", site, api.aliases, found, old_first=True)
        if frames:
            report.aliases = writer.write_table(
                "tag_aliases", pl.concat(frames, how="diagonal_relaxed")
            )

    if extra:
        await _write_extra(
            client,
            writer,
            site,
            tags,
            wanted,
            report,
            resumed=old_tags is not None,
            cancel=cancel,
            post_rows=post_rows or {},
        )

    if pools and api.pools is not None and pool_ids:
        found = await _lookup(client, api.pools, [str(i) for i in sorted(pool_ids)], cancel=cancel)
        frames = _with_old(writer, "pools", site, api.pools, found, old_first=False)
        if frames:
            table = pl.concat(frames, how="diagonal_relaxed").unique(
                subset=["id"], keep="first", maintain_order=True
            )
            report.pools = writer.write_table("pools", table)


async def _write_extra(
    client: ApiClient,
    writer: ExportWriter,
    site: Site,
    tags: pl.DataFrame,
    new: list[str],
    report: FetchReport,
    *,
    resumed: bool,
    cancel: Cancellation,
    post_rows: Mapping[str, list[pl.DataFrame]],
) -> None:
    """Each extra table the site's API answers, looked up by the tags' names -- on a
    sync, the new tags' only, added to what the export held -- and each read from the
    posts the fetch kept."""
    from ..db.extra import extra_from_api
    from ..exchange import read_extra

    for name, table in site.extra_tables().items():
        if table.api is None and name not in post_rows:
            continue
        found: list = []
        if table.api is not None:
            targets = new if resumed else sorted(set(tags["name"].to_list()))
            found = await _lookup(client, table.api, targets, cancel=cancel) if targets else []
        frames = [
            f
            for f in (
                read_extra(writer.directory, writer.manifest, name),
                extra_from_api(found, name, table) if table.api is not None else None,
                *post_rows.get(name, ()),
            )
            if f is not None and f.height
        ]
        if frames:
            report.extra[name] = writer.write_extra(
                name, pl.concat(frames, how="diagonal_relaxed").unique(maintain_order=True)
            )


async def _site_counts(
    client: ApiClient,
    site: Site,
    local: pl.DataFrame,
    report: FetchReport,
    *,
    cancel: Cancellation,
    reporter: Reporter,
) -> pl.DataFrame:
    """The tags with the site's counts, and counted within these posts where the site
    returned none."""
    wanted = local["name"].to_list()
    with Stage(
        msg("look up tags"), reporter, total=len(wanted), unit=msg("tags"), cancel=cancel
    ) as stage:
        endpoint = site.api_spec().tags
        found = await _lookup(client, endpoint, wanted, cancel=cancel) if endpoint else []
        stage.advance(len(wanted))
    frame = frame_from(found, endpoint.columns, "tags", site) if found and endpoint else None
    if frame is None or not frame.height:
        report.tags_counted_locally = local.height
        return local
    frame = frame.filter(pl.col("name").is_in(wanted)).unique(subset=["name"], keep="first")
    missing = local.filter(~pl.col("name").is_in(frame["name"].implode()))
    report.tags_counted_locally = missing.height
    if missing.height:
        report.notes.append(
            f"{missing.height:,} tags the site did not return are counted within these posts"
        )
    return pl.concat([frame, missing], how="diagonal_relaxed")


def _with_old(
    writer: ExportWriter,
    table: str,
    site: Site,
    endpoint: LookupEndpoint,
    found: list,
    *,
    old_first: bool,
) -> list[pl.DataFrame]:
    """The rows just looked up for ``table`` and those an earlier fetch wrote, in the
    order that decides which wins."""
    from ..exchange import read_table

    frame = frame_from(found, endpoint.columns, table, site) if found else None
    old = read_table(writer.directory, writer.manifest, table)
    pair = (old, frame) if old_first else (frame, old)
    return [f for f in pair if f is not None and f.height]


#: The blocking form, for recipes and the command line.
fetch = blocking(fetch_async)


async def sync_async(
    directory: str | Path,
    *,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    site: Site | str | None = None,
    client_options: dict[str, Any] | None = None,
) -> FetchReport:
    """Add the posts the site has gained since an API export was fetched. It runs the
    same search, upward from the newest post the export holds, so a sync that stops at
    ``max_requests`` has left no gap and the next carries on (where the site can list
    upward: see :func:`fetch_async`). Tags new to the export are
    looked up, and the tags already there keep their counts. ``site`` defaults to the
    export's site, and a :class:`~boorulab.sites.Site` of that name may be given
    instead.

    ``directory`` is the export's folder. ``credentials``, ``anonymous``, ``rate``,
    ``max_requests`` and ``client_options`` are as :func:`fetch_async` takes them.

    An export that was not fetched through an API raises a ConfigError, because it
    has no search to continue.
    """
    from ..exchange import ExportWriter, read_manifest
    from ..options import query_model
    from ..registry import POST
    from ..sites import get_site

    manifest = read_manifest(directory)
    if manifest.source.get("kind") != "api":
        raise ConfigError(
            msg(
                "{directory} was not fetched through an API, so there is no search to continue",
                directory=directory,
            ),
            field_path=("directory",),
        )
    site = get_site(site if site is not None else manifest.site)
    if site.name != manifest.site:
        raise ConfigError(
            msg(
                "{directory} holds {site} posts, not {name}",
                directory=directory,
                site=manifest.site,
                name=site.name,
            ),
            field_path=("site",),
            input_value=site.name,
        )
    cursor = manifest.cursor
    query = query_model(POST)(**cursor["query"]) if cursor.get("query") else None
    writer = ExportWriter(directory, site, resume=manifest)
    return await fetch_async(
        site,
        directory,
        search=cursor.get("user_search", ""),
        query=query,
        credentials=credentials,
        anonymous=anonymous,
        rate=rate,
        max_requests=max_requests,
        tag_counts=cast(Literal["site", "local"], manifest.tag_counts),
        aliases=bool(cursor.get("aliases")),
        pools=bool(cursor.get("pools", True)),
        extra=bool(cursor.get("extra", True)),
        reporter=reporter,
        cancel=cancel,
        newer_than=manifest.max_id,
        client_options=client_options,
        _resume=writer,
    )


#: The blocking form, for recipes and the command line.
sync = blocking(sync_async)


__all__ = ["FetchReport", "fetch", "fetch_async", "sync", "sync_async"]
