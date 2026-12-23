"""A query, said in a site's search syntax -- as much of it as the site will take.

A fetch asks the site for what it can filter itself, so fewer pages come back: tags,
a rating, a score or date bound, written as the site writes them
(:class:`~boorulab.sites.SearchSyntax`). A site may cap the terms one search uses --
Danbooru allows an ordinary account two tags -- so the terms are ranked, the most
narrowing first (a required tag the site has on fewest posts, when the counts are
known), and the rest are checked here instead, on each page as it arrives
(:func:`page_filter`). Either way the posts kept are the ones the query's simple
filters ask for; its other filters -- pools, a shaping step, an order -- apply when the
database is queried, as they always do.

What the site was asked is trusted, not checked again: the site reads a search through
its own tag aliases, so a post found for ``trees`` is tagged ``tree``, and checking it
here for ``trees`` would throw it away.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Mapping

import polars as pl

from ..errors import ConfigError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options.query import QueryBase
    from ..sites.base import Site

#: Filters that need the pool tables, so apply only when the database is queried.
_NEEDS_DATABASE = frozenset({"pools", "not_in_pools", "in_pool"})
_TAG_FILTERS = frozenset({"require", "exclude"})


@dataclass
class Term:
    """One term of the search sent: its text, the filter it says, and how it ranks for the term
    limit."""

    text: str
    kind: str
    #: The query filter the term says, and for a tag term, the tag.
    filter: str = ""
    tag: str = ""
    describe: str = ""
    #: Does not count towards the site's term limit.
    free: bool = False
    #: Lower sorts first when terms compete for the limit.
    rank: float = 0.0


@dataclass
class SearchPlan:
    """What is sent, and what is checked here instead."""

    search: str
    terms: list[str] = field(default_factory=list)
    #: Simple filters the site was not asked, checked on each page.
    checked_here: list[str] = field(default_factory=list)
    #: Filters left for when the database is queried.
    later: list[str] = field(default_factory=list)
    term_limit: int | None = None
    #: Scalar filters the site applied in full.
    sent_filters: set[str] = field(default_factory=set)
    #: Tags the site was asked to require, and to exclude.
    sent_require: set[str] = field(default_factory=set)
    sent_exclude: set[str] = field(default_factory=set)

    def as_dict(self) -> dict[str, Any]:
        """The plan as plain data."""
        return {
            "search": self.search,
            "terms": self.terms,
            "checked_here": self.checked_here,
            "later": self.later,
            "term_limit": self.term_limit,
        }

    def describe(self) -> list[str]:
        lines = [f"search sent: {self.search or '(every post)'}"]
        if self.term_limit is not None:
            lines[0] += f"  (the site allows {self.term_limit} terms)"
        if self.checked_here:
            lines.append("checked on each page: " + "; ".join(self.checked_here))
        if self.later:
            lines.append("applied when the database is queried: " + "; ".join(self.later))
        return lines


def _plain(tag: str) -> bool:
    return "*" not in tag and "?" not in tag


def _date(value: Any, *, end: bool) -> str:
    from ..filters.scalar import _as_datetime

    return _as_datetime(value, end=end).date().isoformat()


#: Where each kind of term ranks when terms compete for the site's limit: lower is sent
#: first. A required tag ranks by its post count when the counts are known, so the
#: rarest goes first; these all sit above any count.
_RANKS = {
    "require": 1e12,
    "rating": 2e12,
    "min_score": 2.5e12,
    "exclude": 3e12,
    "min_date": 3.5e12,
    "max_date": 3.6e12,
    "max_score": 4e12,
}

#: The bound filters: the term's kind, how it is described, and for a date, whether it
#: bounds the end of the day (None: the value is sent as it is).
_BOUNDS = {
    "min_score": ("score", "score >= {}", None),
    "max_score": ("score", "score <= {}", None),
    "min_date": ("date", "from {}", False),
    "max_date": ("date", "until {}", True),
}


def translate(
    site: Site,
    query: QueryBase | None = None,
    search: str = "",
    *,
    term_limit: int | None = None,
    counts: Mapping[str, int] | None = None,
) -> SearchPlan:
    """The search to send for ``query`` (plus the user's own ``search`` terms, sent as
    written), within ``term_limit`` -- the site's ordinary limit unless given."""
    if site.api is None:
        raise ConfigError(msg("{name} declares no API", name=site.name), field_path=("site",))
    syntax = site.api_spec().search
    limit = term_limit if term_limit is not None else syntax.max_terms
    terms = _Terms(site, counts)
    for raw in search.split():
        kind = "rating" if raw.lstrip("-~").startswith("rating:") else "raw"
        terms.terms.append(Term(raw, kind, describe=raw, free=kind in terms.free, rank=-1.0))
    if query is not None:
        for name, value in query.filter_values().items():
            terms.filter(name, value)
        terms.later += [
            extra
            for extra, present in (
                ("when blocks", bool(query.scoped)),
                ("shaping", bool(query.shape)),
                (f"sort_by {query.sort_by}", bool(query.sort_by)),
                (f"top_n {query.top_n}", bool(query.top_n)),
            )
            if present
        ]
    plan, counted = _fit(terms, limit)
    if limit is not None and counted > limit:
        raise ConfigError(
            msg(
                "the search uses {counted} terms; {title} allows {limit} here. Leave some out of --search, or give them as a query",
                counted=counted,
                title=site.title or site.name,
                limit=limit,
            ),
            field_path=("search",),
            input_value=search,
        )
    return plan


