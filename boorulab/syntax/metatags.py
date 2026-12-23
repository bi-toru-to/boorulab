"""Metatags -- ``key:value`` terms such as ``rating:safe``, ``score:>=50``,
``order:score`` -- each reading its value into query fields and writing them back.
One registered later is readable and writable with no edit here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Mapping, cast
from .._registry import Registry
from ..errors import ConfigError
from ..registry import POST, REGISTRY
from .terms import Problem, _State, _quote
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


@dataclass(frozen=True)
class Metatag:
    """A ``key:value`` term and the query fields it stands for.

    ``read(value, negated, state, term)`` applies a term; ``write(values, site)`` claims
    the fields it can say from a query's values and returns its terms -- or ``None`` to
    leave them to a later metatag or to the generic ``name:value`` form. ``fields`` are
    the query fields it reads and writes, which is what a chip's control edits.
    ``values(site)``, when a term takes one of a few words, gives them, for the search
    box to suggest once ``name:`` is typed.
    """

    name: str
    fields: tuple[str, ...]
    help: str
    read: Callable[[str, bool, _State, str], None]
    write: Callable[[dict[str, Any], Any], list[str] | None] | None = None
    aliases: tuple[str, ...] = ()
    label: Callable[[str, bool], str] | None = None
    values: Callable[[Any], tuple[str, ...]] | None = None


class _MetatagRegistry(Registry[Metatag]):
    def __init__(self) -> None:
        super().__init__("metatag")
        self._aliases: dict[str, str] = {}

    def add(self, spec: Metatag) -> Metatag:
        super().add(spec)
        for alias in spec.aliases:
            self._aliases[alias] = spec.name
        return spec

    def find(self, key: str) -> Metatag | None:
        key = self._aliases.get(key, key)
        return self._items.get(None, {}).get(key)

    def in_order(self) -> tuple[Metatag, ...]:
        """In registration order: the order :func:`format` offers fields to them."""
        return tuple(self._items.get(None, {}).values())


#: Every metatag, by name. Add one with :func:`register_metatag`.
METATAGS = _MetatagRegistry()


def register_metatag(spec: Metatag) -> Metatag:
    return METATAGS.add(spec)


_RANGE = re.compile(r"^(>=|<=|>|<|=)?(.*)$")


def _number(kind: str) -> Callable[[str], Any]:
    if kind == "int":
        return lambda raw: int(raw)
    if kind == "float":
        return lambda raw: float(raw)
    if kind == "date":

        def date(raw: str) -> str:
            if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", raw):
                raise ConfigError(msg("expected YYYY, YYYY-MM or YYYY-MM-DD"))
            return raw

        return date
    if kind == "bytes":

        def size(raw: str) -> int:
            match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmg]?b?)", raw.lower())
            if not match:
                raise ConfigError(msg("expected a size such as 500kb or 2mb"))
            unit = {
                "": 1,
                "b": 1,
                "k": 1024,
                "kb": 1024,
                "m": 1024**2,
                "mb": 1024**2,
                "g": 1024**3,
                "gb": 1024**3,
            }[match.group(2)]
            return int(float(match.group(1)) * unit)

        return size
    if kind == "ratio":

        def ratio(raw: str) -> float:
            if ":" in raw:
                a, b = raw.split(":", 1)
                return float(a) / float(b)
            return float(raw)

        return ratio
    raise ConfigError(msg("unknown range kind {kind!r}", kind=kind))


def _show(value: Any, kind: str) -> str:
    if kind == "bytes":
        for unit, size in (("gb", 1024**3), ("mb", 1024**2), ("kb", 1024)):
            if value and value % size == 0:
                return f"{value // size}{unit}"
        return str(value)
    if isinstance(value, float):
        return repr(value)
    return str(value)


def range_metatag(  # noqa: C901 -- one branch per way a range is written
    name: str,
    low: str,
    high: str,
    kind: str,
    help: str,
    *,
    aliases: tuple[str, ...] = (),
    scale: float = 1,
    writes: bool = True,
) -> Metatag:
    """A metatag for a pair of min/max filters: ``score:>=50``, ``date:2020..2021``.

    ``scale`` multiplies what is typed (``mpixels`` is ``area`` in millions);
    ``writes=False`` makes a parse-only spelling.
    """
    convert = _number(kind)
    exact_ints = kind in ("int", "bytes")

    def value(raw: str) -> Any:
        try:
            number = convert(raw.strip())
        except (ValueError, ZeroDivisionError) as exc:
            plain = {
                "int": msg("{raw!r} is not a whole number", raw=raw),
                "float": msg("{raw!r} is not a number", raw=raw),
                "ratio": msg("{raw!r} is not a number or w:h", raw=raw),
            }.get(kind)
            raise ConfigError(plain or str(exc)) from None
        if scale != 1:
            number = number * scale
            if kind == "float" and REGISTRY.get(POST, low).field.annotation is int:
                number = int(round(number))
        return number

    def read(raw: str, negated: bool, state: _State, term: str) -> None:
        if negated:
            raise ConfigError(
                msg("a range cannot be negated; write {name}:<x or {name}:>x", name=name)
            )
        lo = hi = None
        if ".." in raw:
            a, b = raw.split("..", 1)
            lo = value(a) if a else None
            hi = value(b) if b else None
        else:
            op, rest = cast(re.Match, _RANGE.match(raw)).groups()  # the pattern matches any text
            number = value(rest)
            if op in (None, "="):
                lo = hi = number
            elif op == ">=":
                lo = number
            elif op == "<=":
                hi = number
            elif op == ">":
                lo = number + 1 if exact_ints else number
            else:
                hi = number - 1 if exact_ints else number
            if op in (">", "<") and not exact_ints:
                state.problems.append(
                    Problem(
                        term,
                        msg("'{op}' is read as '{op}=' for {name}", op=op, name=name),
                        "warning",
                        (low,),
                    )
                )
        if lo is not None:
            state.set(low, lo, term)
        if hi is not None:
            state.set(high, hi, term)

    def write(values: dict[str, Any], site: Site) -> list[str] | None:
        lo, hi = values.get(low), values.get(high)
        if lo is None and hi is None:
            return None
        values.pop(low, None)
        values.pop(high, None)
        if lo is not None and hi is not None:
            text = _show(lo, kind) if lo == hi else f"{_show(lo, kind)}..{_show(hi, kind)}"
        elif lo is not None:
            text = f">={_show(lo, kind)}"
        else:
            text = f"<={_show(hi, kind)}"
        return [f"{name}:{text}"]

    return Metatag(
        name=name,
        fields=(low, high),
        help=help,
        read=read,
        write=write if writes else None,
        aliases=aliases,
    )


def _split(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def set_metatag(
    name: str,
    keep: str,
    drop: str | None,
    help: str,
    *,
    aliases: tuple[str, ...] = (),
    lower: bool = True,
    values: tuple[str, ...] | None = None,
) -> Metatag:
    """A metatag for a set filter, with its negation in another (or none):
    ``type:png,jpg`` keeps, ``-type:swf`` drops."""

    def read(raw: str, negated: bool, state: _State, term: str) -> None:
        items = _split(raw.lower() if lower else raw)
        if not items:
            raise ConfigError(msg("expected one or more values, separated by commas"))
        if negated:
            if drop is None:
                raise ConfigError(msg("{name} cannot be negated", name=name))
            state.add_to(drop, items)
        else:
            state.add_to(keep, items)

    def write(values: dict[str, Any], site: Site) -> list[str] | None:
        out = []
        for target, sign in ((keep, ""), (drop, "-")):
            if target and values.get(target):
                joined = ",".join(sorted(map(str, values.pop(target))))
                out.append(f"{sign}{name}:{_quote(joined)}")
        return out or None

    return Metatag(
        name=name,
        fields=(keep,) + ((drop,) if drop else ()),
        help=help,
        read=read,
        write=write,
        aliases=aliases,
        values=None if values is None else (lambda site: values),
    )


def membership_metatag(
    name: str, keep: str, drop: str, help: str, *, aliases: tuple[str, ...] = ()
) -> Metatag:
    """A metatag for being in something a post can be in several of -- post lists,
    pools -- which works as tags do: ``list:a,b`` takes posts in either, ``list:a
    list:b`` posts in both, and ``-list:a`` leaves its posts out."""
    from .._registry import term_groups

    def read(raw: str, negated: bool, state: _State, term: str) -> None:
        items = _split(raw)
        if not items:
            raise ConfigError(msg("expected one or more names, separated by commas"))
        if negated:
            state.add_to(drop, items)
            return
        current = state.values.get(keep)
        # One term stays a plain tuple -- one group, as searches saved before held it.
        state.values[keep] = tuple(items) if not current else (*term_groups(current), tuple(items))

    def write(values: dict[str, Any], site: Site) -> list[str] | None:
        out = [
            f"{name}:{_quote(','.join(map(str, group)))}"
            for group in term_groups(values.pop(keep, None) or ())
        ]
        if values.get(drop):
            joined = ",".join(sorted(map(str, values.pop(drop))))
            out.append(f"-{name}:{_quote(joined)}")
        return out or None

    return Metatag(
        name=name, fields=(keep, drop), read=read, write=write, help=help, aliases=aliases
    )


def _rating_read(raw: str, negated: bool, state: _State, term: str) -> None:
    items = _split(raw.lower())
    if not items:
        raise ConfigError(msg("expected a rating"))
    site = state.site
    if site is not None:
        codes = [site.rating_code(item) for item in items]
        names = [site.rating_name(code) for code in codes]
    else:
        codes = names = items
    if negated:
        if site is None:
            raise ConfigError(msg("-rating: needs the site's ratings; give the query a site"))
        keep = [site.rating_name(c) for c in site.rating_codes() if c not in codes]
        current = state.values.get("ratings")
        state.values["ratings"] = (
            frozenset(keep) if current is None else frozenset(r for r in current if r in keep)
        )
    else:
        state.add_to("ratings", names)


def _rating_write(values: dict[str, Any], site: Site) -> list[str] | None:
    ratings = values.pop("ratings", None)
    if not ratings:
        return None
    if site is None:
        return [f"rating:{','.join(sorted(ratings))}"]
    codes = {site.rating_code(r) for r in ratings}
    every = list(site.rating_codes())
    names = [site.rating_name(c) for c in every if c in codes]
    left = [site.rating_name(c) for c in every if c not in codes]
    if len(left) == 1 and len(names) > 1:
        return [f"-rating:{left[0]}"]
    return [f"rating:{','.join(names)}"]


#: ``order:`` words, booru-style, and the query's ``sort_by`` each means.
ORDERS = {
    "score": "score_desc",
    "score_asc": "score_asc",
    "favcount": "fav_count_desc",
    "favcount_asc": "fav_count_asc",
    "date": "date_desc",
    "date_asc": "date_asc",
    "id": "id_asc",
    "id_desc": "id_desc",
    "pool": "pool_order",
    "random": "random",
}


_ORDER_WORDS = {sort: word for word, sort in ORDERS.items()}


def _order_read(raw: str, negated: bool, state: _State, term: str) -> None:
    from typing import get_args

    from ..options.query import SortBy

    word = raw.lower()
    sort = ORDERS.get(word) or (word if word in get_args(SortBy) else None)
    if sort is None or negated:
        raise ConfigError(msg("expected one of {choices}", choices=", ".join(ORDERS)))
    state.set("sort_by", sort, term)


def _order_write(values: dict[str, Any], site: Site) -> list[str] | None:
    sort = values.pop("sort_by", None)
    return [f"order:{_ORDER_WORDS.get(sort, sort)}"] if sort else None


def _int_setting(name: str) -> Callable:
    def read(raw: str, negated: bool, state: _State, term: str) -> None:
        if negated:
            raise ConfigError(msg("{name} cannot be negated", name=name))
        state.set(name, int(raw), term)

    return read


def _int_writer(key: str, name: str) -> Callable:
    def write(values: dict[str, Any], site: Site) -> list[str] | None:
        value = values.pop(name, None)
        return [f"{key}:{value}"] if value is not None else None

    return write


def _flag_metatag(name: str, words: Mapping[str, tuple[str, bool]], help: str) -> Metatag:
    """``status:``-style metatags: each word sets a toggle; ``-word`` sets it the other
    way where that is meaningful."""

    targets = tuple(dict.fromkeys(target for target, _ in words.values()))

    def read(raw: str, negated: bool, state: _State, term: str) -> None:
        if raw.lower() not in words:
            raise ConfigError(msg("expected one of {choices}", choices=", ".join(words)))
        target, value = words[raw.lower()]
        state.set(target, (not value) if negated else value, term)

    def write(values: dict[str, Any], site: Site) -> list[str] | None:
        out = []
        for negated in (False, True):
            for word, (target, value) in words.items():
                if target in values and values[target] is (value != negated):
                    values.pop(target)
                    out.append(f"{'-' if negated else ''}{name}:{word}")
        return out or None

    return Metatag(
        name=name,
        fields=targets,
        help=help,
        read=read,
        write=write,
        values=lambda site: tuple(words),
    )


for _spec in (
    Metatag(
        "rating",
        ("ratings",),
        "Keep these ratings, by the site's names or letters, e.g. "
        "rating:safe or rating:s,q. -rating:x drops one.",
        _rating_read,
        _rating_write,
        values=lambda site: tuple(r.name for r in site.ratings),
    ),
    range_metatag(
        "score", "min_score", "max_score", "int", "Score range, e.g. score:>=50 or score:10..100."
    ),
    range_metatag(
        "favcount",
        "min_fav_count",
        "max_fav_count",
        "int",
        "Favourites range, e.g. favcount:>=20.",
        aliases=("fav_count", "favs"),
    ),
    range_metatag(
        "date",
        "min_date",
        "max_date",
        "date",
        "Upload date, e.g. date:2020, date:>=2021-06 or date:2019..2020.",
    ),
    range_metatag("width", "min_width", "max_width", "int", "Width in pixels."),
    range_metatag("height", "min_height", "max_height", "int", "Height in pixels."),
    range_metatag(
        "area", "min_area", "max_area", "int", "width * height in pixels. mpixels: takes millions."
    ),
    range_metatag(
        "mpixels",
        "min_area",
        "max_area",
        "float",
        "Megapixels, e.g. mpixels:>=1.",
        scale=1_000_000,
        writes=False,
    ),
    range_metatag(
        "ratio",
        "min_aspect_ratio",
        "max_aspect_ratio",
        "ratio",
        "width / height, e.g. ratio:>=1 or ratio:16:9.",
    ),
    range_metatag(
        "filesize", "min_file_size", "max_file_size", "bytes", "File size, e.g. filesize:<=2mb."
    ),
    range_metatag(
        "duration",
        "min_duration",
        "max_duration",
        "float",
        "Video length in seconds, e.g. duration:>=10.",
    ),
    range_metatag(
        "tagcount", "min_tags", "max_tags", "int", "Tags on the post.", aliases=("tag_count",)
    ),
    range_metatag(
        "upratio",
        "min_up_ratio",
        "max_up_ratio",
        "float",
        "Share of up votes, 0 to 1, e.g. upratio:>=0.9.",
    ),
    set_metatag(
        "type",
        "extensions",
        "exclude_extensions",
        "File types, e.g. type:png,jpg. -type:swf drops one.",
        aliases=("filetype",),
    ),
    set_metatag(
        "media",
        "media",
        None,
        "Media kinds (image, animation, video, flash), e.g. media:image,video.",
        values=("image", "animation", "video", "flash"),
    ),
    membership_metatag(
        "pool",
        "pools",
        "not_in_pools",
        "Posts in a pool, by id or name. As with tags, pool:a,b takes posts in "
        "either pool, pool:a pool:b posts in both, and -pool:a leaves a pool's "
        "posts out (e.g. pool:123 -pool:456).",
    ),
    membership_metatag(
        "list",
        "in_lists",
        "not_in_lists",
        "Posts in a post list: a file of ids or md5s, by name or path. As "
        "with tags, list:a,b takes posts in either list, list:a list:b posts "
        "in both, and -list:a leaves a list's posts out (e.g. list:keepers "
        "-list:rejects).",
    ),
    set_metatag(
        "id",
        "only_ids",
        "skip_ids",
        "Only these post ids or md5s, e.g. id:123,456. -id: leaves them out.",
        aliases=("md5",),
        lower=False,
    ),
    _flag_metatag(
        "status",
        {"pending": ("exclude_pending", False), "flagged": ("exclude_flagged", False)},
        "-status:pending and -status:flagged drop posts awaiting moderation.",
    ),
    _flag_metatag(
        "parent",
        {"any": ("has_parent", True), "none": ("has_parent", False)},
        "parent:any keeps child posts, and parent:none keeps the rest.",
    ),
    _flag_metatag(
        "source",
        {"any": ("has_source", True), "none": ("has_source", False)},
        "source:any keeps posts that name where they came from.",
    ),
    Metatag(
        "order",
        ("sort_by",),
        "Sort: order:score, order:favcount or order:date, highest or newest first (add "
        "_asc to reverse); order:id, oldest first (order:id_desc to reverse); order:random.",
        _order_read,
        _order_write,
        aliases=("sort",),
        values=lambda site: tuple(ORDERS),
    ),
    Metatag(
        "randseed",
        ("seed",),
        "The seed of order:random, so it repeats.",
        _int_setting("seed"),
        _int_writer("randseed", "seed"),
        aliases=("seed",),
    ),
    Metatag(
        "limit",
        ("top_n",),
        "Keep only the first N posts after sorting.",
        _int_setting("top_n"),
        _int_writer("limit", "top_n"),
        aliases=("top_n",),
    ),
):
    register_metatag(_spec)
