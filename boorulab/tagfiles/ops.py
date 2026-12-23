"""The tag operations: the steps a :class:`~boorulab.tagfiles.TagPipeline` is made of.

This is the extension point. Each op is a small pydantic model registered by its ``op``
name (:func:`register_op`), so a pipeline of declarative ops saves to JSON and renders as
a form, while a callback op (``map_tag``, ``map_post``, ...) holds Python code and works
everywhere except in a saved profile. An op says which tier it runs in -- per distinct
tag, as a source of added tags, per post, per entry, the separator, or the joined line --
and implements that tier's hook; :mod:`boorulab.tagfiles.pipeline` runs them.

The ops live by tier: :mod:`.opbase` (the base class and registry), :mod:`.choose_ops`
(which tags), :mod:`.text_ops` (how each is written) and :mod:`.line_ops` (posts, entries
and the line). Here are the functional spellings a recipe uses (``prefix("@",
category="artist")`` rather than ``Prefix(text="@", category=("artist",))``), each
documented by its op, and the readers for files of tags to drop or rename.

Ops hold the site's words -- category and rating names -- as text; they are resolved
through the context's site when a pipeline runs, and checked against a site by
:meth:`TagOp.check` before a run.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import polars as pl

from ..errors import ConfigError
from .opbase import (
    ALL_RATINGS,
    OPS,
    Category,
    TagOp,
    _cats,
    register_op,
    tag_matches,
    tag_op_rows,
)
from .choose_ops import (
    Categories,
    Dedupe,
    Drop,
    DropWhere,
    Limit,
    MinGlobalCount,
    Rename,
    SetCategory,
    Shuffle,
)
from .text_ops import (
    DropQualifier,
    Escape,
    MapTag,
    MapText,
    PROMPT_ESCAPES,
    Prefix,
    RatingTag,
    StripParentheses,
    Suffix,
    TagInfo,
    UnderscoresToSpaces,
)
from .line_ops import Append, Join, MapEach, MapLine, MapPost, Prepend, Replace, ReplaceInLine
from ..i18n import msg
from ..text_input import ENCODING


# ---------------------------------------------------- the functional spelling

# A recipe reads better as `prefix("@", category="artist")` than as a model
# constructor, and a GUI never sees these: it builds the models from JSON.


def categories(*names: str, reorder: bool = True, topical: bool = False) -> Categories:
    """A :class:`Categories` op: keep only these categories' tags, in this order unless ``reorder``
    is off; ``topical`` leaves out what describes the file rather than its subject."""
    return Categories(names=names, reorder=reorder, topical=topical)


def escape(chars: str = "comfyui", category: str | None = None) -> Escape:
    """``escape("comfyui")``, ``escape("a1111")`` or the characters themselves."""
    return Escape(chars=PROMPT_ESCAPES.get(chars, chars), category=_cats(category))


def drop(*names: str, wildcards: bool = True) -> Drop:
    """A :class:`Drop` op: leave out these tags; ``*`` is a wildcard unless ``wildcards`` is off."""
    return Drop(names=names, wildcards=wildcards)


def drop_where(expr: pl.Expr) -> DropWhere:
    """A :class:`DropWhere` op: leave out the tags ``expr`` is true for, over the tag table."""
    return DropWhere(expr=expr)


def min_global_count(
    count: int, *, exempt: Iterable[str] = (), exempt_categories: Iterable[str] = ()
) -> MinGlobalCount:
    """A :class:`MinGlobalCount` op: leave out tags on fewer than ``count`` posts across the site,
    but for those exempt."""
    return MinGlobalCount(
        count=count, exempt=tuple(exempt), exempt_categories=tuple(exempt_categories)
    )


def set_category(names: Iterable[str], category: str) -> SetCategory:
    """A :class:`SetCategory` op: treat these tags as being in ``category``."""
    return SetCategory(names=tuple(names), category=category)


def rename(mapping: Mapping[str, str] | str | os.PathLike[str]) -> Rename:
    """A mapping, or a path to a file of ``old,new`` lines."""
    if not isinstance(mapping, Mapping):
        mapping = read_rename_file(mapping)
    return Rename(mapping=dict(mapping))


def underscores_to_spaces(category: str | Sequence[str] | None = None) -> UnderscoresToSpaces:
    """An :class:`UnderscoresToSpaces` op: write the tags with spaces, in ``category`` or all."""
    return UnderscoresToSpaces(category=_cats(category))


def strip_parentheses(category: str | Sequence[str] | None = None) -> StripParentheses:
    """A :class:`StripParentheses` op: write the tags without their ``(`` and ``)``:
    ``3d_(artwork)`` as ``3d_artwork``."""
    return StripParentheses(category=_cats(category))


def drop_qualifier(category: str | Sequence[str] | None = None) -> DropQualifier:
    """A :class:`DropQualifier` op: write the tags without a trailing disambiguator:
    ``3d_(artwork)`` as ``3d``."""
    return DropQualifier(category=_cats(category))


def prefix(text: str, category: str | Sequence[str] | None = None) -> Prefix:
    """A :class:`Prefix` op: write ``text`` before each tag, in ``category`` or all."""
    return Prefix(text=text, category=_cats(category))


def suffix(text: str, category: str | Sequence[str] | None = None) -> Suffix:
    """A :class:`Suffix` op: write ``text`` after each tag, in ``category`` or all."""
    return Suffix(text=text, category=_cats(category))


def map_text(expr: pl.Expr) -> MapText:
    """A :class:`MapText` op: rewrite each tag's text with a polars expression over ``text``."""
    return MapText(expr=expr)