class _Terms:
    """The terms a query's filters become, and the filters the site cannot be asked."""

    def __init__(self, site: Site, counts: Mapping[str, int] | None) -> None:
        self.site, self.syntax = site, site.api_spec().search
        self.free = set(self.syntax.free)
        self.counts = counts or {}
        self.terms: list[Term] = []
        self.checked: list[str] = []
        self.later: list[str] = []

    def filter(self, name: str, value: Any) -> None:
        if name in ("require", "exclude", "ratings"):
            getattr(self, name)(value)
        elif name in _BOUNDS:
            kind, text, end = _BOUNDS[name]
            self.add(
                kind,
                getattr(self.syntax, name),
                _RANKS[name],
                text.format(value),
                filter=name,
                value=value if end is None else _date(value, end=end),
            )
        elif name in _NEEDS_DATABASE:
            self.later.append(name)
        else:
            self.checked.append(name)

    def add(
        self,
        kind: str,
        template: str | None,
        rank: float,
        describe: str,
        *,
        filter: str,
        tag: str = "",
        **fmt: Any,
    ) -> None:
        """A term, if the site's syntax has one for it; else checked here."""
        if template is None:
            self.checked.append(describe)
            return
        fmt.setdefault("tag", tag)
        self.terms.append(
            Term(
                template.format(**fmt),
                kind,
                filter=filter,
                tag=tag,
                describe=describe,
                free=kind in self.free,
                rank=rank,
            )
        )

    def require(self, value: str) -> None:
        from ..filters.tags import parse_tag_groups

        groups = parse_tag_groups(value)
        if len(groups) != 1:
            self.checked.append(f"require {value!r} (alternatives)")
            return
        for tag in groups[0]:
            if not _plain(tag):
                self.checked.append(f"require {tag!r} (a wildcard)")
                continue
            self.add(
                "require",
                self.syntax.require,
                self.counts.get(tag, _RANKS["require"]),
                f"require {tag!r}",
                filter="require",
                tag=tag,
            )

    def exclude(self, value: str) -> None:
        from ..filters.tags import parse_tag_groups

        for group in parse_tag_groups(value):
            if len(group) == 1 and _plain(group[0]):
                self.add(
                    "exclude",
                    self.syntax.exclude,
                    _RANKS["exclude"],
                    f"exclude {group[0]!r}",
                    filter="exclude",
                    tag=group[0],
                )
            else:
                self.checked.append(f"exclude {', '.join(group)!r}")

    def ratings(self, value: Any) -> None:
        site = self.site
        codes = sorted({site.rating_code(v) for v in value})
        every = list(site.rating_codes())
        names = site.rating_names()
        if len(codes) == len(every):
            return
        if len(codes) == 1:
            self.add(
                "rating",
                self.syntax.rating,
                _RANKS["rating"],
                f"rating {names[codes[0]]}",
                filter="ratings",
                code=codes[0],
                name=names[codes[0]],
            )
        elif len(codes) == len(every) - 1:
            left = next(c for c in every if c not in codes)
            self.add(
                "rating",
                self.syntax.exclude_rating,
                _RANKS["rating"],
                f"not {names[left]}",
                filter="ratings",
                code=left,
                name=names[left],
            )
        else:
            self.checked.append(f"ratings {sorted(names[c] for c in codes)}")


