"""How a site's text cells become typed values.

Every export column is read as text and cast deliberately (see :mod:`boorulab.db.common`
for why). A parser is that cast, declared as data -- ``{"kind": "split", "sep": " "}`` --
so a site profile states how its export is written rather than the build assuming it.
Each is a whole-column polars expression, never a Python call per row.

Parsers are a registry like the others: :func:`register_parser` adds a kind, and a site
can then name it in JSON. A parser says which *family* of value it produces (``int``,
``float``, ``text``, ``bool``, ``datetime``, ``list``), and a site is refused when it
declares, say, a tag list with an integer parser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from .._registry import Registry
from ..errors import ConfigError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .base import Site


class Parser(BaseModel):
    """One way of reading a text column. Subclasses set ``kind`` and ``produces``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str
    #: The value family this parser yields; checked against the canonical column.
    produces: ClassVar[str] = "text"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """The parsed column, from the text column ``column``, as ``dtype``."""
        raise NotImplementedError

    def describe(self) -> str:
        """``kind``, with whatever differs from that kind's defaults: ``text(lower=True)``."""
        args = self.model_dump(exclude={"kind"}, exclude_defaults=True)
        shown = ", ".join(f"{k}={v!r}" for k, v in args.items())
        return f"{self.kind}({shown})" if shown else self.kind


class _Kind:
    """A registry entry: the parser class under its ``kind``."""

    __slots__ = ("name", "cls")

    def __init__(self, name: str, cls: type[Parser]) -> None:
        self.name = name
        self.cls = cls


PARSERS: Registry[_Kind] = Registry("parser")


def register_parser(cls: type[Parser]) -> type[Parser]:
    """Make a parser kind available to every site, by its ``kind`` name."""
    PARSERS.add(_Kind(cls.model_fields["kind"].default, cls))
    return cls


def parser_from(value: Any) -> Parser:
    """A parser from an instance, a kind name (``"int"``) or a mapping with ``kind``."""
    if isinstance(value, Parser):
        return value
    if isinstance(value, str):
        return PARSERS.lookup(value).cls.model_validate({})
    if isinstance(value, dict) and "kind" in value:
        return PARSERS.lookup(value["kind"]).cls.model_validate(value)
    raise ConfigError(
        msg(
            "not a parser: {value!r}; give a kind name such as 'int', or a mapping with 'kind' (available: {parsers})",
            value=value,
            parsers=", ".join(PARSERS.names()),
        )
    )


def _inner(dtype: pl.DataType) -> pl.DataType:
    return cast(pl.DataType, dtype.inner) if isinstance(dtype, pl.List) else pl.String()


# --------------------------------------------------------------------- the parsers


@register_parser
class IntParser(Parser):
    """A whole number; anything unreadable is null.

    ``null_if`` lists values that mean "none" rather than a number: Gelbooru writes a
    post without a parent as parent ``0``.
    """

    kind: Literal["int"] = "int"
    produces: ClassVar[str] = "int"
    null_if: tuple[str, ...] = ()

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A whole number; the values listed in ``null_if`` read as unknown."""
        from ..text_columns import to_int

        parsed = to_int(column, dtype)
        if not self.null_if:
            return parsed
        text = pl.col(column).str.strip_chars()
        return pl.when(text.is_in(list(self.null_if))).then(None).otherwise(parsed)


@register_parser
class FloatParser(Parser):
    """A decimal number; anything unreadable is null."""

    kind: Literal["float"] = "float"
    produces: ClassVar[str] = "float"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A number with a fractional part."""
        from ..text_columns import to_float

        return to_float(column, dtype)


@register_parser
class TextParser(Parser):
    """Text, optionally stripped, lower-cased, with line endings normalised.

    ``strip`` is on by default and must be off for tag names: some real ones end in an
    ideographic space that is part of the name (see :mod:`boorulab.db.tags`).
    """

    kind: Literal["text"] = "text"
    strip: bool = True
    lower: bool = False
    #: Turn CR LF and lone CR into LF, for free text that spans lines.
    newlines: bool = False
    #: What a blank cell becomes; None leaves it null.
    fill: str | None = None
    #: Undo the HTML escaping a site applies to names in its JSON (Gelbooru writes an
    #: apostrophe as ``&#039;``): the five characters HTML escapes, in their usual
    #: spellings.
    html: bool = False

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """The text as it is; a blank one filled in when the parser says what with."""
        expr = pl.col(column)
        if self.fill is not None:
            expr = expr.fill_null(self.fill)
        if self.strip:
            expr = expr.str.strip_chars()
        if self.lower:
            expr = expr.str.to_lowercase()
        if self.newlines:
            expr = expr.str.replace_all(r"\r\n?", "\n")
        if self.html:
            # &amp; last, so "&amp;lt;" becomes "&lt;" rather than "<".
            expr = expr.str.replace_many(_HTML_ENTITIES).str.replace_all("&amp;", "&", literal=True)
        return expr


_HTML_ENTITIES = {
    "&#039;": "'",
    "&#39;": "'",
    "&#x27;": "'",
    "&apos;": "'",
    "&quot;": '"',
    "&#34;": '"',
    "&lt;": "<",
    "&gt;": ">",
}


@register_parser
class BoolParser(Parser):
    """Booleans written as words. A blank, or anything else, stays null -- "not known to
    be deleted" is a different claim from "not deleted"."""

    kind: Literal["bool"] = "bool"
    produces: ClassVar[str] = "bool"
    true: tuple[str, ...] = ("t", "T")
    false: tuple[str, ...] = ("f", "F")

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """True or False by the site's spellings; anything else unknown."""
        from ..text_columns import to_bool

        return to_bool(column, {**{v: True for v in self.true}, **{v: False for v in self.false}})


