"""Turning a query into polars expressions.

A :class:`~boorulab.registry.FilterStep` knows the bare comparison it wants; everything
around it -- what happens to rows whose value is unknown, and to rows the filter does
not apply to -- is applied here, uniformly, so no individual filter has to remember it
and every future filter inherits it for free.
"""

from __future__ import annotations

import dataclasses
import secrets
from typing import TYPE_CHECKING, Iterable

import polars as pl

from .errors import ConfigError, message_arg
from .options import QueryBase
from .registry import (
    POOL,
    POST,
    FilterContext,
    FilterStep,
    apply_media_scope,
    apply_missing_policy,
    steps_for,
)
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import Workspace


def step_expr(step: FilterStep, ctx: FilterContext) -> pl.Expr:
    """The full predicate for one bound filter.

    Wrapping order matters. The null policy goes on first, so "unknown counts as a
    match" applies within the rows the filter governs; media scoping goes on outside,
    so rows the filter has nothing to say about pass through untouched. A
    ``min_duration`` of 5 therefore keeps every image, keeps a video whose duration is
    unrecorded, and drops only a video known to be shorter.
    """
    if step.deps:
        # Scoped to this step: the context is shared across a whole query, and the
        # dependency values belong to one filter's expression only.
        ctx = dataclasses.replace(ctx, values=dict(step.deps))
    expr = step.spec.expr(step.value, ctx)
    if step.spec.honours_missing:
        expr = apply_missing_policy(expr, step.spec.column, step.on_missing)
    return apply_media_scope(expr, step.spec.media, step.spec.out_of_scope)


def scoped_expr(condition: dict, overrides: dict, entity: str, ctx: FilterContext) -> pl.Expr:
    """Compile a ``.when(...)`` block into ``~cond | (cond & overrides)``.

    Rows outside the condition are untouched, which is what makes per-media thresholds
    on a shared column expressible: two blocks over ``min_area`` say different things
    about images and videos without either one excluding the other's rows.
    """
    cond = _all_of(steps_for(entity, condition, "keep"), ctx)
    over = _all_of(steps_for(entity, overrides, "keep"), ctx)
    if cond is None:
        return over if over is not None else pl.lit(True)
    if over is None:
        return pl.lit(True)
    return ~cond | (cond & over)


def _all_of(steps: Iterable[FilterStep], ctx: FilterContext) -> pl.Expr | None:
    expr: pl.Expr | None = None
    for step in steps:
        term = step_expr(step, ctx)
        expr = term if expr is None else (expr & term)
    return expr


def apply_steps(
    frame: pl.LazyFrame, steps: Iterable[FilterStep], ctx: FilterContext
) -> pl.LazyFrame:
    """Apply steps as separate filters rather than one conjunction.

    Separate ``filter`` calls let polars drop rows as it goes and keep its own
    statistics, and they keep the shape of the plan readable in ``explain``. The
    optimiser recombines them where that is better.
    """
    for step in steps:
        frame = frame.filter(step_expr(step, ctx))
    return frame


def apply_scoped(frame: pl.LazyFrame, query: QueryBase, ctx: FilterContext) -> pl.LazyFrame:
    for block in query.scoped:
        frame = frame.filter(scoped_expr(block.condition, block.overrides, query.entity, ctx))
    return frame


#: Which column each sort key reads, and whether it descends.
SORT_KEYS: dict[str, tuple[str, bool]] = {
    "score_desc": ("score", True),
    "score_asc": ("score", False),
    "fav_count_desc": ("fav_count", True),
    "fav_count_asc": ("fav_count", False),
    "date_desc": ("created_at", True),
    "date_asc": ("created_at", False),
    "id_desc": ("id", True),
    "id_asc": ("id", False),
}


POOL_SORT_KEYS: dict[str, tuple[str, bool]] = {
    "post_count_desc": ("present_count", True),
    "post_count_asc": ("present_count", False),
    "median_score_desc": ("median_score", True),
    "median_score_asc": ("median_score", False),
    "date_desc": ("created_at", True),
    "date_asc": ("created_at", False),
    "id_desc": ("id", True),
    "id_asc": ("id", False),
    "name_asc": ("name", False),
}


def attach_pool_positions(
    frame: pl.LazyFrame, query: QueryBase, ctx: FilterContext
) -> pl.LazyFrame:
    """Give posts selected through ``pools=`` their pool and page number.

    Adds ``pool_id``, ``pool`` (its name), ``pool_rank`` (which of the named pools,
    in the order given) and ``pool_position`` (the page, from 1). That is what
    ``sort_by="pool_order"`` sorts on and what the ``{pool}`` and ``{pool_position}``
    attributes read. Applied after the filter cache, so cached frames stay plain post
    rows and a query naming the pools in another order still reuses them.
    """
    if query.entity != POST or ctx.pools is None:
        return frame
    values = query.filter_values()
    if values.get("pools"):
        from ._registry import term_groups

        # Every pool named, in the order given: a post in two takes the first.
        named = dict.fromkeys(v for group in term_groups(values["pools"]) for v in group)
        pool_ids = ctx.pools.resolve(named)
    elif values.get("in_pool") and ctx.store is not None:
        # Posts chosen by a pool query come pool by pool in that query's own order.
        from .options import query_model
        from .registry import POOL as _POOL

        pool_ids = ctx.store.collect_pools(
            query_model(_POOL).model_validate(values["in_pool"])
        ).ids()
    else:
        return frame
    positions = ctx.pools.positions(pool_ids)
    return frame.join(positions.lazy(), on="id", how="left", maintain_order="left")


