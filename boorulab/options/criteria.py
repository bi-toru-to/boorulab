"""Criteria text: a query written as ``name=value`` pairs -- on a command line, in a
spreadsheet of batches, in a filter that takes a query of its own (``in_pool``).

Pairs are separated by ``;``, list items by ``,``, and a query inside one is in
parentheses: ``categories=series; any_post=(require=cat; min_score=100)``.
:func:`parse_criteria` reads it and :func:`criteria_text` writes it, and the app writes it
the same way (``criteriaText``), so a value reads back as it was written.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from ..errors import ConfigError
from ..registry import REGISTRY
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..registry import FilterSpec


def coerce_text(spec: FilterSpec, raw: str) -> Any:
    """Turn a string -- a command-line value, a criteria string -- into a filter value."""
    from .._registry import plain_annotation

    annotation = plain_annotation(spec.field.annotation)
    if annotation is bool:
        return raw.strip().lower() not in {"0", "false", "no", "off"}
    if annotation in (frozenset, tuple):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        return frozenset(parts) if annotation is frozenset else tuple(parts)
    if annotation is int:
        return int(raw)
    if annotation is float:
        return float(raw)
    return raw


#: Query-level settings a criteria string may set, with how to read them.
_QUERY_LEVEL = {"sort_by": str, "top_n": int, "seed": int, "on_missing": str}


def split_criteria(text: str) -> list[str]:
    """Criteria text's ``name=value`` pairs: split on ``;`` outside parentheses, so a
    query inside one -- ``any_post=(require=cat; min_score=100)`` -- stays whole. Text
    in parentheses as a whole is read as what is inside them."""
    text = _unwrapped(text.strip())
    parts, depth, start = [], 0, 0
    for at, char in enumerate(text):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == ";" and depth == 0:
            parts.append(text[start:at])
            start = at + 1
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def _unwrapped(text: str) -> str:
    """``(a; b)`` as ``a; b`` -- only when the first parenthesis closes at the end."""
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        for at, char in enumerate(text):
            depth += {"(": 1, ")": -1}.get(char, 0)
            if depth == 0 and at < len(text) - 1:
                return text
        text = text[1:-1].strip()
    return text


def criteria_text(value: Mapping[str, Any]) -> str:
    """A nested query as the criteria text :func:`parse_criteria` reads back: ``name=value``
    pairs separated by ``; ``, lists by ``, ``, and a query inside one in parentheses --
    ``categories=series; any_post=(require=cat; min_score=100)``. The app writes the
    same (``criteriaText``)."""
    if set(value) == {"query", "at_least"}:  # frac_posts: the fraction, then its query
        return "; ".join(
            t
            for t in (
                f"at_least={_criteria_value(value['at_least'])}",
                criteria_text(value["query"]),
            )
            if t
        )
    return "; ".join(f"{key}={_criteria_value(v)}" for key, v in value.items())


def _criteria_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Mapping):
        return f"({criteria_text(value)})"
    if isinstance(value, (set, frozenset)):
        return ", ".join(sorted(map(str, value)))
    if isinstance(value, (list, tuple)):
        return ", ".join(map(str, value))
    if isinstance(value, float):
        # As JSON and the app write a number: 20, not 20.0.
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value)


def parse_criteria(text: str, entity: str) -> dict[str, Any]:
    """``"require=cat, solo; min_score=100"`` -> ``{"require": ..., "min_score": 100}``.

    How a nested query is written where only text is available: a command-line flag,
    a cell in a spreadsheet of batches. Pairs are separated by ``;``, so commas stay
    free for tag lists; keys may use ``-`` or ``_``.
    """
    out: dict[str, Any] = {}
    for part in split_criteria(text):
        key, sep, raw = part.partition("=")
        key = key.strip().replace("-", "_")
        if not sep or not key:
            raise ConfigError(msg("expected 'name=value' in {part!r}", part=part.strip()))
        if key in _QUERY_LEVEL:
            out[key] = _QUERY_LEVEL[key](raw.strip())
            continue
        out[key] = coerce_text(REGISTRY.get(entity, key), raw.strip())
    return out


__all__ = ["coerce_text", "criteria_text", "parse_criteria", "split_criteria"]
