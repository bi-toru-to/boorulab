"""A workspace's searches: counting, previewing, paging and collecting posts, the funnel, and the
tags of a selection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping, Sequence
import polars as pl
from ..collect import PostSet, count, explain_run, lazy_select, loosest, preview
from ..engine import context, validate, with_seed
from ..options import QueryBase
from ..i18n import msg
from ._host import WorkspaceHost

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab
    from ..collect import Page
    from ..registry import FilterContext


#: Bytes of ordered ids kept for paging (:meth:`Workspace.page`): about sixteen
#: million posts' worth across the queries paged most recently.
_ORDER_MEMO_BYTES = 64 * 1024 * 1024

#: Rows fetched at once for paging, and how many such windows are kept: a few MB.
_PAGE_WINDOW = 1_000

_PAGE_WINDOWS_KEPT = 4

#: Counts kept by query identity (:meth:`Workspace.count`): an int each, so a few
#: hundred cost a few hundred KB of keys at most.
_COUNTS_KEPT = 256


def _required_ids(query: QueryBase, vocab: TagVocab) -> list[int]:
    """The tag ids a query requires -- every term of every ``require`` group."""
    from ..filters.tags import parse_tag_groups

    text = query.filter_values().get("require")
    if not text:
        return []
    ids: list[int] = []
    for group in parse_tag_groups(text):
        for term in group:
            ids.extend(vocab.resolve(term))
    return ids


class Querying(WorkspaceHost):
    """Searching a workspace's posts. A mixin of :class:`~boorulab.workspace.Workspace`."""

    def scan(self) -> pl.LazyFrame:
        """A lazy scan of every post file. A column that only some sites use
        (``file_path``) reads as blank in a database built before the column existed,
        as it does for a site that has no use for it."""
        from .. import schema

        self._require_loaded()
        frame = pl.scan_parquet(self.paths.posts_glob)
        have = frame.collect_schema().names()
        missing = [c for c in schema.site_specific("posts") if c not in have]
        if missing:
            frame = frame.with_columns(
                pl.lit(None, dtype=schema.POSTS[c].dtype).alias(c) for c in missing
            )
        return frame

    def context(self, query: QueryBase | None = None) -> FilterContext:
        """What a filter needs beyond its own value: the tags, the pools and the site.

        ``query`` gives its rule for unknown values. Without a query, rows with
        unknown values are kept.
        """
        return context(self._workspace, query)

    def count(self, query: QueryBase) -> int:
        """How many posts match. It is fast enough to call while a slider moves.

        For example::

            query = Query(require="forest, river", exclude="night", min_score=50)
            print(ws.count(query))  # 5

        The count is kept by the query's identity, so asking again answers without a
        scan, as a search box does while the person types. A list's file is part of
        that identity (its path and when it last changed), so editing the list counts
        again.
        """
        ctx = self._checked(query)
        return self._count(query, ctx)

    def _count(self, query: QueryBase, ctx: FilterContext) -> int:
        """:meth:`count` once ``query`` is checked: from the memo, from a frame the filter
        cache already holds for exactly these steps, or by a scan."""
        key = query.identity()
        with self._lock:
            if key in self._count_memo:
                self._count_memo.move_to_end(key)
                return self._count_memo[key]
            generation = self._memo_generation
        total = self._count_from_cache(query)
        if total is None:
            total = count(self.scan(), query, ctx)
        with self._lock:
            # A cache cleared meanwhile (a rebuilt database) may have made this stale.
            if generation == self._memo_generation:
                self._count_memo[key] = total
                while len(self._count_memo) > _COUNTS_KEPT:
                    self._count_memo.popitem(last=False)
        return total

    def _count_from_cache(self, query: QueryBase) -> int | None:
        """The count, when the filter cache holds every row of exactly this query's steps
        and nothing narrows them further; ``None`` otherwise, or while a collect holds
        the cache -- a count never waits for one."""
        if query.scoped or query.shape:
            return None
        frame = self.cache.peek(query.steps())
        if frame is None:
            return None
        return min(frame.height, query.top_n) if query.top_n else frame.height

    def preview(self, query: QueryBase, n: int = 20) -> pl.DataFrame:
        """The first ``n`` matching posts, in the query's order, as a frame."""
        query = with_seed(query)
        ctx = self._checked(query)
        return preview(self.scan(), query, ctx, n)

    def page(
        self, query: QueryBase, offset: int = 0, limit: int = 100, *, total: bool = True
    ) -> Page:
        """One page of the matches, in the query's order: what a grid shows at a time.

        For example::

            page = ws.page(query.sort("score_desc"), offset=0, limit=2)
            print(page.total, len(page.posts), page.has_more)  # 5 2 True

        Only the page's posts are read whole. Ordering reads the id and the sort key
        (:func:`~boorulab.collect.first_rows`), so memory follows ``limit``, not how
        many posts match. Every post has one place in the order: ties go by id, and
        ``random`` is a shuffle with a seed. So page two follows page one exactly.
        ``total=False`` skips counting the matches, for a UI that already knows the
        count.

        ``offset`` is how many matches to skip, so the second page of 50 is
        ``offset=50``.

        An ``offset`` below 0 or a ``limit`` below 1 raises a ConfigError.
        """
        from ..collect import Page, rows_for
        from ..errors import ConfigError

        if offset < 0 or limit < 1:
            raise ConfigError(
                msg("offset must be 0 or more and limit 1 or more"),
                field_path=("offset",),
                input_value=(offset, limit),
            )
        if query.sort_by == "random" and query.seed is None:
            raise ConfigError(
                msg(
                    "a random order is reshuffled on every call unless it has a seed, so its pages would overlap; give the query a seed"
                ),
                field_path=("seed",),
                input_value=None,
            )
        ctx = self._checked(query)
        base = self.scan()
        selected = lazy_select(base, query, ctx)
        order = self._ordered(query, base, selected)
        schema = selected.collect_schema()
        # Rows come a window at a time: finding them by id costs the same for 1,000 as
        # for 100 (1.6 s on the real export, a scan of the id column), so the next pages
        # of a scroll are already here.
        first, last = offset // _PAGE_WINDOW, (offset + limit - 1) // _PAGE_WINDOW
        parts = []
        for window in range(first, last + 1):
            key = (query.identity(), window)
            with self._lock:
                cached = self._window_memo.get(key)
                if cached is not None:
                    self._window_memo.move_to_end(key)
            if cached is None:
                cached = rows_for(base, order.slice(window * _PAGE_WINDOW, _PAGE_WINDOW), schema)
                with self._lock:
                    self._window_memo[key] = cached
                    while len(self._window_memo) > _PAGE_WINDOWS_KEPT:
                        self._window_memo.popitem(last=False)
            parts.append(cached)
        rows = (
            pl.concat(parts).slice(offset - first * _PAGE_WINDOW, limit)
            if parts
            else pl.DataFrame(schema=schema)
        )
        return Page(
            posts=PostSet(df=rows, query=query, workspace=self._workspace, origin="page"),
            offset=offset,
            limit=limit,
            total=order.height if total else None,
        )

    def first_ids(self, query: QueryBase, n: int) -> pl.Series:
        """The ids of the first ``n`` matches, in the query's order. It is :meth:`page`
        without its posts, for a caller that reads a few of their columns itself. The
        order is the one pages are cut from, and is kept with it."""
        ctx = self._checked(query)
        base = self.scan()
        return self._ordered(query, base, lazy_select(base, query, ctx)).head(n)["id"]

    def selection(self, query: QueryBase) -> pl.LazyFrame:
        """What ``query`` selects, not yet read and in no particular order. It is for
        counting over, as the tags of a selection are counted.

        A query that keeps the first N selects those N posts: they are found by id,
        in the order pages are cut from. Without that order, every match would be
        read where N were asked for.
        """
        ctx = self._checked(query)
        base = self.scan()
        if not query.top_n:
            return lazy_select(base, query, ctx, ordered=False)
        ids = self._ordered(query, base, lazy_select(base, query, ctx))["id"]
        return base.filter(pl.col("id").is_in(ids.unique().implode()))

    def _ordered(
        self, query: QueryBase, base: pl.LazyFrame, selected: pl.LazyFrame
    ) -> pl.DataFrame:
        """A query's ordered ids, kept so the next page of it skips the filtering.

        The first page of a query pays for the scan; every later one reads only its own
        rows, and the total comes free. Bounded by bytes, least recently used first; a
        selection whose ids alone would take over a quarter of the budget is used for
        this page and not kept.
        """
        from ..collect import ordered_ids

        key = query.identity()
        with self._lock:
            if key in self._order_memo:
                self._order_memo.move_to_end(key)
                return self._order_memo[key]
        order = ordered_ids(base, selected)
        if order.estimated_size() > _ORDER_MEMO_BYTES // 4:
            return order
        with self._lock:
            self._order_memo[key] = order
            while sum(f.estimated_size() for f in self._order_memo.values()) > _ORDER_MEMO_BYTES:
                self._order_memo.popitem(last=False)
        return order

    def tag_counts(
        self, query: QueryBase, *, sample: int | None = None, seed: int = 0
    ) -> pl.DataFrame:
        """``(name, tag_id, count)``: how often each tag occurs in what ``query``
        selects, the commonest first. It is counted on a sample of at most ``sample``
        posts (20,000 by default), so memory stays bounded. The same query gives the
        same sample every time.

        ``seed`` picks a different sample.
        """
        from ..related import DEFAULT_SAMPLE, sample_tags, tag_counts

        selected, size = self.selection(query), self.count(query)
        return tag_counts(sample_tags(selected, size, sample or DEFAULT_SAMPLE, seed), self.vocab)

    def associated_tags(
        self,
        query: QueryBase,
        n: int = 30,
        *,
        category: str | Sequence[str] | None = None,
        min_posts: int = 3,
        min_share: float = 0.02,
        sample: int | None = None,
        seed: int = 0,
        tags: pl.DataFrame | None = None,
    ) -> pl.DataFrame:
        """The tags that usually go with what ``query`` selects, the best first: for a
        character, an artist or a theme. See :mod:`boorulab.related`.

        They are counted on a sample of at most ``sample`` posts (20,000 by default),
        and the same query gives the same sample every time. Only ids and tags are
        read, so a tag on two million posts costs the same as one on two hundred. The
        query's own required tags are left out. ``tags`` is a sample already drawn
        (:func:`~boorulab.related.sample_tags`), by a caller that says how many posts
        it holds.

        ``n`` is how many tags to give. ``category`` keeps one tag category or
        several, by the site's names. A tag is given only when it is on at least
        ``min_posts`` of the posts counted, and on at least the share ``min_share``
        of them (2% by default). ``seed`` picks a different sample.
        """
        from ..related import DEFAULT_SAMPLE, associated_tags, sample_tags

        if tags is None:
            selected, size = self.selection(query), self.count(query)
            tags = sample_tags(selected, size, sample or DEFAULT_SAMPLE, seed)
        return associated_tags(
            tags,
            self.vocab,
            total_posts=self.site_post_total(),
            n=n,
            min_posts=min_posts,
            min_share=min_share,
            category=category,
            exclude=_required_ids(query, self.vocab),
        )

    def diagnose(self, query: QueryBase) -> list:
        """What is worth telling the user about this query, as data.

        A GUI reads these: each :class:`~boorulab.diagnostics.Diagnostic` carries the
        field path of the widget it concerns. Scripts get the same findings as
        warnings from ``count``, ``preview`` and ``collect``.
        """
        from ..diagnostics import diagnose

        return diagnose(query, self.context(query))

    def _checked(self, query: QueryBase) -> FilterContext:
        """Validate, raise any diagnostics as warnings, and return the context.

        ``stacklevel`` is counted so a warning points at the caller's line rather than
        at this module: warn <- emit <- _checked <- count/preview/collect <- caller.
        """
        from ..diagnostics import diagnose, emit

        ctx = self.context(query)
        validate(query, ctx)
        emit(diagnose(query, ctx), stacklevel=3)
        return ctx

    def explain(self, query: QueryBase) -> list[dict[str, Any]]:
        """What each filter step removes, measured by running it.

        For example::

            for step in ws.explain(query):
                print(step["description"], step["rows"], step["removed"])
        """
        return explain_run(self.scan(), query, self.context(query))

    def collect(self, query: QueryBase, *, base: PostSet | None = None) -> PostSet:
        """Read the matching posts into memory, reusing what the cache holds.

        For example::

            posts = ws.collect(query.sort("score_desc", top_n=3))
            print(posts.df["id"].to_list())  # [9, 1, 3]

        ``base`` starts from a set already read, which is what :meth:`prefilter`
        returns.
        """
        query = with_seed(query)  # the result's query says which order it got
        ctx = self._checked(query)

        steps = query.steps()

        # A supplied base is seeded into the cache under *its own* step key rather than
        # used to shorten this query's key.
        #
        # Shortening was a correctness bug: the residual steps were cached as if they
        # had been applied to the whole table, so a later query with the same residual
        # and no base would be handed a frame that had silently been pre-filtered.
        # Seeding instead keeps every key meaning exactly what it says, and the normal
        # prefix search finds the base anyway.
        if base is not None and base.meta.get("steps"):
            self.cache.put(tuple(base.meta["steps"]), base.df)

        # The cache applies the filter steps; scoped blocks and ordering are deliberately
        # left out of it. Scoped blocks vary too freely to be worth a cache entry, and an
        # ordering is a terminal operation -- caching a sorted, truncated frame would let
        # a later query inherit a prefix that had already thrown rows away.
        from ..engine import apply_order, apply_scoped, apply_shape, attach_pool_positions

        cached = self.cache.resolve(steps, self.scan(), ctx)
        plan = apply_scoped(cached.lazy(), query, ctx)
        plan = apply_shape(plan, query, ctx)
        plan = attach_pool_positions(plan, query, ctx)
        result = apply_order(plan, query).collect()

        # The step tuple is only attached when the result really is every row those
        # steps select. A sorted, truncated or scoped result is a strict subset, and
        # labelling it with the full step tuple would let it be seeded into the cache
        # as if it were the whole population -- silently shrinking every later query
        # that shares the prefix. Measured before the fix: a `top_n=2` base turned a
        # later 11-post query into a 2-post one.
        meta = {"steps": tuple(steps)} if query.steps_describe_result() else {}
        return PostSet(
            df=result,
            query=query,
            workspace=self._workspace,
            origin=str(self.paths.posts),
            meta=meta,
        )

    def prefilter(self, **criteria: Any) -> PostSet:
        """Read a shared starting point into memory once.

        Several batches that all want ``min_score=50`` then pay for that filter once
        between them. Each narrows the result, not the whole table.

        The keyword ``criteria`` are filters, as ``Query`` takes them.
        """
        from ..options.query import query_model
        from ..registry import POST

        post_query = query_model(POST)  # boorulab.Query itself: one class per filter set

        query = post_query(**criteria)
        result = self.collect(query)
        result.meta["prefilter"] = criteria
        return result

    def collect_many(self, queries: Mapping[str, QueryBase]) -> dict[str, PostSet]:
        """Run several queries, sharing every run of filter steps they have in common.

        Two things make the sharing work. First, the loosest bound across all the
        queries is filtered once, so the costly early filters run once. Then the
        queries run in the order of their steps. That puts queries with common steps
        next to each other, so each finds the other's work still in the cache.
        """
        self._require_loaded()
        # Cluster queries that share an opening prefix so the cache is hit while
        # the entry is still warm. FilterStep is hashable but not orderable, so
        # sort on a stable textual rendering of the step tuple.
        ordered = sorted(
            queries.items(),
            key=lambda kv: tuple((s.cost, s.name, repr(s.key)) for s in kv[1].steps()),
        )
        base = self._shared_base([q for _, q in ordered])

        return {name: self.collect(query, base=base) for name, query in ordered}

    def _shared_base(self, queries: list[QueryBase]) -> PostSet | None:
        """Materialise what every query shares, if that is worth keeping in the cache.

        The point is that each query then narrows a frame in memory instead of
        rescanning the table. But criteria loose enough to be shared can select a large
        share of the table -- ``ratings=safe`` alone is 1.33 million posts -- and a
        frame the cache would refuse costs its whole size to build and saves nothing.
        So the shared selection is counted first, which reads one narrow column per
        filter, and built only if it will be kept.
        """
        from ..options.query import query_model
        from ..registry import POST

        post_query = query_model(POST)  # boorulab.Query itself: one class per filter set

        shared = loosest(queries) if len(queries) > 1 else {}
        if not shared:
            return None
        rows = self.count(post_query(**shared))
        if not self.cache.worth_keeping(rows, self.scan()):
            return None
        return self.prefilter(**shared)

    def search_tags(self, needle: str, limit: int = 25) -> list[dict[str, object]]:
        """Tags whose name matches ``needle``, the best match first: what a search box
        suggests as a tag is typed.

        For example::

            print([tag["name"] for tag in ws.search_tags("fo")])  # ['forest']

        ``limit`` is the most to give.
        """
        self._require_loaded()
        return self.vocab.search(needle, limit=limit)
