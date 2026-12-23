"""Suggestions while a search is typed: the sources the search box asks, in order.

As a word is typed in the app's search box, every registered source is asked and what
they say is shown: your aliases, the search terms (``rating:``, and once its colon is
typed, the site's ratings), then the tags. An extension adds a source of its own --
artists by their other names from an extra table, wiki titles, the folders of a
collection -- with :func:`register_suggester`::

    from boorulab.suggest import Suggester, register_suggester

    def artists(ctx):
        for name in ...:  # whatever the source reads, starting with ctx.word
            yield {"name": name, "category": "artist", "help": "also known as …"}

    register_suggester(Suggester("artists", artists, order=25, help="Artists by "
                                 "their other names"))

A source is given a :class:`SuggestContext` and returns suggestions: mappings with the
``name`` that replaces the word typed and, as wanted, ``category`` (its colour: a tag
category, ``alias`` or ``metatag``), ``post_count``, ``stands_for`` (what an alias
means), ``help`` and ``partial`` -- true when the name is to be typed on, as ``rating:``
is, so no space follows it. Sources are asked by ``order`` (the built-in ones are 10,
20 and 30); a name already suggested is not repeated, and a source that fails is logged
and skipped while the rest still answer. The app's client has the same idea for
sources that live in the browser (``app.registerSuggester`` in
``gui/static/js/core/app.js``); the catalog lists these (``suggesters``) so it can
place its own among them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from ._registry import Registry
from .syntax import METATAGS

__all__ = [
    "SUGGESTERS",
    "SuggestContext",
    "Suggester",
    "register_suggester",
    "suggest",
    "suggester_rows",
]

log = logging.getLogger(__name__)

#: How many search-term names one word is offered, before the tags.
_TERM_NAMES = 4


@dataclass(frozen=True)
class SuggestContext:
    """What a source is asked with: the ``word`` as typed (without a leading ``-`` or
    ``~``), how many suggestions are wanted, the site, the aliases a search reads, and
    the workspace of the database searched (``None`` for a source with none)."""

    word: str
    limit: int
    site: Any
    aliases: Mapping[str, str] = field(default_factory=dict)
    workspace: Any = None
    db: str | None = None

    @property
    def key(self) -> str | None:
        """The part before the word's first colon, if it has one: ``rating`` of
        ``rating:ex``."""
        return self.word.split(":", 1)[0].lower() if ":" in self.word else None


@dataclass(frozen=True)
class Suggester:
    """A source of suggestions: ``suggest(ctx)`` returns them (see the module)."""

    name: str
    suggest: Callable[[SuggestContext], Iterable[Mapping[str, Any]]]
    help: str = ""
    order: int = 50


class _SuggesterRegistry(Registry[Suggester]):
    def __init__(self) -> None:
        super().__init__("suggester")

    def _order(self, spec: Suggester) -> tuple:
        return (spec.order, spec.name)


#: Every source of suggestions. Add one with :func:`register_suggester`.
SUGGESTERS = _SuggesterRegistry()


def register_suggester(spec: Suggester) -> Suggester:
    return SUGGESTERS.add(spec)


def suggest(ctx: SuggestContext) -> list[dict[str, Any]]:
    """What every source suggests for ``ctx.word``, in their order, each name once and
    no more than ``ctx.limit``; each suggestion says its ``source``."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in SUGGESTERS.specs():
        try:
            found = [dict(item) for item in islice(source.suggest(ctx) or (), ctx.limit)]
        except Exception as exc:  # one source failing leaves the others' suggestions
            log.warning("suggestion source %s failed: %s", source.name, exc)
            continue
        for item in found:
            name = item.get("name")
            if not isinstance(name, str) or not name or name in seen:
                continue
            seen.add(name)
            out.append({**item, "source": source.name})
            if len(out) >= ctx.limit:
                return out
    return out


def suggester_rows() -> list[dict[str, Any]]:
    """Every source with its order and help, for the catalog."""
    return [{"name": s.name, "order": s.order, "help": s.help} for s in SUGGESTERS.specs()]


# ---------------------------------------------------------------------- built-in


def alias_suggestions(ctx: SuggestContext, limit: int = 3) -> list[dict[str, Any]]:
    """Your words that start with the word typed, each saying what it stands for."""
    needle = ctx.word.strip().lower()
    return [
        {"name": word, "category": "alias", "post_count": None, "stands_for": text}
        for word, text in sorted(ctx.aliases.items())
        if word.startswith(needle) and ":" not in word
    ][:limit]


def tag_suggestions(ctx: SuggestContext) -> list[dict[str, Any]]:
    """Tags whose names hold the word, most used first, with their category's name."""
    if ctx.workspace is None or (ctx.key is not None and METATAGS.find(ctx.key)):
        return []
    names = ctx.site.category_names()
    out = []
    for item in ctx.workspace.search_tags(ctx.word, limit=ctx.limit):
        item = dict(item)
        if isinstance(item.get("category"), int):
            item["category"] = names.get(int(item["category"]), "other")
        out.append(item)
    return out


def _terms(ctx: SuggestContext) -> list[dict[str, Any]]:
    """Search terms: their names as the word is begun (``ra`` -> ``rating:``), and
    the values a term takes once its colon is typed (``rating:e`` -> ``rating:explicit``;
    after a comma, the next value)."""
    if ctx.key is None:
        needle = ctx.word.lower()
        return [
            {"name": f"{m.name}:", "category": "metatag", "help": m.help, "partial": True}
            for m in METATAGS.in_order()
            if m.name.startswith(needle)
        ][:_TERM_NAMES]
    meta = METATAGS.find(ctx.key)
    if meta is None or meta.values is None:
        return []
    key, typed = ctx.word.split(":", 1)
    *given, last = typed.split(",")
    head = f"{key}:" + "".join(f"{g}," for g in given)
    last = last.lower()
    return [
        {"name": head + value, "category": "metatag", "help": meta.help}
        for value in meta.values(ctx.site)
        if value.lower().startswith(last) and value not in given
    ]


for _spec in (
    Suggester(
        "aliases",
        alias_suggestions,
        order=10,
        help="Your search aliases, saying what each stands for.",
    ),
    Suggester(
        "terms",
        _terms,
        order=20,
        help="Search terms such as rating: and, once the colon is typed, their values.",
    ),
    Suggester("tags", tag_suggestions, order=30, help="The database's tags, most used first."),
):
    register_suggester(_spec)
