"""Ops that choose a post's tags: by category, by name or pattern, by how common they
are, and how many; renaming and moving between categories.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal
import polars as pl
from pydantic import Field, field_validator
from .opbase import TagOp, _as_named, _category_codes, register_op, tag_matches

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from .opbase import _Context


@register_op
class Categories(TagOp):
    """Keep only these categories, in this order.

    Both a filter and an ordering; ``reorder=False`` keeps the filter only. No
    names means the site's own order (:attr:`boorulab.sites.Site.tag_order`), so the
    default pipeline suits any site; ``topical=True`` then leaves out what describes the
    file rather than its subject -- the site's non-topical categories
    (:attr:`boorulab.sites.Site.non_topical`: on e621 ``meta`` and ``invalid``) and the
    labels its tag attributes skip as naming nobody (``conditional_dnp``,
    ``sound_warning``...) -- what a prompt or a caption wants.
    """

    op: Literal["categories"] = "categories"
    label: ClassVar[str] = "Keep categories"
    names: tuple[str, ...] = Field(
        default=(),
        title="Categories",
        description="The categories kept, in this order. None means the site's own.",
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    )
    reorder: bool = Field(
        default=True,
        description="Group the tags by category, in the order above. When off, only the filter applies.",
    )
    topical: bool = Field(
        default=False, description="Leave out what describes the file rather than its subject."
    )

    @field_validator("names")
    @classmethod
    def _distinct(cls, value: Any) -> Any:
        repeated = sorted({n for n in value if value.count(n) > 1})
        if repeated:
            raise ValueError(f"categories listed twice: {repeated}")
        return value

    def check(self, site: Site, field_path: tuple[str | int, ...] = ()) -> None:
        for index, name in enumerate(self.names):
            site.category_code(name, field_path=(*field_path, "names", index))

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        names = self.names or ctx.site.default_tag_order()
        if self.topical:
            names = [n for n in names if n not in ctx.site.non_topical]
        codes = _category_codes(ctx.site, names)
        rank = pl.col("category").replace_strict(
            {c: i for i, c in enumerate(codes)}, default=len(codes), return_dtype=pl.Int16
        )
        keep = pl.col("category").is_in(codes)
        if self.topical:
            labels = sorted({name for a in ctx.site.tag_attributes for name in a.skip})
            if labels:
                keep = keep & ~pl.col("name").is_in(labels)
        return table.with_columns(
            pl.col("keep") & keep,
            (rank if self.reorder else pl.lit(0, dtype=pl.Int16)).alias("rank"),
        )


@register_op
class Drop(TagOp):
    """Drop these tags. ``*`` is a wildcard: ``drop("*_(artwork)")``.

    Matched against the tag's own name, before any rename -- so a rename cannot
    rescue a dropped tag.
    """

    op: Literal["drop"] = "drop"
    label: ClassVar[str] = "Drop tags"
    names: tuple[str, ...] = Field(
        description="The tags dropped, by name, where * matches any run of characters."
    )
    wildcards: bool = Field(
        default=True, description="Read * as a wildcard. When off, * is read as itself."
    )

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        hit = tag_matches(self.names, wildcards=self.wildcards)
        return table.with_columns(pl.col("keep") & ~hit)


@register_op
class MinGlobalCount(TagOp):
    """Drop tags used on fewer than ``count`` posts site-wide, which are usually noise and typos.

    ``exempt`` names, and tags in ``exempt_categories``, are kept whatever their
    count. With ``count=1`` it drops tags the export says no post uses.
    """

    op: Literal["min_global_count"] = "min_global_count"
    label: ClassVar[str] = "Drop rare tags"
    count: int = Field(ge=0, description="Posts a tag must be on, site-wide, to stay.")
    exempt: tuple[str, ...] = Field(default=(), description="Tags kept whatever their count.")
    exempt_categories: tuple[str, ...] = Field(
        default=(),
        description="Categories kept whatever their count.",
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    )

    def check(self, site: Site, field_path: tuple[str | int, ...] = ()) -> None:
        for index, name in enumerate(self.exempt_categories):
            site.category_code(name, field_path=(*field_path, "exempt_categories", index))

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        ok = (pl.col("global_count") >= self.count) | tag_matches(self.exempt, wildcards=False)
        if self.exempt_categories:
            ok = ok | pl.col("category").is_in(_category_codes(ctx.site, self.exempt_categories))
        return table.with_columns(pl.col("keep") & ok)


@register_op
class SetCategory(TagOp):
    """Treat these tags as belonging to another category: that category's place, text
    and filter then apply to them."""

    op: Literal["set_category"] = "set_category"
    label: ClassVar[str] = "Change a category"
    first: ClassVar[bool] = True
    names: tuple[str, ...] = Field(description="The tags moved, by name.")
    category: str = Field(
        title="New category",
        description="The category they are treated as.",
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    )

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        code = _category_codes(ctx.site, [self.category])[0]
        return table.with_columns(
            pl.when(tag_matches(self.names, wildcards=False))
            .then(pl.lit(code, dtype=pl.Int16))
            .otherwise(pl.col("category"))
            .alias("category")
        )


@register_op
class Rename(TagOp):
    """Write a tag under another name. The renamed tag keeps its own category."""

    op: Literal["rename"] = "rename"
    label: ClassVar[str] = "Rename tags"
    first: ClassVar[bool] = True
    mapping: dict[str, str] = Field(
        description="Each tag and the name it is written as, e.g. red_car=car."
    )

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        if not self.mapping:
            return table
        # A name given as the site spells it wins over another's other spelling.
        names = {s: new for old, new in self.mapping.items() for s in _as_named(old)}
        names.update(self.mapping)
        return table.with_columns(
            pl.when(pl.col("name").is_in(list(names)))
            .then(pl.col("name").replace_strict(names, default=None))
            .otherwise(pl.col("text"))
            .alias("text")
        )


@register_op
class DropWhere(TagOp):
    """Drop the tags for which a polars expression is true. Code only."""

    op: Literal["drop_where"] = "drop_where"
    label: ClassVar[str] = "Drop where"
    expr: Any
    callback: ClassVar[bool] = True

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return table.with_columns(pl.col("keep") & ~self.expr.fill_null(False))


@register_op
class Dedupe(TagOp):
    """Write each tag once per file. Two tags renamed to the same text are one tag."""

    op: Literal["dedupe"] = "dedupe"
    label: ClassVar[str] = "Each tag once"
    tier: ClassVar[str] = "post"

    def post(self, elements: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return elements.unique(subset=["id", "text"], keep="first", maintain_order=True)


@register_op
class Limit(TagOp):
    """At most ``n`` of the post's own tags. Added tags are not counted or cut."""

    op: Literal["limit"] = "limit"
    label: ClassVar[str] = "Limit the count"
    n: int = Field(ge=0, description="How many of the post's own tags are written.")
    tier: ClassVar[str] = "post"

    def post(self, elements: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        nth = pl.int_range(pl.len()).over("id", "slot")
        return elements.filter((pl.col("slot") != 1) | (nth < self.n))


@register_op
class Shuffle(TagOp):
    """Shuffle each post's list, keeping the first ``keep_first`` in place.

    Deterministic per (seed, post, tag), so it does not depend on chunking or on which
    selection the post arrived in, and a re-run rewrites nothing.
    """

    op: Literal["shuffle"] = "shuffle"
    label: ClassVar[str] = "Shuffle"
    seed: int = Field(default=0, description="The same seed gives the same order.")
    keep_first: int = Field(default=0, ge=0, description="Tags at the front left in place.")
    tier: ClassVar[str] = "post"

    def post(self, elements: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        idx = pl.int_range(pl.len(), dtype=pl.UInt64).over("id")
        pinned = idx < self.keep_first
        key = pl.when(pinned).then(idx).otherwise(pl.struct("id", "text").hash(self.seed))
        return (
            elements.with_columns(pinned.alias("_pin"), key.alias("_key"))
            .sort(["id", "_pin", "_key"], descending=[False, True, False])
            .drop("_pin", "_key")
        )
