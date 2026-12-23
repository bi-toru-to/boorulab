"""Templates: names built from what a post has.

``Template("{artist|slug}/{id:07d}_{score:+d}")`` renders a path for every post in a
selection, as one column operation.

The grammar is ``str.format``'s, parsed by the standard library's own
``string.Formatter.parse`` -- so braces escape as ``{{``, and a format spec means what
it means in Python. On top of that, ``|filter`` and ``|filter:argument`` apply string
transforms after formatting::

    {date:%Y-%m}          strftime, for dates
    {id:07d}              zero-padded to 7 digits
    {score:+d}            always signed
    {artist|slug}         lower-cased, runs of punctuation become one underscore
    {artist|trunc:20}     at most 20 characters
    {artist|default:anon} used when the value is missing or empty
    {artists|join:,}      how a list is joined (``+`` if not said)
    {md5|slice:0:2}       characters 0 and 1, as Python's ``md5[0:2]``

Everything is pure (contract R1). Syntax, filters and format specs are checked when
the template is built; attribute names are checked when it is rendered, because an
attribute can be supplied per call through ``extra``. :meth:`Template.check` runs that
check early for a caller -- a settings form -- that knows its extras up front.

**Safety.** A literal ``/`` in the template separates directories; nothing a *value*
contains can introduce one. Each directory component and the file stem are sanitised
with :func:`~boorulab.paths.safe_name_expr`, the vectorised twin of ``safe_name``, so a
tag like ``My_Pool_by_Tom/Fun_Circle`` stays one component, and ``..``, ``CON`` or a
trailing dot cannot escape or break the output directory.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

import polars as pl

from .errors import ConfigError
from .template_syntax import (
    FILTERS,
    LIST_JOIN,
    Field,
    _compile_spec,
    TemplateFilter,
    TemplateSyntax,
    filter_rows,
    register_filter,
)
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    from .sites.base import Site


class Template(TemplateSyntax):
    """A parsed name template, rendered against posts.

    Build once, render many times. Construction validates syntax, filters and format
    specs (:class:`~boorulab.template_syntax.TemplateSyntax`); attribute names are
    checked when it is rendered, or earlier with :meth:`check`.
    """

    def check(self, extra: Iterable[str] = (), *, site: Site | None = None) -> Template:
        """Raise now if any attribute is unknown, rather than at render.

        ``site`` is the site whose tag attributes count: ``{contributor}`` is an e621
        attribute, and another booru may have no such category. Without one, the
        default site's.
        """
        from .attributes import lookup_or_suggest

        provided = set(extra)
        for name in self.names:
            if name not in provided:
                lookup_or_suggest(
                    name, dict.fromkeys(provided), field_path=self.field_path, site=site
                )
        return self

    def explain(
        self, extra: Iterable[str] = (), *, site: Site | None = None
    ) -> list[dict[str, Any]]:
        """How each field will be rendered: vectorised, or one Python call per row."""
        from .attributes import lookup_or_suggest

        rows = []
        provided = set(extra)
        for f in self.fields:
            dtype = (
                "str"
                if f.name in provided
                else lookup_or_suggest(
                    f.name, dict.fromkeys(provided), field_path=self.field_path, site=site
                ).dtype
            )
            _, vectorised = _compile_spec(pl.col("x"), f.spec, dtype)
            rows.append(
                {
                    "field": "{" + f.source + "}",
                    "attribute": f.name,
                    "vectorised": vectorised,
                    "note": "" if vectorised else f"format spec {f.spec!r} runs per row",
                }
            )
        return rows

    # -- rendering ----------------------------------------------------------------

    def _value(
        self, f: Field, dtype: str, missing: str | None, base: pl.Expr | None = None
    ) -> pl.Expr:
        from .attributes import lookup

        expr = pl.col(f.name) if base is None else base
        filters = list(f.filters)
        if dtype == "list":
            if f.spec:
                raise self._error(
                    f"{{{f.source}}}: a list takes |join or |first, not a format spec"
                )
            if filters and FILTERS.lookup(filters[0][0]).lists:
                name, arg = filters.pop(0)
                expr = FILTERS.lookup(name).apply(expr, arg)
            else:
                expr = expr.list.join(LIST_JOIN)
            # An empty list means "none", which renders as the missing text.
            expr = pl.when(expr == "").then(None).otherwise(expr)
            dtype = "str"
        else:
            default = lookup(f.name).default_spec if dtype == "date" else ""
            expr, _ = _compile_spec(expr, f.spec or default, dtype)
        for name, arg in filters:
            spec = FILTERS.lookup(name)
            if spec.lists:
                raise self._error(f"{{{f.source}}}: |{name} applies to a list attribute")
            expr = spec.apply(expr, arg)
        if missing is not None:
            expr = expr.fill_null(pl.lit(missing))
        return expr.cast(pl.String)

    def expr(
        self,
        *,
        values: Mapping[str, pl.Expr] | None = None,
        site: Site | None = None,
        ext: pl.Expr | None = None,
    ) -> pl.Expr:
        """The template as one polars expression over a post frame's own columns.

        For a template used inside a larger expression -- a CDN URL -- rather than
        rendered on its own. Only attributes that are a post's columns, or arithmetic
        over them, can appear, plus anything in ``values``; tag attributes and a post's
        place in the selection need a join, which an expression cannot do. A missing
        value makes the result null, as concatenating a null does.
        """
        from .attributes import AttributeContext, lookup_or_suggest
        from .sites import site_of

        given = dict(values or {})
        site = site_of(site)
        ctx = AttributeContext(site=site, ext=ext)
        pieces = []
        for component in self.components:
            for piece in component:
                if isinstance(piece, str):
                    pieces.append(pl.lit(piece))
                    continue
                if piece.name in given:
                    base, dtype = given[piece.name], "str"
                else:
                    spec = lookup_or_suggest(
                        piece.name, given, field_path=self.field_path, site=site
                    )
                    if spec.source != "column":
                        raise self._error(
                            f"{{{piece.source}}} cannot be used here: only a post's own "
                            "columns can, not its tags or its place in a selection"
                        )
                    base, dtype = spec.expr(ctx), spec.dtype
                pieces.append(self._value(piece, dtype, None, base=base))
        texts = [p for c in self.components for p in c]
        if all(isinstance(p, str) for p in texts):
            return pl.lit("".join(str(p) for p in texts))
        return pl.concat_str(pieces)

    def _resolved(
        self,
        frame: pl.DataFrame,
        *,
        vocab: TagVocab | None,
        extra: Mapping[str, Any] | None,
        ext: pl.Expr | None,
        offset: int,
        total: int | None,
        keep_missing: bool,
        pools: Any = None,
        tag_text: Callable[[pl.Expr], pl.Expr] | None = None,
    ) -> tuple[Any, Any]:
        """The attribute values, and one string expression per component."""
        from .attributes import lookup_or_suggest, resolve
        from .sites import site_of

        extra = dict(extra or {})
        site = site_of(vocab)
        values = resolve(
            frame,
            self.names,
            vocab=vocab,
            extra=extra,
            ext=ext,
            offset=offset,
            total=total,
            field_path=self.field_path,
            pools=pools,
        )
        kinds: dict[str, tuple[str, str]] = {}
        for name in self.names:
            if name in extra:
                kinds[name] = (_dtype_of(values[name].dtype), "")
            else:
                spec = lookup_or_suggest(name, extra, field_path=self.field_path, site=site)
                kinds[name] = (spec.dtype, spec.missing)
                if tag_text is not None and spec.source == "tag":
                    values = values.with_columns(
                        pl.col(name).list.eval(tag_text(pl.element()))
                        if spec.dtype == "list"
                        else tag_text(pl.col(name)).alias(name)
                    )

        joined = []
        for component in self.components:
            pieces = []
            for piece in component:
                if isinstance(piece, str):
                    pieces.append(pl.lit(piece))
                else:
                    dtype, missing = kinds[piece.name]
                    pieces.append(self._value(piece, dtype, missing if keep_missing else None))
            joined.append(pl.concat_str(pieces) if pieces else pl.lit(""))
        return values, joined

    def render_text(
        self,
        frame: pl.DataFrame,
        *,
        vocab: TagVocab | None = None,
        extra: Mapping[str, Any] | None = None,
        offset: int = 0,
        total: int | None = None,
        keep_missing: bool = False,
        pools: Any = None,
        tag_text: Callable[[pl.Expr], pl.Expr] | None = None,
    ) -> pl.Series:
        """The template as one plain string per row, unsanitised.

        By default a missing value makes the whole result null rather than writing the
        attribute's placeholder: "by {artist}" on a post that credits nobody should
        produce no tag at all, not "by unknown". ``|default:...`` opts back in.
        ``tag_text`` rewrites the tags named in it (``{artist}``), before any filter.
        """
        if self.path and len(self.components) > 1:
            raise self._error("render_text needs a template built with path=False")
        values, joined = self._resolved(
            frame,
            vocab=vocab,
            extra=extra,
            ext=None,
            offset=offset,
            total=total,
            keep_missing=keep_missing,
            pools=pools,
            tag_text=tag_text,
        )
        return values.lazy().select(joined[0].alias("text")).collect()["text"]

    def render_components(
        self,
        frame: pl.DataFrame,
        *,
        vocab: TagVocab | None = None,
        extra: Mapping[str, Any] | None = None,
        ext: pl.Expr | None = None,
        offset: int = 0,
        total: int | None = None,
        max_length: int = 120,
        pools: Any = None,
    ) -> list[pl.Series]:
        """Each path component as a sanitised string column, row-aligned with ``frame``."""
        from .paths import safe_name_expr

        values, joined = self._resolved(
            frame,
            vocab=vocab,
            extra=extra,
            ext=ext,
            offset=offset,
            total=total,
            keep_missing=True,
            pools=pools,
        )
        exprs = [
            safe_name_expr(text, max_length=max_length).alias(f"c{i}")
            for i, text in enumerate(joined)
        ]
        # Lazily, not values.select(...): the sanitiser's when/then branches each
        # embed the whole cleaned expression, and only the lazy engine's common
        # subexpression elimination evaluates it once. Measured on 861,420 names,
        # eager 2.34 s against lazy 0.64 s.
        rendered = values.lazy().select(exprs).collect() if exprs else pl.DataFrame()
        return [rendered[f"c{i}"] for i in range(len(self.components))]


def _dtype_of(dtype: pl.DataType) -> str:
    if dtype.is_integer():
        return "int"
    if dtype.is_float():
        return "float"
    if dtype == pl.Boolean:
        return "bool"
    if dtype.is_temporal():
        return "date"
    if isinstance(dtype, pl.List):
        return "list"
    return "str"


_TRAILING_EXT = ".{ext}"


def stem_template(text: str, *, field_path: tuple[str, ...] = ("filename",)) -> Template:
    """A filename template without its extension, which the planner always appends.

    The extension is not the template's to place. It is the one the file is actually
    saved with, and the alternative-source pass can change it *after* planning -- a
    post the site holds as png may come back from its source as jpg, and must be named
    ``.jpg`` or nothing opens it. That only works if the extension is always the last
    thing in the name, so a trailing ``.{ext}`` is accepted (and is the same as leaving
    it out), and ``{ext}`` anywhere else in a filename is refused. ``subdir`` may use
    ``{ext}`` freely.
    """
    body = text[: -len(_TRAILING_EXT)] if text.endswith(_TRAILING_EXT) else text
    template = Template(body, field_path=field_path)
    if template.uses("ext"):
        raise ConfigError(
            msg(
                "filename {text!r}: {{ext}} may only end a filename, as '.{{ext}}'. The extension is appended automatically and follows the file actually saved; use {{file_ext}} for the site's extension elsewhere",
                text=text,
            ),
            field_path=field_path,
            input_value=text,
        )
    return template


__all__ = [
    "FILTERS",
    "LIST_JOIN",
    "Template",
    "TemplateFilter",
    "filter_rows",
    "register_filter",
    "stem_template",
]