def _fit(terms: _Terms, limit: int | None) -> tuple[SearchPlan, int]:
    """The plan -- the terms that fit the limit, most narrowing first, the rest checked
    here -- and how many of its terms count towards the limit."""
    plan = SearchPlan(search="", term_limit=limit, checked_here=terms.checked, later=terms.later)
    counted = 0
    for term in sorted(terms.terms, key=lambda t: t.rank):
        if not (term.free or limit is None or counted < limit or term.kind == "raw"):
            terms.checked.append(term.describe + " (over the term limit)")
            continue
        plan.terms.append(term.text)
        counted += 0 if term.free else 1
        if term.filter in ("require", "exclude"):
            getattr(plan, f"sent_{term.filter}").add(term.tag)
        elif term.filter:
            plan.sent_filters.add(term.filter)
    plan.search = " ".join(plan.terms)
    return plan, counted


def page_filter(
    site: Site, query: QueryBase | None, plan: SearchPlan | None = None
) -> pl.Expr | None:
    """What of ``query``'s simple filters the site was not asked, as one expression
    over a page of canonical posts (tags as names, ``media_type`` added); None when
    nothing is left to check."""
    if query is None:
        return None
    from ..engine import step_expr
    from ..registry import FilterContext

    plan = plan or SearchPlan(search="")
    ctx = FilterContext(site=site)
    parts = [
        step_expr(step, ctx)
        for step in query.steps()
        if not (
            step.name in _NEEDS_DATABASE
            or step.name in _TAG_FILTERS
            or step.name in plan.sent_filters
        )
    ]
    parts += _tag_checks(query.filter_values(), plan)
    return pl.all_horizontal(parts) if parts else None


def _tag_checks(values: Mapping[str, Any], plan: SearchPlan) -> list[pl.Expr]:
    """The required and excluded tags the site was not asked, as expressions."""
    from ..filters.tags import parse_tag_groups

    tags = pl.col("tags")
    parts: list[pl.Expr] = []
    if values.get("require"):
        groups = parse_tag_groups(values["require"])
        if len(groups) == 1:
            groups = (tuple(t for t in groups[0] if t not in plan.sent_require),)
        groups = tuple(g for g in groups if g)
        if groups:
            parts.append(
                pl.any_horizontal([pl.all_horizontal([_has(tags, t) for t in g]) for g in groups])
            )
    if values.get("exclude"):
        groups = tuple(
            g
            for g in parse_tag_groups(values["exclude"])
            if not (len(g) == 1 and g[0] in plan.sent_exclude)
        )
        if groups:
            parts.append(
                ~pl.any_horizontal([pl.all_horizontal([_has(tags, t) for t in g]) for g in groups])
            )
    return parts


def _has(tags: pl.Expr, term: str) -> pl.Expr:
    if not _plain(term):
        from ..db.tags import _wildcard_regex

        return tags.list.eval(pl.element().str.contains(_wildcard_regex(term))).list.any()
    return tags.list.contains(term)


__all__ = ["SearchPlan", "Term", "page_filter", "translate"]