@register_parser
class TimestampParser(Parser):
    """A timestamp, trying each format in turn; unreadable values are null.

    ``t_separator`` accepts an ISO ``T`` between date and time as well as a space. The
    posts build counts values that were present but unreadable, so a format change
    announces itself rather than turning into quietly estimated dates.
    """

    kind: Literal["timestamp"] = "timestamp"
    produces: ClassVar[str] = "datetime"
    formats: tuple[str, ...] = Field(default=("%Y-%m-%d %H:%M:%S%.f",), min_length=1)
    t_separator: bool = True
    #: The values carry a UTC offset (``%z``): convert them to UTC and drop the zone, as
    #: every stored time is. e621's API writes ``2026-10-15T14:34:55.095-04:00`` for
    #: the post its export dates ``2026-10-15 18:34:55.095``.
    utc: bool = False

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A timestamp, by the first of the site's formats that reads it; with ``utc``, an offset
        converted to UTC."""
        from ..text_columns import to_datetime

        return to_datetime(column, self.formats, t_separator=self.t_separator, utc=self.utc)


@register_parser
class SplitParser(Parser):
    """A list written as one cell with a separator: ``"cat solo outdoors"``.

    Empty pieces are kept unless ``drop_empty``; for tags the build drops them anyway,
    and skipping the per-element pass matters on a 400-million-tag column.
    """

    kind: Literal["split"] = "split"
    produces: ClassVar[str] = "list"
    sep: str = Field(default=" ", min_length=1)
    drop_empty: bool = False

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A list, split on the parser's separator."""
        parts = pl.col(column).fill_null("").str.split(self.sep)
        inner = _inner(dtype)
        if inner == pl.String():
            if not self.drop_empty:
                return parts
            return parts.list.eval(pl.element().filter(pl.element().str.len_chars() > 0))
        # A list of numbers: pieces are trimmed, and an empty one is never a number.
        piece = pl.element().str.strip_chars()
        return parts.list.eval(piece.filter(piece.str.len_chars() > 0).cast(inner, strict=False))


@register_parser
class LinesParser(Parser):
    """One entry per line, blank lines dropped and line endings normalised."""

    kind: Literal["lines"] = "lines"
    produces: ClassVar[str] = "list"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A list of the text's lines, blanks left out."""
        from ..text_columns import split_newlines

        return split_newlines(column)


@register_parser
class PgArrayParser(Parser):
    """A PostgreSQL array literal of numbers: ``{1,2,3}``.

    ``pattern`` is what a well-formed cell looks like; the pools build counts the cells
    that do not match, because a shifted row boundary shows up there first.
    """

    kind: Literal["pg_array"] = "pg_array"
    produces: ClassVar[str] = "list"
    pattern: ClassVar[str] = r"^\{[0-9,]*\}$"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A list from a PostgreSQL array literal such as ``{1,2,3}``."""
        return (
            pl.col(column)
            .fill_null("")
            .str.strip_chars("{}")
            .str.split(",")
            .list.eval(pl.element().filter(pl.element() != "").cast(_inner(dtype), strict=False))
        )

    def valid(self, column: str) -> pl.Expr:
        """Whether the text is a PostgreSQL array literal."""
        return pl.col(column).fill_null("").str.contains(self.pattern)


@register_parser
class CategoryParser(Parser):
    """A tag category written as its code (``1``) or its name (``artist``)."""

    kind: Literal["category"] = "category"
    produces: ClassVar[str] = "int"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A tag category's code, from the code itself or the site's name for it."""
        text = pl.col(column).str.strip_chars()
        by_name = {c.name.lower(): c.code for c in site.tag_categories}
        return pl.coalesce(
            text.cast(dtype, strict=False),
            text.str.to_lowercase().replace_strict(by_name, default=None, return_dtype=dtype),
        )


@register_parser
class ExtractParser(Parser):
    """The part of a text a regular expression captures: Gelbooru names a post's file
    (``abc123.jpg``) rather than giving its extension, so the extension is
    ``extract(pattern="[.]([A-Za-z0-9]+)$", lower=True)``. No match is null."""

    kind: Literal["extract"] = "extract"
    pattern: str = Field(min_length=1)
    group: int = Field(default=1, ge=0)
    lower: bool = False

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """The part of the text the parser's pattern matches."""
        expr = pl.col(column).str.extract(self.pattern, self.group)
        return expr.str.to_lowercase() if self.lower else expr


@register_parser
class RatingParser(Parser):
    """A rating written as the site's code (``s``) or its name (``safe``); stored as
    the code, which is what the site's profile and every query use."""

    kind: Literal["rating"] = "rating"

    def expr(self, column: str, dtype: pl.DataType, site: Site) -> pl.Expr:
        """A rating's code, from the code itself or the site's name for it."""
        text = pl.col(column).str.strip_chars()
        codes = [r.code for r in site.ratings]
        by_name = {r.name.lower(): r.code for r in site.ratings}
        return (
            pl.when(text.is_in(codes))
            .then(text)
            .otherwise(text.str.to_lowercase().replace(by_name))
        )


__all__ = [
    "BoolParser",
    "CategoryParser",
    "ExtractParser",
    "FloatParser",
    "IntParser",
    "LinesParser",
    "PARSERS",
    "Parser",
    "PgArrayParser",
    "RatingParser",
    "SplitParser",
    "TextParser",
    "TimestampParser",
    "parser_from",
    "register_parser",
]
