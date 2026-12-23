"""What reading search text gives: the terms understood (a UI's chips), the problems
found, and the text's tokens -- quoted values kept whole.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable
from .._registry import plain_annotation
from ..registry import POST, REGISTRY
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


#: How many alternatives ``~`` terms and ``require:`` groups may multiply out to.
MAX_GROUPS = 64


@dataclass(frozen=True, slots=True)
class Term:
    """One understood term: what a UI shows as a chip.

    ``fields`` are the query fields it set, so a chip can open the control for them;
    ``kind`` is ``tag``, ``any`` (a ``~`` alternative), ``exclude``, ``meta``,
    ``filter`` (written by a filter's name), ``shape`` or ``order``.
    """

    text: str
    kind: str
    fields: tuple[str, ...]
    label: str
    key: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "kind": self.kind,
            "fields": list(self.fields),
            "label": self.label,
            "key": self.key,
        }


@dataclass(frozen=True, slots=True)
class Problem:
    """A term that could not be used, or was read in a way worth saying."""

    term: str
    message: str
    severity: str = "error"
    field_path: tuple[str | int, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "term": self.term,
            "message": self.message,
            "severity": self.severity,
            "field_path": list(self.field_path),
        }


@dataclass(slots=True)
class Parsed:
    """What :func:`parse` understood. ``query`` is plain data (``query_data`` form):
    the fields that were set, ready for ``Query.model_validate``."""

    text: str
    query: dict[str, Any]
    terms: list[Term] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(p.severity == "error" for p in self.problems)

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "query": self.query,
            "terms": [t.as_dict() for t in self.terms],
            "problems": [p.as_dict() for p in self.problems],
            "ok": self.ok,
        }


class _State:
    """The query being assembled while terms are read, plus what metatags need."""

    def __init__(self, site: Site | None) -> None:
        self.site = site
        self.values: dict[str, Any] = {}
        self.require: list[tuple[str, ...]] = [()]
        self.any_of: list[str] = []
        self.exclude: list[tuple[str, ...]] = []
        self.shape: list[dict[str, Any]] = []
        self.problems: list[Problem] = []

    def set(self, name: str, value: Any, term: str) -> None:
        if name in self.values and self.values[name] != value:
            self.problems.append(
                Problem(
                    term,
                    msg("{name} was already set; the later value is used", name=name),
                    "warning",
                    (name,),
                )
            )
        self.values[name] = value

    def add_to(self, name: str, items: Iterable[Any]) -> None:
        """Add to a set or list filter, in the container its field declares."""
        current = list(self.values.get(name) or ())
        merged = current + [i for i in items if i not in current]
        kind = plain_annotation(REGISTRY.get(POST, name).field.annotation)
        self.values[name] = tuple(merged) if kind is tuple else frozenset(merged)


_QUOTED = re.compile(r'(-?[~]?[A-Za-z_][\w-]*):"((?:[^"\\]|\\.)*)"')


def _tokens(text: str) -> list[str]:
    """Whitespace-separated terms; ``key:"a value"`` stays one term."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        match = _QUOTED.match(text, i)
        if match and (match.end() == n or text[match.end()].isspace()):
            out.append(match.group(0))
            i = match.end()
            continue
        j = i
        while j < n and not text[j].isspace():
            j += 1
        out.append(text[i:j])
        i = j
    return out


def _unquote(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return re.sub(r"\\(.)", r"\1", raw[1:-1])
    return raw


def _quote(raw: str) -> str:
    if raw and not any(c.isspace() or c == '"' for c in raw):
        return raw
    return '"' + raw.replace("\\", "\\\\").replace('"', '\\"') + '"'
