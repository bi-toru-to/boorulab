"""Template syntax: a name template parsed and checked, with nothing rendered.

The grammar, the ``|filters`` and the format specs live here, apart from rendering, so
a site profile can check its URL templates without the attribute layer that renders
them (which reads site details). :class:`~boorulab.template.Template` adds rendering.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, field
from typing import Any, Callable

import polars as pl

from ._registry import Registry
from .errors import ConfigError
from .i18n import msg

#: What a list attribute is joined with when the template does not say.
LIST_JOIN = "+"

# ------------------------------------------------------------------------ filters


@dataclass(frozen=True, slots=True)
class TemplateFilter:
    """A string transform applied to a formatted value.

    ``arg`` is ``"none"``, ``"text"``, ``"int"`` or ``"slice"`` (``A:B``, either end
    optional); ``int`` and ``slice`` arguments are validated when the template is built,
    so ``|trunc:x`` fails at construction rather than at render. ``lists`` marks a
    filter that consumes a list (``join``, ``first``).
    """

    name: str
    apply: Callable[[pl.Expr, Any], pl.Expr] = field(repr=False)
    arg: str = "none"
    help: str = ""
    lists: bool = False


FILTERS: Registry[TemplateFilter] = Registry("template filter")


def register_filter(spec: TemplateFilter) -> TemplateFilter:
    """Make ``{value|name}`` available in every template: filenames, tag text, URLs."""
    return FILTERS.add(spec)


register_filter(TemplateFilter("lower", lambda e, a: e.str.to_lowercase(), help="lower case"))
register_filter(TemplateFilter("upper", lambda e, a: e.str.to_uppercase(), help="upper case"))
register_filter(
    TemplateFilter(
        "slug",
        # \w is Unicode-aware in polars' regex engine, so a Japanese name survives as
        # itself rather than collapsing to an empty string.
        lambda e, a: e.str.to_lowercase().str.replace_all(r"[^\w\-]+", "_").str.strip_chars("_"),
        help="lower case, and each run of anything but letters, digits and '-' becomes '_'",
    )
)
register_filter(
    TemplateFilter("trunc", lambda e, a: e.str.slice(0, a), arg="int", help="at most N characters")
)
register_filter(
    TemplateFilter(
        "default",
        lambda e, a: pl.when(e.is_null() | (e == "")).then(pl.lit(a)).otherwise(e),
        arg="text",
        help="used when the value is missing or empty",
    )
)
register_filter(
    TemplateFilter(
        "join",
        lambda e, a: e.list.join(a),
        arg="text",
        lists=True,
        help=f"how a list is joined (default {LIST_JOIN!r})",
    )
)
register_filter(
    TemplateFilter("first", lambda e, a: e.list.first(), lists=True, help="the first of a list")
)
register_filter(
    TemplateFilter(
        "parent",
        lambda e, a: e.str.replace(r"/[^/]*$", ""),
        help="all before the last '/': {file_path|parent} is the folder",
    )
)
register_filter(
    TemplateFilter(
        "basename",
        lambda e, a: e.str.replace(r"^.*/", ""),
        help="all after the last '/': {file_path|basename} is the file's name",
    )
)


def _slice(expr: pl.Expr, bounds: tuple[int, int | None]) -> pl.Expr:
    start, stop = bounds
    return expr.str.slice(start, None if stop is None else max(stop - start, 0))


register_filter(
    TemplateFilter(
        "slice",
        _slice,
        arg="slice",
        help="characters A to B, as Python's s[A:B]: {md5|slice:0:2} is the first two",
    )
)


def _parse_slice(text: str) -> tuple[int, int | None]:
    """``"0:2"`` -> (0, 2); ``"2:"`` -> (2, None); ``"3"`` -> (0, 3), like trunc."""
    head, colon, tail = text.partition(":")
    start = int(head) if head.strip() else 0
    if not colon:
        return 0, start
    stop = int(tail) if tail.strip() else None
    if start < 0 or (stop is not None and stop < start):
        raise ConfigError(msg("the slice {text!r} runs backwards", text=text))
    return start, stop


# -------------------------------------------------------------------- format specs

_SPEC = re.compile(
    r"^(?:(?P<fill>.)?(?P<align>[<>=^]))?(?P<sign>[-+ ])?(?P<z>z)?(?P<alt>\#)?"
    r"(?P<zero>0)?(?P<width>\d+)?(?P<grouping>[,_])?(?:\.(?P<precision>\d+))?"
    r"(?P<type>[bcdeEfFgGnosxX%])?$"
)


def _python_format(spec: str) -> Callable[[Any], str | None]:
    def run(value: Any) -> str | None:
        return None if value is None else format(value, spec)

    return run


def _compile_spec(expr: pl.Expr, spec: str, dtype: str) -> tuple[pl.Expr, bool]:
    """A format spec as a vectorised expression, or a per-row fallback.

    Returns ``(expression, vectorised)``. The vectorised cases are the ones filenames
    actually use -- zero-padding, a sign, a width, a string truncation, strftime --
    and each is held to Python's ``format`` by a test. Anything else is still correct,
    through ``format`` itself one row at a time, and :meth:`Template.explain` says so.
    """
    if not spec:
        if dtype == "bool":
            return pl.when(expr).then(pl.lit("true")).otherwise(pl.lit("false")), True
        return expr.cast(pl.String), True

    if dtype == "date":
        # chrono's %f is nanoseconds; Python's is microseconds.
        return expr.dt.to_string(spec.replace("%f", "%6f")), True

    m = _SPEC.match(spec)
    if m is None:
        raise ConfigError(msg("invalid format spec {spec!r}", spec=spec))
    parts = m.groupdict()
    simple = not (parts["z"] or parts["alt"] or parts["grouping"])
    kind = parts["type"]
    if dtype == "int" and simple and kind in (None, "d") and parts["precision"] is None:
        return _int_spec(expr, parts, spec)
    if (
        dtype in ("str", "list")
        and simple
        and kind in (None, "s")
        and not parts["sign"]
        and not parts["zero"]
    ):
        return _str_spec(expr, parts, spec)
    return _fallback(expr, spec)


def _int_spec(expr: pl.Expr, parts: dict, spec: str) -> tuple[pl.Expr, bool]:
    """An integer's sign, zero-padding, width and alignment."""
    fill, align = parts["fill"] or " ", parts["align"]
    width = int(parts["width"]) if parts["width"] else 0
    sign = parts["sign"] or "-"
    negative = expr < 0
    digits = expr.abs().cast(pl.String)
    # A '-' spec writes nothing before a positive number; '+' and ' ' write themselves.
    prefix = pl.when(negative).then(pl.lit("-")).otherwise(pl.lit("" if sign == "-" else sign))
    if (parts["zero"] or (align == "=" and fill == "0")) and align in (None, "="):
        # Python pads between the sign and the digits: -0042, +0042.
        signed = negative if sign == "-" else pl.lit(True)
        body = (
            pl.when(signed)
            .then(digits.str.pad_start(max(width - 1, 0), "0"))
            .otherwise(digits.str.pad_start(width, "0"))
        )
        return (prefix + body).cast(pl.String), True
    if align in ("^", "="):
        return _fallback(expr, spec)
    text = prefix + digits
    if align == "<":
        return text.str.pad_end(width, fill), True
    return text.str.pad_start(width, fill), True