def map_tag(fn: Callable[[TagInfo], str | None]) -> MapTag:
    """A :class:`MapTag` op: rewrite each distinct tag with a Python function; None drops it."""
    return MapTag(fn=fn)


def rating_tag(*codes: str) -> RatingTag:
    """The post's rating as a tag: ``rating_tag()`` for every rating, or some by the
    site's codes or names -- ``rating_tag("safe", "q")``."""
    return RatingTag(codes=codes)


def prepend(*templates: str) -> Prepend:
    """A :class:`Prepend` op: add entries before a post's tags, from name templates."""
    return Prepend(templates=templates)


def append(*templates: str) -> Append:
    """An :class:`Append` op: add entries after a post's tags, from name templates."""
    return Append(templates=templates)


def dedupe() -> Dedupe:
    """A :class:`Dedupe` op: keep the first of each repeated entry in a post's line."""
    return Dedupe()


def limit(n: int) -> Limit:
    """A :class:`Limit` op: keep a post's first ``n`` entries."""
    return Limit(n=n)


def shuffle(seed: int = 0, *, keep_first: int = 0) -> Shuffle:
    """A :class:`Shuffle` op: shuffle each post's entries with ``seed``, keeping the first
    ``keep_first`` in place."""
    return Shuffle(seed=seed, keep_first=keep_first)


def map_post(fn: Callable[[list[str], dict], Any]) -> MapPost:
    """A :class:`MapPost` op: rewrite each post's list of entries with a Python function."""
    return MapPost(fn=fn)


def replace(old: str, new: str = "") -> Replace:
    """A :class:`Replace` op: replace ``old`` with ``new`` in each entry."""
    return Replace(old=old, new=new)


def map_each(expr: pl.Expr) -> MapEach:
    """A :class:`MapEach` op: rewrite each entry with a polars expression over its text."""
    return MapEach(expr=expr)


def join(sep: str) -> Join:
    """A :class:`Join` op: join a post's entries with ``sep`` into its line."""
    return Join(sep=sep)


def replace_in_line(old: str, new: str = "") -> ReplaceInLine:
    """A :class:`ReplaceInLine` op: replace ``old`` with ``new`` in the joined line."""
    return ReplaceInLine(old=old, new=new)


def map_line(expr: pl.Expr) -> MapLine:
    """A :class:`MapLine` op: rewrite each joined line with a polars expression."""
    return MapLine(expr=expr)


def read_rename_file(path: str | os.PathLike[str]) -> dict[str, str]:
    """A file of renames: one ``old,new`` per line."""
    mapping = {}
    for number, line in enumerate(Path(path).read_text(encoding=ENCODING).splitlines(), 1):
        if not line.strip():
            continue
        old, _, new = line.strip().partition(",")
        if not old.strip() or not new.strip():
            raise ConfigError(
                msg(
                    "{path}:{number}: expected 'old,new', got {line!r}",
                    path=path,
                    number=number,
                    line=line,
                ),
                field_path=("rename",),
                input_value=line,
            )
        mapping[old.strip()] = new.strip()
    return mapping


def read_tag_list(path: str | os.PathLike[str]) -> tuple[str, ...]:
    """A file of tags: one per line; blank lines and ``#`` comments are skipped."""
    lines = Path(path).read_text(encoding=ENCODING).splitlines()
    names = (line.split("#", 1)[0].strip() for line in lines)
    return tuple(dict.fromkeys(n for n in names if n))


def _document_shortcuts() -> None:
    """Give each shortcut its op's docstring -- ``prefix`` says what ``Prefix`` says --
    so ``help()`` on either answers, and the text is written once."""
    for entry in OPS:
        shortcut = globals().get(entry.name)
        if callable(shortcut) and not (shortcut.__doc__ or "").strip():
            shortcut.__doc__ = entry.cls.__doc__


_document_shortcuts()


__all__ = [
    "ALL_RATINGS",
    "Append",
    "append",
    "Categories",
    "Category",
    "categories",
    "Dedupe",
    "dedupe",
    "Drop",
    "drop",
    "drop_qualifier",
    "drop_where",
    "DropQualifier",
    "DropWhere",
    "Escape",
    "escape",
    "Join",
    "join",
    "Limit",
    "limit",
    "map_each",
    "map_line",
    "map_post",
    "map_tag",
    "map_text",
    "MapEach",
    "MapLine",
    "MapPost",
    "MapTag",
    "MapText",
    "min_global_count",
    "MinGlobalCount",
    "OPS",
    "PROMPT_ESCAPES",
    "Prefix",
    "prefix",
    "Prepend",
    "prepend",
    "rating_tag",
    "RatingTag",
    "read_rename_file",
    "read_tag_list",
    "register_op",
    "Rename",
    "rename",
    "Replace",
    "replace",
    "replace_in_line",
    "ReplaceInLine",
    "set_category",
    "SetCategory",
    "Shuffle",
    "shuffle",
    "strip_parentheses",
    "StripParentheses",
    "Suffix",
    "suffix",
    "tag_matches",
    "tag_op_rows",
    "TagInfo",
    "TagOp",
    "underscores_to_spaces",
    "UnderscoresToSpaces",
]
