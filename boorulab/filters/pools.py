"""Pool filters: one that selects posts by pool, and the filters over pools themselves.

``pools`` is a *post* filter -- "the posts of these pools" -- and is what downloads a
series. Everything else here is registered against the ``pool`` entity, so the same
machinery that builds ``Query`` builds ``PoolQuery`` from it: keywords, JSON Schema,
CLI flags and ``explain`` rows come for free. That is the extensibility claim of the
registry being tested -- a second entity needed no change to the engine.

The pool filters run over the pool table joined to its statistics (``PoolIndex.frame``),
a few tens of thousands of rows, so none of them needs to be clever.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Sequence

import polars as pl

from ..errors import ConfigError
from ..registry import POOL, POST, FieldSpec, FilterContext, FilterSpec, register_filter
from .media import rating_codes
from .scalar import _as_datetime
from ..i18n import msg, msgn

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.pools import PoolIndex


def glob_regex(pattern: str) -> str:
    """``*`` and ``?`` as a case-insensitive, anchored regex.

    Not ``fnmatch.translate``: on Python 3.14 it emits an atomic group, ``(?>...)``,
    which polars' regex engine rejects -- so every glob query failed.
    """
    body = "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern)
    return f"(?is)^{body}$"


def _index(ctx: FilterContext, field: str) -> PoolIndex:
    if ctx.pools is None:
        raise ConfigError(
            msg("pool filters need a workspace with the pools database"), field_path=(field,)
        )
    return ctx.pools


# --------------------------------------------------------------- post -> pool


@register_filter
class InPools(FilterSpec):
    """The posts of these pools, by name or id.

    Pair with ``sort_by="pool_order"`` to get them in page order, and with the
    ``{pool_position}`` and ``{pool}`` attributes to name files and folders by it.
    """

    monotone = "superset"
    entity = POST
    name = "pools"
    column = "id"
    # After the score filters, which skip whole parquet files by their statistics; a
    # membership test on id prunes nothing, since a pool's posts span every score band.
    cost = 12
    honours_missing = False
    field = FieldSpec(
        # Names or ids, or groups of them (term_groups): a post in some pool of every
        # group -- pool:a,b is either pool, pool:a pool:b both.
        annotation=tuple[int | str | tuple[int | str, ...], ...],
        label="Pools",
        help="Only posts in these pools, by name or id: a post in any of them. Names "
        "ignore case, and a space may stand for an underscore.",
        widget="pool-picker",
    )

    def normalise(self, value: Any) -> tuple[str, tuple]:
        from .._registry import term_groups

        # Identity is the set of pools, whatever order or spelling named them. The
        # order matters for sort_by="pool_order", but that is applied after the cache.
        return (
            "pools",
            tuple(
                sorted(tuple(sorted(_pool_key(v) for v in group)) for group in term_groups(value))
            ),
        )

    def expr(self, value: Sequence[Any], ctx: FilterContext) -> pl.Expr:
        from .._registry import term_groups

        index = _index(ctx, self.name)
        every = pl.lit(True)
        for group in term_groups(value):
            every = every & pl.col("id").is_in(index.member_ids(index.resolve(group)).implode())
        return every

    def describe(self, value: Any) -> str:
        from .._registry import describe_groups, term_groups

        groups = term_groups(value)
        if len(groups) == 1:
            return msgn(
                "in pool {pools}",
                "in pools {pools}",
                len(groups[0]),
                pools=", ".join(map(str, groups[0])),
            )
        return describe_groups(msg("in pools"), groups)


@register_filter
class NotInPools(FilterSpec):
    """Leave out the posts of these pools, by name or id: a post in any of them."""

    entity = POST
    name = "not_in_pools"
    column = "id"
    cost = 14
    honours_missing = False
    field = FieldSpec(
        annotation=tuple,
        label="Leave out these pools",
        help="Posts in any of these pools, by name or id, are left out.",
        widget="pool-picker",
    )

    def normalise(self, value: Any) -> tuple[str, tuple]:
        return ("not_in_pools", tuple(sorted(_pool_key(v) for v in value)))

    def expr(self, value: Sequence[Any], ctx: FilterContext) -> pl.Expr:
        index = _index(ctx, self.name)
        return ~pl.col("id").is_in(index.member_ids(index.resolve(value)).implode())

    def describe(self, value: Any) -> str:
        return msgn(
            "not in pool {pools}",
            "not in pools {pools}",
            len(value),
            pools=", ".join(map(str, value)),
        )


def _pool_key(value: Any) -> str:
    """A pool as a cache key: the same pool however its name is spelt."""
    return str(value).strip().lower().replace(" ", "_")


# ------------------------------------------------------------- pool filters


def _pool(cls: Any) -> Any:
    """Register a filter against the pool entity."""
    cls.entity = POOL
    cls.honours_missing = getattr(cls, "honours_missing", True)
    return register_filter(cls)


@_pool
class Name(FilterSpec):
    """Every word must start a word of the name, in any order: "fun circle" finds
    ``My_Pool_by_Tom/Fun_Circle``."""

    name = "name"
    column = "name_words"
    cost = 30
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="Name contains the words",
        help="Words from the pool's name, in any order.",
        widget="search",
        examples=("cat comic",),
    )

    def expr(self, value: str, ctx: FilterContext) -> pl.Expr:
        words = [w for w in re.split(r"[^\w]+", value.lower()) if w]
        hit = pl.lit(True)
        for word in words:
            hit = hit & pl.col("name_words").str.contains(r"(?:^| )" + re.escape(word))
        return hit


@_pool
class NameMatches(FilterSpec):
    """Name matches: a glob over the exact name, ignoring case: '*_by_tom*'."""

    name = "name_matches"
    column = "name"
    cost = 31
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="Name matches",
        help="A glob over the exact name, ignoring case, e.g. '*_by_tom*'.",
        examples=("*_by_tom*",),
    )

    def expr(self, value: str, ctx: FilterContext) -> pl.Expr:
        return pl.col("name").str.contains(glob_regex(value))


@_pool
class DescriptionContains(FilterSpec):
    """Description contains: text in the pool's description, ignoring case."""

    name = "description_contains"
    column = "description"
    cost = 60
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="Description contains",
        help="Text in the pool's description, ignoring case.",
        examples=("comic",),
    )

    def expr(self, value: str, ctx: FilterContext) -> pl.Expr:
        return pl.col("description").str.to_lowercase().str.contains(value.lower(), literal=True)


