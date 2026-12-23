"""Ops that rewrite a tag's text: spaces for underscores, parentheses, qualifiers,
prefixes and suffixes, escaping for a prompt syntax, the rating as a tag, and any
mapping of text or tag.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Literal
import polars as pl
from pydantic import Field
from ..schema import RATING_CATEGORY
from .opbase import ALL_RATINGS, Category, TagOp, _retext, register_op

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from .opbase import _Context


#: The faces whose underscore is the mouth, though letters or digits make the eyes;
#: any other face is one by having neither (``^_^``, ``>_<``).
_FACES = ("(o)_(o)", "<o>_<o>", "0_0", "3_3", "6_9", ">_o", "o_o", "u_u", "x_x")
_FACE = r"^[^\p{L}\p{N}\s_]+_[^\p{L}\p{N}\s_]+$"


class _Spelling(TagOp):
    """An op that changes only how a tag is spelled, so it can spell a tag's name
    inside an added tag (``by {artist}``) as it does the tag itself."""

    category: Category = None

    def spelled(self, text: pl.Expr) -> pl.Expr:
        """``text``, an expression of tag names, as this op writes them."""
        raise NotImplementedError

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return _retext(table, self.spelled(pl.col("text")), self.category, ctx)


@register_op
class UnderscoresToSpaces(_Spelling):
    """``red_car`` becomes ``red car``, per tag. The separator is never touched, nor a
    face such as ``^_^``."""

    op: Literal["underscores_to_spaces"] = "underscores_to_spaces"
    label: ClassVar[str] = "Underscores to spaces"

    def spelled(self, text: pl.Expr) -> pl.Expr:
        face = text.is_in(_FACES) | text.str.contains(_FACE)
        return pl.when(face).then(text).otherwise(text.str.replace_all("_", " ", literal=True))


@register_op
class StripParentheses(_Spelling):
    """Remove the characters ``(`` and ``)``: ``3d_(artwork)`` becomes ``3d_artwork``."""

    op: Literal["strip_parentheses"] = "strip_parentheses"
    label: ClassVar[str] = "Remove parentheses"

    def spelled(self, text: pl.Expr) -> pl.Expr:
        return text.str.replace_all(r"[()]", "")


@register_op
class DropQualifier(_Spelling):
    """Remove a trailing disambiguator: ``3d_(artwork)`` becomes ``3d``.

    :class:`StripParentheses` deletes only the two characters.
    """

    op: Literal["drop_qualifier"] = "drop_qualifier"
    label: ClassVar[str] = "Drop qualifiers"

    def spelled(self, text: pl.Expr) -> pl.Expr:
        return text.str.replace(r"[_ ]*\([^()]*\)$", "")


@register_op
class Prefix(TagOp):
    """Put ``text`` before every tag, or every tag in ``category``: ``prefix("@", "artist")``.

    The site's labels that name nobody -- e621 files ``conditional_dnp`` among its
    artists -- are left as they are, so ``prefix("by ", "artist")`` never writes "by
    conditional dnp"; ``labels=True`` prefixes them too.
    """

    op: Literal["prefix"] = "prefix"
    label: ClassVar[str] = "Text before each tag"
    text: str = Field(description="Written before each tag, e.g. 'by ' or '@'.")
    category: Category = None
    labels: bool = Field(
        default=False,
        description="Prefix the site's labels that name nobody too (e.g. conditional_dnp).",
    )

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        prefixed = _retext(table, pl.lit(self.text) + pl.col("text"), self.category, ctx)
        skip = sorted({name for a in ctx.site.tag_attributes for name in a.skip})
        if self.labels or not skip:
            return prefixed
        return prefixed.with_columns(
            pl.when(pl.col("name").is_in(skip))
            .then(table["text"])
            .otherwise(pl.col("text"))
            .alias("text")
        )


@register_op
class Suffix(TagOp):
    """Put ``text`` after every tag, or every tag in ``category``: ``suffix("_tag")``."""

    op: Literal["suffix"] = "suffix"
    label: ClassVar[str] = "Text after each tag"
    text: str = Field(description="Written after each tag.")
    category: Category = None

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return _retext(table, pl.col("text") + pl.lit(self.text), self.category, ctx)


#: The characters a tag must escape to be read as text, by prompt syntax.
#:
#: * ``comfyui`` -- ComfyUI's own text encoder treats ``(`` and ``)`` as weighting and
#:   unescapes only ``\(`` and ``\)`` (``comfy/sd1_clip.py``), so a backslash before
#:   anything else would reach the model. Its nodes that read tag files tokenise
#:   them the same way, so tag files meant for ComfyUI need this too.
#: * ``a1111`` -- adds ``[`` and ``]``, which weaken there.
#: * ``prompt_control`` -- the ComfyUI prompt-control nodes also parse ``[ ] : | < >``,
#:   ``#`` (a comment) and ``\`` itself; their plain-text rule is
#:   ``([^<>\\\[\]():|]|\\.)+``.
PROMPT_ESCAPES: dict[str, str] = {
    "comfyui": "()",
    "a1111": "()[]",
    "prompt_control": "\\()[]:|<>#",
}


@register_op
class Escape(_Spelling):
    """Put a backslash before characters a prompt parser would read as syntax:
    ``3d_(artwork)`` becomes ``3d_\\(artwork\\)``, so it is a tag, not a weight.

    ``chars`` is the set to escape; :data:`PROMPT_ESCAPES` names the usual ones
    (``escape("comfyui")``). Per tag, so text a pipeline adds with ``prepend`` --
    ``(masterpiece:1.2)``, say -- keeps its meaning.
    """

    op: Literal["escape"] = "escape"
    label: ClassVar[str] = "Escape characters"
    chars: str = Field(
        default="()", min_length=1, description="The characters a backslash goes before."
    )

    def spelled(self, text: pl.Expr) -> pl.Expr:
        return text.str.replace_all("([" + re.escape(self.chars) + "])", "\\${1}")


@register_op
class MapText(TagOp):
    """Any polars string expression over the tag table. Code only.

    Columns in scope: ``name`` (the tag), ``text`` (as written so far), ``category``
    (its code), ``category_name``, ``global_count``.
    """

    op: Literal["map_text"] = "map_text"
    label: ClassVar[str] = "Map the text"
    expr: Any
    callback: ClassVar[bool] = True

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return table.with_columns(self.expr.alias("text"))


@dataclass(frozen=True, slots=True)
class TagInfo:
    """What :func:`map_tag` receives for each distinct tag."""

    name: str
    text: str
    category: str
    global_count: int


@register_op
class MapTag(TagOp):
    """A Python function per distinct tag: ``TagInfo -> str | None``. Code only.

    Returning ``None`` (or an empty string) drops the tag. Called once per *distinct*
    tag in the selection, not once per occurrence -- about 91,600 calls for a
    90,000-post selection, which is where the 0.11 s measurement comes from.
    """

    op: Literal["map_tag"] = "map_tag"
    label: ClassVar[str] = "Map each tag name"
    fn: Any
    callback: ClassVar[bool] = True

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        kept = table.filter(pl.col("keep"))
        results = [
            self.fn(TagInfo(name, text, category, count))
            for name, text, category, count in kept.select(
                "name", "text", "category_name", "global_count"
            ).iter_rows()
        ]
        mapped = kept.select("tag").with_columns(pl.Series("_new", results, dtype=pl.String))
        return (
            table.join(mapped, on="tag", how="left")
            .with_columns(
                pl.col("keep") & ~(pl.col("keep") & pl.col("_new").is_null()),
                pl.coalesce("_new", "text").alias("text"),
            )
            .drop("_new")
        )


@register_op
class RatingTag(TagOp):
    """Add the post's rating as a tag, at the front, in the ``rating`` category.

    For any number of ratings: ``codes`` names which, by the
    site's codes or names, and empty (or ``"*"``) means all of them. The word written
    is the site's -- ``explicit`` on e621. Being an ordinary tag it then passes
    through every per-tag op, so a ``categories`` op without ``rating`` removes it
    again. :class:`Prepend` with ``"{rating}"`` is the
    simpler way to get the same word unconditionally. After a ``categories`` op, as a
    step in the Save dialog is, it puts the word in front of what that one kept.

    The rating tags need no entry in the tag vocabulary: they are added to the
    selection's tag table as it is built, so a database whose vocabulary predates a
    rating's name works unchanged.
    """

    op: Literal["rating_tag"] = "rating_tag"
    label: ClassVar[str] = "Rating as a tag"
    codes: tuple[str, ...] = Field(
        default=(),
        description="The ratings added, by the site's codes or names. None means every rating.",
    )
    tier: ClassVar[str] = "source"

    def selected(self, site: Site) -> list[str]:
        """The site's codes for the ratings this op adds."""
        if not self.codes or ALL_RATINGS in self.codes:
            return list(site.rating_codes())
        return [site.rating_code(c, field_path=("codes",)) for c in self.codes]

    def check(self, site: Site, field_path: tuple[str | int, ...] = ()) -> None:
        for index, code in enumerate(self.codes):
            if code != ALL_RATINGS:
                site.rating_code(code, field_path=(*field_path, "codes", index))

    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        names = [ctx.site.rating_name(c) for c in self.selected(ctx.site)]
        # Its own tags, past the vocabulary: a real tag spelled like a rating stays as it is.
        # One a categories op kept already has its place.
        added = (pl.col("tag") >= len(ctx.vocab)) & pl.col("name").is_in(names)
        return _as_rating(table, names).with_columns(
            (pl.col("keep") | added).alias("keep"),
            pl.when(added & ~pl.col("keep"))
            .then(pl.lit(-1, dtype=pl.Int16))
            .otherwise("rank")
            .alias("rank"),
        )


def _as_rating(table: pl.DataFrame, names: list[str]) -> pl.DataFrame:
    return table.with_columns(
        pl.when(pl.col("name").is_in(names))
        .then(pl.lit(RATING_CATEGORY, dtype=pl.Int16))
        .otherwise(pl.col("category"))
        .alias("category")
    )
