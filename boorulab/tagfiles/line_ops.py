"""Ops on a post's whole line: tags put before or after it, a function of the post, and
the join of the tags into text and what is done to that text.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal
from pydantic import Field, field_validator
from .opbase import TagOp, register_op

if TYPE_CHECKING:  # pragma: no cover - typing only
    import polars as pl


@register_op
class Prepend(TagOp):
    """Tags written before the post's own. Each is a template: ``"{rating}"``,
    ``"by {artist}"``, or plain text. A tag's name in one is spelled as the tags are.

    A template whose value is missing produces no tag rather than ``"by unknown"``
    (add ``|default:...`` to change that). A post's own tag equal to an added one is
    not written twice. With several of these steps, their tags come in the steps' order.
    """

    op: Literal["prepend"] = "prepend"
    label: ClassVar[str] = "Add tags before"
    templates: tuple[str, ...] = Field(
        description="Each a tag or a template, e.g. '{rating}' or 'by {artist}'."
    )
    tier: ClassVar[str] = "post"
    slot: ClassVar[int] = 0

    @field_validator("templates")
    @classmethod
    def _parse(cls, value: Any) -> Any:
        from ..template import Template

        for text in value:
            Template(text, field_path=("templates",), path=False)
        return value


@register_op
class Append(Prepend):
    """Tags written after the post's own: templates, as :class:`Prepend` takes."""

    op: Literal["append"] = "append"  # type: ignore[assignment]
    label: ClassVar[str] = "Add tags after"
    slot: ClassVar[int] = 2


@register_op
class MapPost(TagOp):
    """A Python function per post: ``(tags, post) -> list[str] | str | None``. Code only.

    ``tags`` is the post's list so far; ``post`` is a dict of its columns. Return a new
    list, a ready-made line, or ``None`` to keep the list.

    Measured at about 23 us per post -- +2.1 s on 91,158 posts, which render in 1.1 s
    without it, and roughly 2.3 minutes over the whole export. Building each post's
    dict is most of that; the call itself is about 1.5 us. Fine for a collection; prefer
    the declarative ops when the same thing can be said with them.
    """

    op: Literal["map_post"] = "map_post"
    label: ClassVar[str] = "Map each post"
    fn: Any
    tier: ClassVar[str] = "post"
    callback: ClassVar[bool] = True


@register_op
class Replace(TagOp):
    """Replace text in every entry of the final list, added ones included."""

    op: Literal["replace"] = "replace"
    label: ClassVar[str] = "Replace in tags"
    old: str = Field(min_length=1, description="The text replaced.")
    new: str = Field(default="", description="What it becomes. Empty deletes it.")
    tier: ClassVar[str] = "each"

    def each(self, text: pl.Expr) -> pl.Expr:
        return text.str.replace_all(self.old, self.new, literal=True)


@register_op
class MapEach(TagOp):
    """Any polars string expression over ``pl.col("text")``, per entry. Code only."""

    op: Literal["map_each"] = "map_each"
    label: ClassVar[str] = "Map each tag"
    expr: Any
    tier: ClassVar[str] = "each"
    callback: ClassVar[bool] = True

    def each(self, text: pl.Expr) -> pl.Expr:
        return self.expr


@register_op
class Join(TagOp):
    """The separator between tags in the file: ``join(", ")``. A pipeline has one, so adding
    another with :meth:`TagPipeline.then` replaces it."""

    op: Literal["join"] = "join"
    label: ClassVar[str] = "Join with"
    sep: str = Field(min_length=1, description="Written between tags.")
    tier: ClassVar[str] = "join"


@register_op
class ReplaceInLine(TagOp):
    """Replace text in the joined line, separator included.

    Prefer the per-tag ops, which cannot damage a separator and which the tag counts
    can see.
    """

    op: Literal["replace_in_line"] = "replace_in_line"
    label: ClassVar[str] = "Replace in the line"
    old: str = Field(min_length=1, description="The text replaced.")
    new: str = Field(default="", description="What it becomes. Empty deletes it.")
    tier: ClassVar[str] = "line"

    def line(self, text: pl.Expr) -> pl.Expr:
        return text.str.replace_all(self.old, self.new, literal=True)


@register_op
class MapLine(TagOp):
    """Any polars string expression over the joined line, ``pl.col("line")``. Code only."""

    op: Literal["map_line"] = "map_line"
    label: ClassVar[str] = "Map the line"
    expr: Any
    tier: ClassVar[str] = "line"
    callback: ClassVar[bool] = True

    def line(self, text: pl.Expr) -> pl.Expr:
        return self.expr