@_pool
class Categories(FilterSpec):
    """Category: series (ordered, like a comic) or collection."""

    monotone = "superset"
    name = "categories"
    column = "category"
    cost = 10
    field = FieldSpec(
        annotation=frozenset,
        label="Category",
        help="What kind of pool: a series is ordered, like a comic, and a collection is not.",
        widget="multiselect",
        examples=(("series",),),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("category").is_in(sorted(value))


@_pool
class IsActive(FilterSpec):
    """Still being added to: True for pools marked active, False for finished ones."""

    name = "is_active"
    column = "is_active"
    cost = 11
    field = FieldSpec(
        annotation=bool,
        label="Still being added to",
        help="Whether the site still marks the pool active. A finished pool is not.",
        widget="tristate",
        examples=("true",),
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        return pl.col("is_active") == value


@_pool
class CreatorIds(FilterSpec):
    """Created by user ids: pools made by these site users, by their numeric ids."""

    monotone = "superset"
    name = "creator_ids"
    column = "creator_id"
    cost = 12
    field = FieldSpec(
        annotation=tuple,
        label="Created by user ids",
        help="Pools made by these site users, by their numeric ids.",
        examples=("1234",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("creator_id").is_in([int(v) for v in value])


def _count_filter(name: str, op: str, cost: int, label: str, example: str) -> None:
    attrs = {
        "name": name,
        "column": "present_count",
        "cost": cost,
        "monotone": "min" if op == ">=" else "max",
        "field": FieldSpec(
            annotation=int,
            ge=0,
            label=label,
            widget="number",
            examples=(example,),
            help="Counts the member posts that exist in the database. "
            "Deleted pages are not counted.",
        ),
        "expr": (lambda self, v, ctx: pl.col("present_count") >= v)
        if op == ">="
        else (lambda self, v, ctx: pl.col("present_count") <= v),
    }
    _pool(type(name.title().replace("_", ""), (FilterSpec,), attrs))


_count_filter("min_post_count", ">=", 20, "At least this many posts", "10")
_count_filter("max_post_count", "<=", 21, "At most this many posts", "50")


@_pool
class MinMedianScore(FilterSpec):
    """Median score at least: the middle score of the pool's posts: one popular page does not lift a
    pool, as it would a mean."""

    monotone = "min"
    name = "min_median_score"
    column = "median_score"
    cost = 22
    field = FieldSpec(
        annotation=float,
        label="Median score at least",
        widget="number",
        help="The middle score of the pool's posts: one popular page does "
        "not lift a pool, as it would a mean.",
        examples=("20",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("median_score") >= value


@_pool
class MaxMedianScore(FilterSpec):
    """Median score at most: the other end of a range: with min_median_score, a band."""

    monotone = "max"
    name = "max_median_score"
    column = "median_score"
    cost = 22
    field = FieldSpec(
        annotation=float,
        label="Median score at most",
        widget="number",
        help="The other end of a range: with min_median_score, a band.",
        examples=("100",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("median_score") <= value


@_pool
class CreatedAfter(FilterSpec):
    """Pool created after: YYYY, YYYY-MM or YYYY-MM-DD."""

    monotone = "min"
    name = "created_after"
    column = "created_at"
    cost = 23
    field = FieldSpec(
        annotation=str,
        label="Pool created after",
        help="YYYY, YYYY-MM or YYYY-MM-DD.",
        widget="date",
        examples=("2020",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("created_at") >= _as_datetime(value, end=False)


@_pool
class CreatedBefore(FilterSpec):
    """Pool created before: YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period."""

    monotone = "max"
    name = "created_before"
    column = "created_at"
    cost = 24
    field = FieldSpec(
        annotation=str,
        label="Pool created before",
        help="YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period.",
        widget="date",
        examples=("2021-06",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("created_at") <= _as_datetime(value, end=True)


@_pool
class DominantRating(FilterSpec):
    """Mostly rated: the commonest rating among the pool's posts, by the site's names or codes
    ('safe' or 's')."""

    monotone = "superset"
    name = "dominant_rating"
    column = "dominant_rating"
    cost = 25
    field = FieldSpec(
        annotation=frozenset,
        label="Mostly rated",
        help="The commonest rating among the pool's posts, by the site's names or codes.",
        widget="multiselect",
        examples=("safe",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        codes = rating_codes(value, ctx, field_path=("dominant_rating",))
        return pl.col("dominant_rating").is_in(codes)


@_pool
class DominantMedia(FilterSpec):
    """Mostly: image, animation, video, flash."""

    monotone = "superset"
    name = "dominant_media"
    column = "dominant_media"
    cost = 26
    field = FieldSpec(
        annotation=frozenset,
        label="Mostly",
        help="The commonest kind of media among the pool's posts.",
        widget="multiselect",
        examples=("image",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return pl.col("dominant_media").is_in(sorted(value))


def _tag_ids(value: Any, ctx: FilterContext, field: str) -> list[list[int]]:
    """Each named term resolved to the ids it covers (a wildcard may cover several)."""
    if ctx.vocab is None:
        raise ConfigError(msg("tag filters need the tag vocabulary"), field_path=(field,))
    terms = [value] if isinstance(value, str) else list(value)
    terms = [t.strip() for term in terms for t in str(term).split(",") if t.strip()]
    out = []
    for term in terms:
        ids = ctx.vocab.resolve(term)
        if not ids:
            from .tags import unknown_tag

            raise unknown_tag(term, ctx.vocab, field)
        out.append(list(ids))
    return out


@_pool
class AnyTopTag(FilterSpec):
    """Cheap topic search: pools where any of these is among the 20 commonest tags."""

    name = "any_top_tag"
    column = "top_tags"
    cost = 40
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="About any of",
        help="Tags, comma-separated. Matches pools where one of them is "
        "among their 20 commonest, which is what a pool is about, not "
        "a tag that appears on one page.",
        examples=("cat",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        ids = [i for group in _tag_ids(value, ctx, self.name) for i in group]
        return (
            pl.col("top_tags")
            .list.set_intersection(pl.lit(ids, dtype=pl.List(pl.UInt32)))
            .list.len()
            > 0
        )


@_pool
class AllTopTags(FilterSpec):
    """About all of: tags, comma-separated. Every one must be among the pool's 20 commonest."""

    name = "all_top_tags"
    column = "top_tags"
    cost = 41
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="About all of",
        help="Tags, comma-separated. Every one must be among the pool's 20 commonest.",
        examples=("cat, forest",),
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        hit = pl.lit(True)
        for group in _tag_ids(value, ctx, self.name):
            hit = hit & (
                pl.col("top_tags")
                .list.set_intersection(pl.lit(group, dtype=pl.List(pl.UInt32)))
                .list.len()
                > 0
            )
        return hit


__all__ = ["InPools"]
