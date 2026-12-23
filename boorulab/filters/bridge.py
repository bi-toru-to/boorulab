"""The post/pool bridge: filters whose value is a query over the other entity.

    PoolQuery(any_post=Query(require="cat, solo"))       # at least one page matches
    PoolQuery(all_posts=Query(ratings={"safe"}))          # every page matches
    PoolQuery(frac_posts={"query": Query(ratings={"safe"}), "at_least": 0.9})
    Query(in_pool=PoolQuery(categories={"series"}, min_post_count=10))

``any_post`` alone is often too loose -- one stray tag on page 137 of a 200-page comic
pulls in the whole pool -- which is why ``all_posts`` and ``frac_posts`` exist. All
three are one operation with a different comparison: count, per pool, how many of its
member posts the inner query selects, then compare that with how many of its members
exist (``present_count``). The denominator is the posts that exist, not the posts the
pool lists: a page deleted from the site can neither match nor fail to.

**Cost.** The inner query is evaluated reading only the columns its filters need plus
``id`` -- the way ``count`` runs -- so even an inner query selecting a million posts
costs a narrow scan, never the full rows. The count per pool is a semi-join against the
membership table, a few hundred thousand narrow rows. And the per-pool counts are
remembered by the inner query's identity, so ``any_post`` followed by ``frac_posts``
over the same inner query joins once.

**Identity.** A bridge step's cache key is the inner query's
:meth:`~boorulab.options.QueryBase.identity` -- its filters, scoped blocks, shaping,
order and truncation -- so two outer queries share a cached frame exactly when their
inner queries would select the same posts.

**Edges, stated rather than discovered.** A pool with no existing members matches
neither ``all_posts`` nor ``frac_posts``: "every page is safe" is not true of a pool
with no pages, and a vacuous match would put every emptied pool into every such
result. It cannot match ``any_post`` either, having nothing to match with.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Mapping

import polars as pl
from pydantic import BeforeValidator

from ..errors import ConfigError
from ..registry import POOL, POST, FieldSpec, FilterContext, FilterSpec, register_filter
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..workspace import Workspace
    from ..options.query import QueryBase


def _post_query(value: Any) -> dict | None:
    from ..options import as_query_dict

    return as_query_dict(value, POST)


def _pool_query(value: Any) -> dict[str, Any] | None:
    from ..options import as_query_dict

    return as_query_dict(value, POOL)


def _fraction(value: Any) -> dict[str, Any] | None:
    """``{"query": ..., "at_least": 0.9}``, from that, a tuple, or a criteria string.

    Accepted spellings: ``(query, 0.9)``, ``(query, ">=", 0.9)`` -- the plan's form --
    a mapping, or ``"at_least=0.9; ratings=safe"`` on a command line.
    """
    from ..options import as_query_dict, parse_criteria

    if value is None:
        return None
    if isinstance(value, str):
        from ..options.query import split_criteria

        pairs = split_criteria(value)
        marked = [p for p in pairs if p.strip().startswith("at_least")]
        if len(marked) != 1:
            raise ConfigError(msg("frac_posts needs exactly one 'at_least=<0..1>'"))
        rest = ";".join(p for p in pairs if p not in marked)
        value = {
            "query": parse_criteria(rest, POST),
            "at_least": float(marked[0].partition("=")[2]),
        }
    elif isinstance(value, (tuple, list)):
        if len(value) == 3 and value[1] == ">=":
            value = (value[0], value[2])
        if len(value) != 2:
            raise ConfigError(msg("frac_posts takes (query, fraction) or (query, '>=', fraction)"))
        value = {"query": value[0], "at_least": value[1]}
    if not isinstance(value, Mapping) or set(value) != {"query", "at_least"}:
        raise ConfigError(msg("frac_posts takes {{'query': ..., 'at_least': fraction}}"))
    at_least = float(value["at_least"])
    if not 0 < at_least <= 1:
        raise ConfigError(msg("at_least must be in (0, 1], not {at_least}", at_least=at_least))
    return {"query": as_query_dict(value["query"], POST), "at_least": at_least}


PostQueryValue = Annotated[dict[str, Any], BeforeValidator(_post_query)]
PoolQueryValue = Annotated[dict[str, Any], BeforeValidator(_pool_query)]
FractionValue = Annotated[dict[str, Any], BeforeValidator(_fraction)]


def _model(value: Mapping[str, Any], entity: str) -> QueryBase:
    from ..options import query_model

    return query_model(entity).model_validate(dict(value))


def _store(ctx: FilterContext, field: str) -> Workspace:
    if ctx.store is None or not hasattr(ctx.store, "bridge_hits"):
        raise ConfigError(msg("{field} needs a loaded workspace", field=field), field_path=(field,))
    return ctx.store


class _PostsOfPool(FilterSpec):
    """Shared by the three pool-side bridge filters: compare hits with members."""

    entity = POOL
    column = "id"
    honours_missing = False
    bridges_to = POST

    def _query(self, value: Any) -> QueryBase:
        return _model(value, POST)

    def _passes(self, hits: pl.Expr, present: pl.Expr, value: Any) -> pl.Expr:
        raise NotImplementedError

    def normalise(self, value: Any) -> tuple:
        return (self.name, self._query(value).identity())

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        store = _store(ctx, self.name)
        hits = store.bridge_hits(self._query(value))
        frame = (
            store.pools.frame.select("id", "present_count")
            .join(hits, left_on="id", right_on="pool_id", how="left")
            .with_columns(pl.col("hits").fill_null(0))
        )
        keep = frame.filter(self._passes(pl.col("hits"), pl.col("present_count"), value))
        return pl.col("id").is_in(keep["id"].implode())

    def describe(self, value: Any) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self._query(value).filter_values().items())
        return msg("{name}: {inner}", name=self.name, inner=inner or "any post")


@register_filter
class AnyPost(_PostsOfPool):
    """Contains a post matching: pools with at least one post matching this post query, e.g.
    'require=domestic_cat; min_score=100'."""

    name = "any_post"
    cost = 80
    field = FieldSpec(
        examples=("(require=cat)",),
        annotation=PostQueryValue,
        label="Contains a post matching",
        help="Pools with at least one post matching this post query, e.g. "
        "'require=domestic_cat; min_score=100'.",
        widget="query:post",
    )

    def _passes(self, hits: pl.Expr, present: pl.Expr, value: Any) -> pl.Expr:
        return hits >= 1


@register_filter
class AllPosts(_PostsOfPool):
    """Every post matches: pools whose every existing post matches this post query, e.g.
    'ratings=safe'. A pool with no existing posts does not match."""

    name = "all_posts"
    cost = 81
    field = FieldSpec(
        examples=("(ratings=safe)",),
        annotation=PostQueryValue,
        label="Every post matches",
        help="Pools whose every existing post matches this post query, e.g. "
        "'ratings=safe'. A pool with no existing posts does not match.",
        widget="query:post",
    )

    def _passes(self, hits: pl.Expr, present: pl.Expr, value: Any) -> pl.Expr:
        return (present > 0) & (hits == present)


@register_filter
class FracPosts(_PostsOfPool):
    """At least this share of posts matches: pools where at least a fraction of the existing posts
    match, e.g. 'at_least=0.9; ratings=safe'."""

    name = "frac_posts"
    cost = 82
    field = FieldSpec(
        annotation=FractionValue,
        label="At least this share of posts matches",
        help="Pools where at least a fraction of the existing posts match, e.g. "
        "'at_least=0.9; ratings=safe'.",
        widget="query:post-fraction",
        examples=("(at_least=0.9; ratings=safe)",),
    )

    def _query(self, value: Any) -> QueryBase:
        return _model(value["query"], POST)

    def normalise(self, value: Any) -> tuple:
        return (self.name, self._query(value).identity(), float(value["at_least"]))

    def _passes(self, hits: pl.Expr, present: pl.Expr, value: Any) -> pl.Expr:
        # Integer comparison, so 0.9 of 10 is exactly 9 and float rounding cannot
        # drop a pool sitting on the boundary.
        need = (present.cast(pl.Float64) * value["at_least"] - 1e-9).ceil()
        return (present > 0) & (hits.cast(pl.Float64) >= need)

    def describe(self, value: Any) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self._query(value).filter_values().items())
        return msg(
            "frac_posts >= {value:g}: {inner}", value=value["at_least"], inner=inner or "any post"
        )


@register_filter
class InPool(FilterSpec):
    """Posts in any pool matching a pool query -- the reverse direction.

    With ``sort_by="pool_order"`` the posts come pool by pool, in the pool query's own
    order, each in page order.
    """

    entity = POST
    name = "in_pool"
    column = "id"
    cost = 13
    honours_missing = False
    bridges_to = POOL
    field = FieldSpec(
        annotation=PoolQueryValue,
        label="In a pool matching",
        help="Posts in any pool matching this pool query, e.g. "
        "'categories=series; min_post_count=10'.",
        widget="query:pool",
    )

    def normalise(self, value: Any) -> tuple:
        return ("in_pool", _model(value, POOL).identity())

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        store = _store(ctx, self.name)
        pool_ids = store.collect_pools(_model(value, POOL)).ids()
        return pl.col("id").is_in(store.pools.member_ids(pool_ids).implode())

    def describe(self, value: Any) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in _model(value, POOL).filter_values().items())
        return msg("in a pool with {inner}", inner=inner or "any criteria")


__all__ = ["AnyPost", "AllPosts", "FracPosts", "InPool"]
