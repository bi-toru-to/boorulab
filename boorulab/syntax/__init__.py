"""Booru search syntax: ``forest -night ~cat ~dog score:>=50 order:score``, both ways.

:func:`parse` reads what a person types into a booru's search box and returns the
:class:`~boorulab.Query` it means, the terms it understood (what a UI shows as chips)
and anything it could not use. :func:`format` writes a query back as that text. The two
are inverses on everything the syntax can say, so a search box, a row of chips and a
query in JSON are three views of one value. :func:`boorulab.api.search.translate` goes
the other way, from a query to one site's own search.

What a term means:

* ``tag`` requires it, ``-tag`` excludes it, ``~a ~b`` requires one of them. ``*`` is a
  wildcard, as in a query's ``require``.
* A **metatag** is ``key:value``, where the key is registered in :data:`METATAGS`:
  ``rating:safe``, ``score:>=50``, ``date:2020..2021``, ``type:png``, ``order:score``.
  Ranges are written ``>=x``, ``<=x``, ``>x``, ``<x``, ``x..y``, ``x..``, ``..y`` or ``x``.
* **Any filter** can be written by its name: ``min_up_ratio:0.9``, ``has_source:false``,
  with ``"..."`` around a value that has spaces. A filter registered later is
  therefore writable with no edit here.
* **Shaping** is written by the operation's name with ``;``-separated parameters:
  ``limit_per:group=artist;n=3``.

A key that is neither a metatag nor a filter is part of a tag (``re:zero`` is a tag).

Tokens and results are in :mod:`.terms`, the metatags in :mod:`.metatags`; this module
reads and writes search text.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Mapping

from ..errors import ConfigError
from ..registry import POST, REGISTRY
from .terms import MAX_GROUPS, Parsed, Problem, Term, _State, _quote, _tokens, _unquote
from .metatags import METATAGS, Metatag, ORDERS, range_metatag, register_metatag
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..options.query import QueryBase
    from .._registry import Registry

__all__ = [
    "catalog",
    "expand_aliases",
    "format",
    "Metatag",
    "METATAGS",
    "ORDERS",
    "parse",
    "Parsed",
    "Problem",
    "range_metatag",
    "register_metatag",
    "Term",
]


# ---------------------------------------------------------------------------- parsing


def _shapers() -> Registry:
    from ..shaping import SHAPERS

    return SHAPERS


def expand_aliases(text: str, aliases: Mapping[str, str] | None) -> tuple[str, list[Problem]]:
    """``text`` with its aliases replaced by the search text they stand for, and a note
    per replacement. An alias is a word (``sfw``) or a metatag value (``rating:general``,
    standing for ``rating:safe``); a metatag value is replaced inside a list too
    (``rating:general,questionable``). ``-word`` and ``~word`` apply to each term a word
    stands for, so a word can be a set of tags: ``-myblacklist`` leaves out every one of
    them, ``~myblacklist`` takes any of them. A word whose terms carry their own ``-`` or
    ``~`` cannot take another, and is said so. A word's text is not read for words again, so a word
    may
    name itself (``forest`` for ``forest -night``); its metatag values are, so ``sfw``
    for ``rating:general`` meets a site's own ``rating:general``. See
    :mod:`boorulab.aliases`."""
    if not aliases:
        return text, []
    known = {k.lower(): v for k, v in aliases.items()}
    out: list[str] = []
    problems: list[Problem] = []
    for token in _tokens(text or ""):
        prefix = token[0] if token[:1] in ("-", "~") and len(token) > 1 else ""
        body = token[len(prefix) :]
        stands = known.get(body.lower())
        if stands is not None:
            parts = _tokens(stands)
            if prefix and any(p[:1] in ("-", "~") for p in parts):
                problems.append(
                    Problem(
                        token,
                        msg(
                            "{token}: {body} stands for {stands!r}, whose terms carry their own - or ~, so {prefix} cannot apply to them; write them out",
                            token=token,
                            body=body,
                            stands=stands,
                            prefix=prefix,
                        ),
                    )
                )
                continue
            # A prefix applies to each term: -set leaves every one out, ~set takes any.
            parts = [prefix + p for p in parts] if prefix else parts
            problems.append(
                Problem(
                    token,
                    msg("{token} stands for {parts}", token=token, parts=" ".join(parts)),
                    "info",
                )
            )
            for part in parts:
                out.append(_values(known, part, problems))
            continue
        out.append(_values(known, token, problems))
    return " ".join(out), problems


def _values(known: Mapping[str, str], term: str, problems: list[Problem]) -> str:
    """``term`` with each value of its metatag list read through the value aliases."""
    prefix = term[0] if term[:1] in ("-", "~") and len(term) > 1 else ""
    key, colon, raw = term[len(prefix) :].partition(":")
    if not (colon and raw) or raw.startswith('"'):
        return term
    values = raw.split(",")
    swapped = [_value_alias(known, key, v) for v in values]
    if swapped == values:
        return term
    replaced = f"{prefix}{key}:{','.join(swapped)}"
    problems.append(
        Problem(term, msg("{term} reads as {replaced}", term=term, replaced=replaced), "info")
    )
    return replaced


def _value_alias(known: Mapping[str, str], key: str, value: str) -> str:
    """``value`` of a ``key:`` term, or what its alias ``key:value`` names for the same
    metatag; an alias standing for anything else applies to the whole term only."""
    stands = known.get(f"{key.lower()}:{value.lower()}")
    parts = _tokens(stands) if stands else []
    if len(parts) == 1 and parts[0].lower().startswith(f"{key.lower()}:"):
        return parts[0].split(":", 1)[1]
    return value


def parse(text: str, site: Site | None = None, aliases: Mapping[str, str] | None = None) -> Parsed:
    """Read booru search text into a query. Never raises for what was typed: a term it
    cannot use becomes a :class:`Problem` and is left out, so a search box can count
    while the user is still typing. ``aliases`` -- words and metatag values standing for
    search text (:func:`expand_aliases`) -- default to the site's own
    (:meth:`~boorulab.sites.Site.aliases`, such as another site's rating words); pass
    ``{}`` for none."""
    from ..filters.tags import parse_tag_groups

    state = _State(site)
    if aliases is None:
        aliases = site.aliases() if site is not None else {}
    text, said = expand_aliases(text or "", aliases)
    state.problems += said
    tokens = _tokens(text)
    terms = []
    for at, word in enumerate(tokens):
        if word == "|":
            state.problems.append(_bar(tokens, at))
        elif (term := _read_token(word, state, parse_tag_groups)) is not None:
            terms.append(term)
    _combine(state)
    values = dict(state.values)
    if state.shape:
        values["shape"] = state.shape
    query, problems = _validated(values, state.problems)
    return Parsed(text=text or "", query=query, terms=terms, problems=problems)


def _bar(tokens: list[str], at: int) -> Problem:
    """What to say of a ``|`` on its own: it is no tag, and not how the search box asks
    for either of two tags. The message writes the tags beside it the way that does."""
    beside = [t.lstrip("~") for t in tokens[max(at - 1, 0) : at] + tokens[at + 1 : at + 2]]
    tags = [t for t in beside if t and t != "|" and ":" not in t and not t.startswith("-")]
    either = " ".join(f"~{tag}" for tag in tags) if len(tags) == 2 else "~forest ~river"
    return Problem(
        "|",
        msg(
            "| is not read as 'or' here; for either of two tags put ~ before each: {either}",
            either=either,
        ),
    )


def _read_token(token: str, state: _State, groups: Callable) -> Term | None:
    """One term of the search read into ``state``: its chip, or None when it is left
    out (a problem says why, unless it is empty)."""
    negated = token.startswith("-") and len(token) > 1
    any_of = token.startswith("~") and len(token) > 1
    body = token[1:] if (negated or any_of) else token
    key, colon, raw = body.partition(":")
    name = key.lower().replace("-", "_")
    if (
        colon
        and not raw
        and (METATAGS.find(name) or name in REGISTRY.names(POST) or name in _shapers())
    ):
        state.problems.append(Problem(token, msg("{token} needs a value", token=token), "info"))
        return None
    if colon and raw and any_of and (METATAGS.find(name) or name in REGISTRY.names(POST)):
        # Read as a tag it would search for one literally named "list:a": say so instead.
        state.problems.append(
            Problem(
                token,
                msg(
                    "{token}: ~ takes one of several tags; a metatag takes several values itself, separated by commas (e.g. {name}:a,b)",
                    token=token,
                    name=name,
                ),
            )
        )
        return None
    if colon and raw and not any_of:
        try:
            term = _keyed_term(token, name, _unquote(raw), negated, state, groups)
        except (ValueError, ConfigError) as exc:
            state.problems.append(
                Problem(
                    token,
                    msg("{token}: {exc}", token=token, exc=exc),
                    field_path=getattr(exc, "field_path", ()),
                )
            )
            return None
        if term is not None:
            return term
    return _tag_term(token, body.lower(), negated, any_of, state)


def _keyed_term(
    token: str, name: str, value: str, negated: bool, state: _State, groups: Callable
) -> Term | None:
    """A metatag, filter or shaping term; None when ``name`` is none of them, so the
    term is a tag (``re:zero``)."""
    meta = METATAGS.find(name)
    if meta is not None:
        meta.read(value, negated, state, token)
        return Term(
            token,
            "order" if meta.name == "order" else "meta",
            meta.fields,
            _label(meta.name, token, negated),
            meta.name,
        )
    if name in REGISTRY.names(POST):
        if negated:
            raise ConfigError(msg("write the filter's other value instead of '-'"))
        _read_filter(name, value, state, token, groups)
        return Term(token, "filter", (name,), f"{name.replace('_', ' ')}: {value}", name)
    if name in _shapers():
        if negated:
            raise ConfigError(msg("a shaping step cannot be negated"))
        state.shape.append(_read_shape(name, value))
        return Term(token, "shape", ("shape",), _shape_label(name, value), name)
    return None


def _tag_term(token: str, tag: str, negated: bool, any_of: bool, state: _State) -> Term | None:
    """A tag to require, exclude or take as one of several."""
    if not tag or tag in {"-", "~"}:
        return None
    if negated and tag.startswith("~"):
        state.problems.append(Problem(token, msg("-~ is not supported; exclude each tag")))
        return None
    if negated:
        state.exclude.append((tag,))
        return Term(token, "exclude", ("exclude",), tag, tag)
    if any_of:
        state.any_of.append(tag)
        return Term(token, "any", ("require",), tag, tag)
    state.require = [group + (tag,) for group in state.require]
    return Term(token, "tag", ("require",), tag, tag)


#: A chip lists at most this many values; past it, it says how many.
CHIP_VALUES = 4


def _label(name: str, token: str, negated: bool) -> str:
    body = token[1:] if negated else token
    key, _, raw = body.partition(":")
    raw = _unquote(raw)
    values = [v for v in raw.split(",") if v.strip()]
    if len(values) > CHIP_VALUES and ".." not in raw:
        return f"{'not ' if negated else ''}{name}: {len(values):,} values"
    for op, sign in ((">=", "≥ "), ("<=", "≤ "), (">", "> "), ("<", "< ")):
        if raw.startswith(op):
            return f"{name} {sign}{raw[len(op) :]}"
    return f"{'not ' if negated else ''}{name}: {raw.replace('..', ' to ')}"


def _read_filter(name: str, raw: str, state: _State, term: str, groups: Callable) -> None:
    from ..options.query import as_query_dict, coerce_text

    spec = REGISTRY.get(POST, name)
    if spec.bridges_to:
        state.set(name, as_query_dict(raw, spec.bridges_to), term)
    elif name in ("require", "exclude"):
        parsed = list(groups(raw))
        if name == "exclude":
            state.exclude.extend(parsed)
        else:
            state.require = [a + b for a in state.require for b in parsed] or state.require
    else:
        state.set(name, coerce_text(spec, raw), term)


def _read_shape(op: str, raw: str) -> dict[str, Any]:
    """``name=value;...``; a first part with no ``=`` is the step's first setting, so
    ``top_percent:0.1`` and ``one_per_pool:first`` say the one that matters."""
    params: dict[str, Any] = {"op": op}
    first = next(iter(_shapers().get(op).fields), None)
    for index, part in enumerate(raw.split(";")):
        if not part.strip():
            continue
        key, sep, value = part.partition("=")
        if not sep and index == 0 and first is not None:
            key, value = first, part
        elif not sep:
            raise ConfigError(msg("expected name=value in {part!r}", part=part))
        params[key.strip()] = value.strip()
    return params


def _shape_label(op: str, raw: str) -> str:
    """The chip: the step's label, in the user's language, and what was written."""
    from ..i18n import Message

    spec = _shapers().get(op)
    return msg(
        "{step}: {values}",
        step=Message(getattr(spec, "label", "") or op),
        values=raw.replace(";", ", "),
    )


def _combine(state: _State) -> None:
    """Fold plain, ``~`` and ``require:`` terms into one ``require`` value."""
    require = state.require
    if state.any_of:
        require = [group + (alt,) for group in require for alt in state.any_of]
    require = [g for g in require if g]
    if len(require) > MAX_GROUPS:
        state.problems.append(
            Problem(
                "~",
                msg(
                    "the alternatives multiply out to {n} groups; at most {max_groups} are allowed",
                    n=len(require),
                    max_groups=MAX_GROUPS,
                ),
                field_path=("require",),
            )
        )
        require = []
    if require:
        state.values["require"] = " | ".join(", ".join(g) for g in require)
    if state.exclude:
        state.values["exclude"] = " | ".join(", ".join(g) for g in state.exclude)


def _validated(
    values: dict[str, Any], problems: list[Problem]
) -> tuple[dict[str, Any], list[Problem]]:
    """Validate the assembled query, dropping each field pydantic rejects so the rest
    still counts."""
    from pydantic import ValidationError

    from ..options.query import query_data, query_model

    model = query_model(POST)
    problems = list(problems)
    while True:
        try:
            return query_data(model.model_validate(values)), problems
        except ValidationError as exc:
            bad = set()
            for error in exc.errors():
                loc = error.get("loc") or ("query",)
                bad.add(loc[0])
                problems.append(
                    Problem(
                        str(loc[0]),
                        msg("{loc}: {error}", loc=loc[0], error=error["msg"]),
                        field_path=tuple(loc),
                    )
                )
            kept = {k: v for k, v in values.items() if k not in bad}
            if kept == values:
                return {}, problems
            values = kept


# --------------------------------------------------------------------------- writing


def format(query: QueryBase | Mapping[str, Any], site: Site | None = None) -> str:
    """Write a query as booru search text that :func:`parse` reads back to it.

    ``query`` is a Query or its plain data. What only a JSON query can hold --
    ``.when()`` blocks, per-filter ``on_missing`` -- has no text form and raises.
    """
    from ..options.query import QueryBase, query_data

    data = query_data(query) if isinstance(query, QueryBase) else dict(query)
    for unsupported in ("scoped", "on_missing"):
        if data.get(unsupported) not in (None, (), [], "keep"):
            raise ConfigError(
                msg("{unsupported} has no search-text form", unsupported=unsupported),
                field_path=(unsupported,),
            )
    data.pop("on_missing", None)
    data.pop("scoped", None)
    words: list[str] = []
    words += _write_require(data.pop("require", None))
    words += _write_exclude(data.pop("exclude", None))
    shape = data.pop("shape", None) or []
    for meta in METATAGS.in_order():
        if meta.write is not None and any(f in data for f in meta.fields):
            words += meta.write(data, site) or []
    for name in sorted(data):
        words.append(f"{name}:{_quote(_filter_text(data[name]))}")
    for op in shape:
        params = dict(op)
        name = params.pop("op")
        if not params:  # every setting at its default: the first one said, to read back
            spec = _shapers().get(name)
            first = next(iter(spec.fields), None)
            if first is not None and spec.fields[first].default is not None:
                params[first] = spec.fields[first].default
        words.append(f"{name}:" + _quote(";".join(f"{k}={v}" for k, v in params.items())))
    return " ".join(words)


def _write_require(text: str | None) -> list[str]:
    from ..filters.tags import parse_tag_groups

    if not text:
        return []
    groups = [list(g) for g in parse_tag_groups(text)]
    common = [t for t in groups[0] if all(t in g for g in groups[1:])]
    rest = [[t for t in g if t not in common] for g in groups]
    words = list(common)
    if len(groups) == 1:
        return words
    if all(len(r) == 1 for r in rest):
        return words + [f"~{r[0]}" for r in rest]
    return words + ["require:" + _quote(" | ".join(", ".join(r) for r in rest))]


def _write_exclude(text: str | None) -> list[str]:
    from ..filters.tags import parse_tag_groups

    if not text:
        return []
    groups = parse_tag_groups(text)
    if all(len(g) == 1 for g in groups):
        return [f"-{g[0]}" for g in groups]
    return ["exclude:" + _quote(" | ".join(", ".join(g) for g in groups))]


def _filter_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (set, frozenset)):
        return ",".join(sorted(map(str, value)))
    if isinstance(value, (list, tuple)):
        return ",".join(map(str, value))
    if isinstance(value, Mapping):
        from ..options.query import criteria_text

        return criteria_text(value)
    if isinstance(value, float):
        return repr(value)
    return str(value)


def catalog() -> list[dict[str, Any]]:
    """Every metatag with its fields and help: the search box's own documentation."""
    return [
        {"name": m.name, "aliases": list(m.aliases), "fields": list(m.fields), "help": m.help}
        for m in METATAGS.in_order()
    ]
