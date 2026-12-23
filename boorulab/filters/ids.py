"""Explicit id and md5 allow/deny lists.

``only_ids`` and ``skip_ids`` take the values themselves. ``in_lists`` and
``not_in_lists`` take post lists by name (or a file's path), read when a search runs.
See :mod:`boorulab.lists`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable, Sequence

import polars as pl

from ..registry import POST, FieldSpec, FilterContext, FilterSpec, register_filter
from ..i18n import msg
from ..text_input import ENCODING


def load_id_file(path: str | os.PathLike[str]) -> tuple[str, ...]:
    """Read one id or md5 per line, ignoring blanks and duplicates."""
    seen: dict[str, None] = {}
    for line in Path(path).read_text(encoding=ENCODING, errors="replace").splitlines():
        value = line.strip()
        if value:
            seen.setdefault(value, None)
    return tuple(seen)


def _split_ids(values: Iterable) -> tuple[list[int], list[str]]:
    """Partition a mixed list into numeric post ids and md5 hex strings."""
    numeric: list[int] = []
    hexes: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text:
            continue
        if text.isdigit():
            numeric.append(int(text))
        else:
            hexes.append(text.lower())
    return numeric, hexes


def _membership(values: Sequence) -> pl.Expr:
    """Match on id or md5 without the caller having to say which they used."""
    numeric, hexes = _split_ids(values)
    expr: pl.Expr | None = None
    if numeric:
        expr = pl.col("id").is_in(numeric)
    if hexes:
        term = pl.col("md5").is_in(hexes)
        expr = term if expr is None else (expr | term)
    return pl.lit(False) if expr is None else expr


class _IdListFilter(FilterSpec):
    """Shared identity rules for the id/md5 allow and deny lists.

    Two things the default handling gets wrong for these. Ids are integers everywhere
    else in the library -- ``PostSet.ids()`` and ``History.obtained()`` both return
    ints -- so a list must accept them without the caller stringifying it first. And
    once both forms are accepted, the default ``normalise`` would give ``1`` and
    ``"1"`` different cache keys, so two queries meaning exactly the same thing would
    not share a cached frame. Canonicalising here fixes both at once, and makes the key
    order-independent as well, which is right for what is really a set membership test.
    """

    def normalise(self, value: Any) -> tuple[str, tuple, tuple]:
        numeric, hexes = _split_ids(value)
        return ("ids", tuple(sorted(numeric)), tuple(sorted(hexes)))


@register_filter
class OnlyIds(_IdListFilter):
    """Only these posts: post ids or md5 hashes to restrict the result to."""

    entity = POST
    name = "only_ids"
    column = "id"
    cost = 70
    honours_missing = False
    field = FieldSpec(
        annotation=tuple,
        label="Only these posts",
        help="Post ids or md5 hashes to restrict the result to.",
        widget="idlist",
    )

    def expr(self, value: Sequence, ctx: FilterContext) -> pl.Expr:
        return _membership(value)

    def describe(self, value: Any) -> str:
        return msg("only_ids ({n} entries)", n=len(value))


@register_filter
class SkipIds(_IdListFilter):
    """Skip these posts: post ids or md5 hashes to exclude, e.g. things already downloaded."""

    entity = POST
    name = "skip_ids"
    column = "id"
    cost = 71
    honours_missing = False
    field = FieldSpec(
        annotation=tuple,
        label="Skip these posts",
        help="Post ids or md5 hashes to exclude, e.g. things already downloaded.",
        widget="idlist",
    )

    def expr(self, value: Sequence, ctx: FilterContext) -> pl.Expr:
        return ~_membership(value)

    def describe(self, value: Any) -> str:
        return msg("skip_ids ({n} entries)", n=len(value))


class _ListFilter(FilterSpec):
    """Membership of post lists, read from their files when the search runs.

    A cached result is keyed on each file's path and last change, so editing a list
    makes the next search read it again rather than reuse what the old one matched.
    """

    entity = POST
    column = "id"
    honours_missing = False

    def normalise(self, value: Any) -> tuple[str, tuple]:
        from ..lists import signature

        return ("lists", tuple(sorted(signature(str(v)) for v in value)))

    def _entries(self, value: Any) -> list[str]:
        from ..lists import read_list

        entries: list[str] = []
        for name in value:
            entries.extend(read_list(str(name)))
        return entries

    def describe(self, value: Any) -> str:
        return msg("{name} {value}", name=self.name, value=sorted(map(str, value)))


@register_filter
class InLists(_ListFilter):
    """Only posts in these lists: post lists by name (files of ids or md5s kept in the config
    folder's lists) or a text file's path. Edit the file and the next search follows.

    The value is groups (:func:`boorulab._registry.term_groups`): a post must be in some list
    of every group, so ``list:a,b`` is either list and ``list:a list:b`` is both.
    """

    name = "in_lists"
    cost = 72
    field = FieldSpec(
        # Names, or groups of names (term_groups): a post in some list of every group.
        annotation=tuple[str | tuple[str, ...], ...],
        label="Only posts in these lists",
        help="Post lists by name (files of ids or md5s kept in the config folder's "
        "lists) or a text file's path. A post in any of them is kept. Edit the file, "
        "and the next search follows.",
        widget="lists",
    )

    def normalise(self, value: Any) -> tuple[str, tuple]:
        from .._registry import term_groups
        from ..lists import signature

        return (
            "lists",
            tuple(
                sorted(
                    tuple(sorted(signature(str(v)) for v in group)) for group in term_groups(value)
                )
            ),
        )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        from .._registry import term_groups

        every = pl.lit(True)
        for group in term_groups(value):
            every = every & _membership(self._entries(group))
        return every

    def describe(self, value: Any) -> str:
        from .._registry import describe_groups, term_groups

        return describe_groups("in_lists", term_groups(value))


@register_filter
class NotInLists(_ListFilter):
    """Leave out posts in these lists: post lists by name, or a text file's path: posts in any of
    them are left out, as with a list of posts already saved or rejected."""

    name = "not_in_lists"
    cost = 73
    field = FieldSpec(
        annotation=tuple,
        label="Leave out posts in these lists",
        help="Post lists by name, or a text file's path. Posts in any of them are left "
        "out, as with a list of posts already saved or rejected.",
        widget="lists",
    )

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        return ~_membership(self._entries(value))
