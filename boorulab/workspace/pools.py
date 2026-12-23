"""A workspace's pools: searching them, the posts in them, and a post's pools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable, cast, overload
import polars as pl
from ..collect import PostSet, count, explain_run, preview
from ..engine import validate
from ..errors import UsageError
from ..options import QueryBase
from ._host import WorkspaceHost

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PoolSet
    from ..db.pools import PoolIndex
    from ..registry import FilterContext


class Pools(WorkspaceHost):
    """A workspace's pools. A mixin of :class:`~boorulab.workspace.Workspace`."""

    @property
    def pools(self) -> PoolIndex:
        """The :class:`~boorulab.db.pools.PoolIndex`, which has ``search``, ``top``,
        ``pools_for`` and ``members``.

        The pool tables load when this is first read. A ``PoolsNotBuiltError`` is
        raised then if no pools export has been built.
        """
        with self._lock:
            if self._pool_index is None:
                from ..db.pools import PoolIndex

                self._pool_index = PoolIndex(
                    self.paths,
                    site_has_pools=(self.site.has_table("pools") or self.paths.pools.exists()),
                    site=self.site.name,
                )
            return self._pool_index

    def _pool_query(self, query: QueryBase) -> FilterContext:
        from ..registry import POOL

        if getattr(query, "entity", None) != POOL:
            raise UsageError("expected a PoolQuery")
        ctx = self.context(query)
        validate(query, ctx)
        return ctx

    def count_pools(self, query: QueryBase) -> int:
        """How many pools match. The pools table has a few tens of thousands of rows, so
        this is always fast."""
        ctx = self._pool_query(query)
        return count(self.pools.frame.lazy(), query, ctx)

    def preview_pools(self, query: QueryBase, n: int = 20) -> pl.DataFrame:
        """The first ``n`` matching pools, in the query's order, as a frame."""
        ctx = self._pool_query(query)
        return preview(self.pools.frame.lazy(), query, ctx, n)

    def collect_pools(self, query: QueryBase) -> PoolSet:
        """The matching pools, with their statistics, as a :class:`PoolSet`.

        Nothing is cached: the pools table is small enough that filtering all of it
        is faster than looking up earlier work.
        """
        from ..collect import PoolSet, lazy_select

        ctx = self._pool_query(query)
        frame = lazy_select(self.pools.frame.lazy(), query, ctx).collect()
        return PoolSet(df=frame, query=query, workspace=self._workspace)

    def explain_pools(self, query: QueryBase) -> list[dict[str, Any]]:
        """What each filter step of a pool query removes, measured as :meth:`explain`
        measures a post query's."""
        return explain_run(self.pools.frame.lazy(), query, self._pool_query(query))

    @overload
    def pools_for(self, posts: int) -> pl.DataFrame: ...
    @overload
    def pools_for(self, posts: PostSet) -> PoolSet: ...

    def pools_for(self, posts: int | PostSet) -> pl.DataFrame | PoolSet:
        """The pools that hold a post, or the pools that hold any post of a selection.

        Given one post id, it returns a frame of the post's pools, with its page
        number in each. Given a :class:`PostSet`, it returns a :class:`PoolSet` of
        every pool that holds at least one of its posts. That is the reverse of
        :meth:`posts_in`.
        """
        if isinstance(posts, int):
            return self.pools.pools_for(posts)
        from ..collect import PoolSet

        ids = posts.df["id"]
        pool_ids = self.pools.members.filter(
            pl.col("post_id").is_in(ids.cast(pl.UInt32).implode())
        )["pool_id"].unique()
        frame = self.pools.frame.filter(pl.col("id").is_in(pool_ids.implode())).sort("id")
        return PoolSet(df=frame, workspace=self._workspace)

    def posts_in(
        self,
        pools: PoolSet | QueryBase | Iterable[int | str],
        query: QueryBase | None = None,
        **criteria: Any,
    ) -> PostSet:
        """The posts of some pools, in pool order and then page order.

        ``pools`` is a :class:`PoolSet`, a ``PoolQuery``, or ids and names. A post
        ``query`` or keyword criteria narrow the posts. "The safe pages of these
        pools that score over 100" is one call, and it goes through the ordinary post
        query and its cache.

        The keyword ``criteria`` are post filters, as ``Query`` takes them.
        """
        from ..collect import PoolSet
        from ..registry import POOL

        if getattr(pools, "entity", None) == POOL:
            pools = self.collect_pools(cast(QueryBase, pools))
        if not isinstance(pools, PoolSet):
            ids = self.pools.resolve(
                [pools] if isinstance(pools, (int, str)) else cast("Iterable[int | str]", pools)
            )
            # Kept in the order the caller named them: that is the pool order.
            order = pl.DataFrame(
                {"id": ids, "_order": range(len(ids))},
                schema={"id": pl.UInt32, "_order": pl.UInt32},
            )
            frame = order.join(self.pools.frame, on="id", how="inner").sort("_order")
            pools = PoolSet(df=frame.drop("_order"), workspace=self._workspace)
        return pools.posts(query, **criteria)

    def bridge_hits(self, inner: QueryBase) -> pl.DataFrame:
        """``(pool_id, hits)``: how many of each pool's posts a post query selects.

        The bridge filters compare this against ``present_count``. The inner query
        reads only ``id`` and the columns its own filters need, so it is a narrow
        scan even when it selects a million posts. The counts are kept by the inner
        query's identity, so ``any_post`` and then ``frac_posts`` over the same inner
        query join once.
        """
        from ..collect import lazy_select

        key = inner.identity()
        with self._lock:
            if key in self._bridge_memo:
                self._bridge_memo.move_to_end(key)
                return self._bridge_memo[key]
        ctx = self.context(inner)
        validate(inner, ctx)
        ids = lazy_select(self.scan(), inner, ctx).select(pl.col("id").cast(pl.UInt32)).collect()
        hits = (
            self.pools.members.join(ids, left_on="post_id", right_on="id", how="semi")
            .group_by("pool_id")
            .agg(pl.len().cast(pl.UInt32).alias("hits"))
        )
        with self._lock:
            self._bridge_memo[key] = hits
            while len(self._bridge_memo) > 32:  # a few KB each; bounded anyway
                self._bridge_memo.popitem(last=False)
        return hits
