"""Contribution points: registries an extension opens for other extensions to add to.

The library's own registries (filters, sites, stages, ...) are where an extension adds
to BooruLab. An extension that is itself made to be extended -- a catalogue of games to
play while a job runs, a list of pool layouts, of caption styles -- opens one more::

    from boorulab.extensions import contribution_point

    GAMES = contribution_point("games", "Games to play while a job runs")
    for game in GAMES: ...                         # what everyone added

and another extension adds to it, whichever of the two loads first::

    contribution_point("games").add({"name": "snake", "label": "Snake", "order": 20})

An entry is any object or dict with a ``name``; ``label``, ``help`` and ``order`` are
read when present. What an extension adds is listed under the point's name in Settings >
Extensions, and removed again if it fails to load, as with the built-in registries. The
app's catalog lists every point with its entries (``points``), so a web folder sees what
the Python side holds; the app has the same idea for its own pieces
(``app.openPoint`` in ``gui/static/js/core/app.js``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ._registry import Registry
from .errors import UsageError

__all__ = ["ContributionPoint", "POINTS", "contribution_point", "point_rows"]

_NAME = re.compile(r"^[a-z][a-z0-9_ -]{0,63}$")


def _field(entry: Any, key: str, default: Any = None) -> Any:
    if isinstance(entry, Mapping):
        return entry.get(key, default)
    return getattr(entry, key, default)


class ContributionPoint(Registry[Any]):
    """A registry an extension opened: entries by name, in ``order`` then name."""

    def __init__(self, name: str, description: str = "", owner: str | None = None) -> None:
        super().__init__(name)
        self.description = description
        self.owner = owner

    def add(self, spec: Any) -> Any:
        """Add an entry -- any object or dict with a ``name``; a second of the same name
        is refused."""
        name = _field(spec, "name")
        if not isinstance(name, str) or not name:
            raise UsageError(f"an entry of {self.kind!r} needs a 'name'")
        bucket = self._items.setdefault(None, {})
        if name in bucket:
            raise UsageError(self._duplicate_message(spec, bucket[name]))
        bucket[name] = spec
        return spec

    def names(self, entity: str | None = None) -> list[str]:
        return [_field(spec, "name") for spec in self.specs(entity)]

    def _order(self, spec: Any) -> tuple:
        order = _field(spec, "order", 50)
        return (order if isinstance(order, (int, float)) else 50, _field(spec, "name"))

    def _duplicate_message(self, spec: Any, existing: Any) -> str:
        return f"{self.kind} {_field(spec, 'name')!r} is already added"

    def row(self) -> dict[str, Any]:
        """The point and its entries, as the catalog lists them."""
        return {
            "name": self.kind,
            "description": self.description,
            "owner": self.owner,
            "entries": [
                {
                    "name": _field(e, "name"),
                    "label": str(_field(e, "label") or _field(e, "name")),
                    "help": str(_field(e, "help") or ""),
                    "order": _field(e, "order", 50),
                }
                for e in self
            ],
        }


#: Every point opened, by name.
POINTS: dict[str, ContributionPoint] = {}

#: BooruLab's own registries, by the name an extension sees them under in
#: :func:`boorulab.extensions.registries` (a test keeps the two equal): no point may take
#: one. Named here rather than read from there, which would make this module import the
#: loader that imports it.
CORE_REGISTRIES = frozenset(
    {
        "filters",
        "sites",
        "stages",
        "tag ops",
        "attributes",
        "parsers",
        "groupings",
        "shapers",
        "copy preferences",
        "combine rules",
        "metatags",
        "prompt syntaxes",
        "profile templates",
        "template filters",
        "operations",
        "agent tools",
        "file handlers",
        "extra tables",
        "suggestion sources",
        "settings",
    }
)

#: The extension being loaded, so a point knows who opened it (set by load_extensions).
_loading: list[str] = []


def contribution_point(name: str, description: str = "") -> ContributionPoint:
    """The point called ``name``, opened now if no one has yet -- so the extension that
    reads it and those that add to it may load in any order. The first call with a
    ``description`` names its owner."""
    if not isinstance(name, str) or not _NAME.match(name):
        raise UsageError(f"a contribution point's name is lower-case words: {name!r}")
    point = POINTS.get(name)
    if point is None:
        if name in CORE_REGISTRIES or name == "contribution points":
            raise UsageError(
                f"{name!r} is one of BooruLab's own registries; add to it "
                "directly, or open a point of another name"
            )
        point = POINTS[name] = ContributionPoint(name)
    if description and not point.description:
        point.description = description
        point.owner = _loading[-1] if _loading else None
    return point


def point_rows() -> list[dict[str, Any]]:
    """Every point with its entries, by name."""
    return [POINTS[name].row() for name in sorted(POINTS)]