def apply_shape(frame: pl.LazyFrame, query: QueryBase, ctx: FilterContext) -> pl.LazyFrame:
    """Run the shaping operations, in the order the caller wrote them.

    Between filtering and ordering, and never inside the cache. Before filtering, a
    percentile would be computed over a population nobody asked about; after ``top_n``,
    a per-group cap would apply to an already-truncated set and mean nothing.

    The order is the caller's because these do not commute: capping then taking the
    best 5% is a different question from taking the best 5% then capping.
    """
    from .shaping import SHAPERS

    for op in query.shape:
        frame = SHAPERS.get(op.op).apply(frame, op, ctx)
    return frame


def with_seed(query: QueryBase) -> QueryBase:
    """``query`` with a seed if it orders at random without one: drawn here, where the
    caller can keep it, so the same order can be had again."""
    if query.sort_by == "random" and query.seed is None:
        return query.model_copy(update={"seed": secrets.randbits(63)})
    return query


def apply_order(frame: pl.LazyFrame, query: QueryBase) -> pl.LazyFrame:
    """Sort and truncate.

    ``date_asc`` and ``id_asc`` are sorted properly here, never assumed from the file's
    order: the parquet is written in score order, so ``head(n)`` without a sort would
    return silently wrong answers.
    """
    if query.sort_by == "pool_order":
        if "pool_position" not in frame.collect_schema().names():
            raise ConfigError(
                msg(
                    "sort_by='pool_order' needs posts selected through a pool; add pools=[...] to the query"
                ),
                field_path=("sort_by",),
                input_value="pool_order",
            )
        frame = frame.sort(["pool_rank", "pool_position"], nulls_last=True)
        return frame.head(query.top_n) if query.top_n else frame
    if query.sort_by == "random":
        # A sort on a seeded hash of the id: the same shuffle a sample gives, but lazy
        # -- no matching row is collected to be sampled -- and the same order for the
        # same seed on every run and every polars version.
        seed = query.seed if query.seed is not None else secrets.randbits(63)
        frame = frame.sort(shuffle_key(pl.col("id"), seed))
    elif query.sort_by:
        keys = POOL_SORT_KEYS if query.entity == POOL else SORT_KEYS
        column, descending = keys[query.sort_by]
        # The id breaks ties, so equal scores come in the same order every time --
        # which is what lets a page of results follow the one before it.
        by = [column] if column == "id" else [column, "id"]
        frame = frame.sort(by, descending=descending, nulls_last=True)
    if query.top_n:
        frame = frame.head(query.top_n)
    return frame


#: The splitmix64 finaliser's constants: a fixed, well-mixed permutation of 64-bit
#: integers, written out rather than taken from polars' ``hash``, whose values may change
#: between polars versions -- a seeded selection must not.
_MIX = (0x9E3779B97F4A7C15, 0xBF58476D1CE4E5B9, 0x94D049BB133111EB)
_U64 = (1 << 64) - 1


def shuffle_key(ids: pl.Expr, seed: int) -> pl.Expr:
    """A pseudo-random UInt64 per id, the same for the same seed everywhere.

    Sorting on it shuffles; ``key % k == 0`` keeps about one id in ``k``. splitmix64 in
    wrapping integer arithmetic, which polars computes exactly, eagerly or lazily: the
    key of id ``n`` is the generator's ``n + 1``-th output from the state ``seed``. The
    id steps the state by the generator's own odd constant, not by one: stepped by one,
    seed ``s + 1`` gave every id the key seed ``s`` gave the next id, so each shuffle was
    its neighbour's moved along by a post.
    """
    x = (ids.cast(pl.UInt64) + pl.lit(1, dtype=pl.UInt64)) * pl.lit(
        _MIX[0], dtype=pl.UInt64
    ) + pl.lit(seed & _U64, dtype=pl.UInt64)
    x = x.xor(x // (1 << 30)) * pl.lit(_MIX[1], dtype=pl.UInt64)
    x = x.xor(x // (1 << 27)) * pl.lit(_MIX[2], dtype=pl.UInt64)
    return x.xor(x // (1 << 31))


def context(workspace: Workspace, query: QueryBase | None = None) -> FilterContext:
    """Build the context a filter needs beyond its own value."""
    return FilterContext(
        vocab=workspace.vocab,
        pools=getattr(workspace, "pools", None),
        store=workspace,
        on_missing=getattr(query, "on_missing", "keep") if query else "keep",
        site=getattr(workspace, "site", None),
    )


def validate(query: QueryBase, ctx: FilterContext) -> None:
    """Raise before any filtering runs if a query cannot mean anything.

    An unknown tag or a wildcard matching nothing is a mistake worth reporting up
    front, with the offending term named, rather than silently returning zero rows.
    """
    for step in query.steps():
        step_expr(step, ctx)
    for block in query.scoped:
        scoped_expr(block.condition, block.overrides, query.entity, ctx)
    # Groupings name the site's tag categories ("species" is e621's), so a shaping op
    # is checked against the site here rather than when its batch is collected -- in a
    # run, that would be after the batches before it had downloaded.
    from .shaping import SHAPERS, find_grouping

    for index, op in enumerate(query.shape):
        try:
            SHAPERS.get(op.op).check(op, ctx)
        except ConfigError as exc:
            raise ConfigError(
                message_arg(exc),
                field_path=("shape", index, *exc.field_path),
                input_value=getattr(exc, "input_value", None),
            ) from None
        for field_name in ("group", "within"):
            name = getattr(op, field_name, None)
            if name:
                try:
                    find_grouping(name, ctx.site)
                except ConfigError as exc:
                    raise ConfigError(
                        message_arg(exc), field_path=("shape", index, field_name), input_value=name
                    ) from None