def _str_spec(expr: pl.Expr, parts: dict, spec: str) -> tuple[pl.Expr, bool]:
    """A string's truncation, width and alignment."""
    fill, align = parts["fill"] or " ", parts["align"]
    width = int(parts["width"]) if parts["width"] else 0
    if align in ("^", "="):
        return _fallback(expr, spec)
    text = expr
    if parts["precision"] is not None:
        text = text.str.slice(0, int(parts["precision"]))
    if align == ">":
        return text.str.pad_start(width, fill), True
    return text.str.pad_end(width, fill), True


def _fallback(expr: pl.Expr, spec: str) -> tuple[pl.Expr, bool]:
    return (
        expr.map_elements(_python_format(spec), return_dtype=pl.String, skip_nulls=True),
        False,
    )


# ----------------------------------------------------------------------- the model


@dataclass(frozen=True, slots=True)
class Field:
    """One ``{...}`` in a template."""

    source: str  # the text between the braces, for messages
    name: str
    spec: str
    filters: tuple[tuple[str, Any], ...]


Piece = str | Field


class TemplateSyntax:
    """A parsed name template: its pieces, checked, but not yet rendered.

    Construction validates syntax, filters and format specs and raises
    :class:`ConfigError` with ``field_path`` set, so a UI can mark the offending input
    (contract R4). :class:`~boorulab.template.Template` renders one.
    """

    def __init__(
        self,
        text: str,
        *,
        field_path: tuple[str | int, ...] = ("template",),
        path: bool = True,
    ) -> None:
        self.text = text
        self.field_path = field_path
        #: A path template splits on '/' and sanitises each part; a text template --
        #: a tag-file entry such as "by {artist}" -- is one string, rendered as is.
        self.path = path
        self.components: tuple[tuple[Piece, ...], ...] = self._parse(text)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.text!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, TemplateSyntax) and other.text == self.text

    def __hash__(self) -> int:
        return hash(self.text)

    # -- parsing ------------------------------------------------------------------

    def _error(self, message: str) -> ConfigError:
        return ConfigError(message, field_path=self.field_path, input_value=self.text)

    def _parse(self, text: str) -> tuple[tuple[Piece, ...], ...]:
        try:
            parsed = list(string.Formatter().parse(text))
        except ValueError as exc:
            raise self._error(msg("template {text!r}: {error}", text=text, error=exc)) from None

        components: list[list[Piece]] = [[]]
        for literal, name, spec, conversion in parsed:
            # Only a literal slash separates directories.
            chunks = (literal.split("/") if self.path else [literal]) if literal else []
            for i, chunk in enumerate(chunks):
                if i:
                    components.append([])
                if chunk:
                    components[-1].append(chunk)
            if name is None:
                continue
            if conversion:
                raise self._error(
                    f"template {text!r}: conversions like '!{conversion}' are not "
                    "supported; use a filter such as |lower"
                )
            components[-1].append(self._field(name, spec or ""))
        if self.path:
            self._check_components(components)
        return tuple(tuple(c) for c in components)

    def _check_components(self, components: list[list[Piece]]) -> None:
        for component in components:
            literal_only = all(isinstance(p, str) for p in component)
            joined = "".join(p for p in component if isinstance(p, str))
            if not component or (literal_only and joined.strip(" .") == ""):
                raise self._error(
                    f"template {self.text!r} has an empty or dot-only path component; "
                    "a leading, doubled or trailing '/' is not allowed"
                )

    def _field(self, name: str, spec: str) -> Field:
        body = name + (":" + spec if spec else "")
        head, *filter_texts = body.split("|")
        attr, _, fmt = head.partition(":")
        attr = attr.strip()
        if not attr or not attr.isidentifier():
            raise self._error(f"template {self.text!r}: {{{body}}} names no attribute")

        filters = [self._filter(raw) for raw in filter_texts]
        if fmt and "%" not in fmt and _SPEC.match(fmt) is None:
            raise self._error(f"template {self.text!r}: invalid format spec {fmt!r}")
        return Field(source=body, name=attr, spec=fmt, filters=tuple(filters))

    def _filter(self, raw: str) -> tuple[str, Any]:
        """``name:argument`` after a ``|``, as the filter's name and its argument."""
        fname, has_arg, arg = raw.partition(":")
        try:
            spec = FILTERS.lookup(fname.strip())
        except ConfigError:
            known = ", ".join(FILTERS.names())
            raise self._error(
                f"template {self.text!r}: unknown filter {fname!r}; available: {known}"
            ) from None
        if spec.arg == "none":
            if has_arg:
                raise self._error(f"filter {fname!r} takes no argument")
            return spec.name, None
        if not has_arg:
            raise self._error(f"filter {fname!r} needs an argument: |{fname}:...")
        if spec.arg == "int":
            return spec.name, self._count_arg(fname, arg)
        if spec.arg == "slice":
            try:
                return spec.name, _parse_slice(arg)
            except ValueError:
                raise self._error(
                    f"filter {fname!r} needs A:B with 0 <= A <= B, got {arg!r}"
                ) from None
        return spec.name, arg

    def _count_arg(self, fname: str, arg: str) -> int:
        try:
            value = int(arg)
        except ValueError:
            raise self._error(f"filter {fname!r} needs a whole number, got {arg!r}") from None
        if value < 0:
            raise self._error(f"filter {fname!r} needs a non-negative number")
        return value

    # -- introspection ------------------------------------------------------------

    @property
    def fields(self) -> tuple[Field, ...]:
        return tuple(p for c in self.components for p in c if isinstance(p, Field))

    @property
    def names(self) -> tuple[str, ...]:
        """The attributes this template reads, in order of first use."""
        return tuple(dict.fromkeys(f.name for f in self.fields))

    def uses(self, name: str) -> bool:
        return name in self.names


def filter_rows() -> list[dict[str, Any]]:
    """The available ``|filters``, for a UI's help panel."""
    return [
        {"name": f.name, "argument": f.arg, "help": f.help, "lists": f.lists}
        for f in FILTERS.specs()
    ]


__all__ = [
    "FILTERS",
    "LIST_JOIN",
    "Field",
    "Piece",
    "TemplateFilter",
    "TemplateSyntax",
    "filter_rows",
    "register_filter",
]
