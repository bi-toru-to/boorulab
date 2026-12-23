"""Things worth telling a user about a query that are not errors.

A query can be valid and still not mean what its author thinks. The first such case is a
tag conflict -- an exclusion that would empty a required branch, which the library now
resolves in favour of ``require`` -- and resolving it silently would change a query's
meaning without saying so.

Two channels, for two audiences, fed by the same checks:

* :func:`diagnose` returns :class:`Diagnostic` values with a field path, which is what a
  GUI renders beside the widget that caused them (contract R4).
* :func:`emit` raises them as Python warnings, which is what a script sees. Warnings are
  the standard library's channel for exactly this: filterable, capturable in tests, and
  not printing -- so contract R5 stands.

Checks are a list anything can append to, so "this wildcard expanded to 12,000 tags" or
"on_missing kept most of these rows" can become diagnostics later without a new
channel.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping
from .i18n import msg, msgn

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .options import QueryBase
    from .registry import FilterContext
    from .options.stage_options import DownloadOptions


class BooruLabWarning(UserWarning):
    """Base class for every warning this library raises."""


class TagConflictWarning(BooruLabWarning):
    """An exclusion would have emptied a required branch; require won."""


class UnstableNameWarning(BooruLabWarning):
    """A file name is built from a value that changes between exports."""


class BlankColumnWarning(BooruLabWarning):
    """A filter reads a column this site's database holds no values for."""


class TagAliasWarning(BooruLabWarning):
    """A tag term is an old name, read as the tag the site says it now means."""


class TagSlipWarning(BooruLabWarning):
    """A tag term is a rare tag that reads as a slip for a tag used far more."""


@dataclass(frozen=True)
class Diagnostic:
    """One thing noticed about a query, as data."""

    kind: str
    message: str
    field_path: tuple[str, ...] = ()
    severity: str = "warning"
    detail: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """The diagnostic as plain data."""
        return {
            "kind": self.kind,
            "message": self.message,
            "field_path": list(self.field_path),
            "severity": self.severity,
            "detail": dict(self.detail),
        }


Check = Callable[["QueryBase", "FilterContext"], Iterable[Diagnostic]]

#: Warning class per diagnostic kind, so a script can silence one kind specifically.
WARNING_CLASSES: dict[str, type[BooruLabWarning]] = {
    "tag_conflict": TagConflictWarning,
    "unstable_name": UnstableNameWarning,
    "blank_column": BlankColumnWarning,
    "tag_alias": TagAliasWarning,
    "tag_slip": TagSlipWarning,
}


def _tag_conflicts(query: QueryBase, ctx: FilterContext) -> Iterable[Diagnostic]:
    from .filters.tags import find_conflicts

    values = query.filter_values()
    require, exclude = values.get("require"), values.get("exclude")
    for conflict in find_conflicts(require, exclude, ctx.vocab):
        yield Diagnostic(
            kind="tag_conflict",
            message=conflict.message,
            field_path=("exclude",),
            detail={
                "exclude_group": list(conflict.exclude_group),
                "require_group": list(conflict.require_group),
                "implied_by": [list(pair) for pair in conflict.implied_by],
            },
        )


def _blank_columns(query: QueryBase, ctx: FilterContext) -> Iterable[Diagnostic]:
    """A filter on a column the site does not supply decides nothing.

    Such a column is all nulls (:mod:`boorulab.schema`), so under the default null policy
    the filter keeps every post, and with ``on_missing='drop'`` it keeps none. Neither
    is an error -- a profile written for one site still runs on another -- but either
    is worth saying.
    """
    from .registry import POOL
    from .sites import site_of

    table = "pools" if query.entity == POOL else "posts"
    store = ctx.store
    blank = (
        store.blank_columns(table)
        if hasattr(store, "blank_columns")
        else site_of(ctx.site).absent(table)
    )
    if not blank:
        return
    site = site_of(ctx.site).name
    for step in query.steps():
        column = step.spec.column
        if column not in blank:
            continue
        if not step.spec.honours_missing:
            outcome = "cannot tell posts apart"
        elif step.on_missing == "keep":
            outcome = "keeps every post"
        else:
            outcome = "drops every post (on_missing='drop')"
        yield Diagnostic(
            kind="blank_column",
            message=(
                msg(
                    "{name} reads {column}, which this {site} database holds no values for, so it {outcome}",
                    name=step.name,
                    column=column,
                    site=site,
                    outcome=outcome,
                )
            ),
            field_path=(step.name,),
            detail={"column": column, "site": site},
        )


def _tag_aliases(query: QueryBase, ctx: FilterContext) -> Iterable[Diagnostic]:
    """A term that is an alias is searched for as its target -- what the site does --
    and said so, since the posts found carry the target's name, not the one typed."""
    from .filters.tags import parse_tag_groups

    vocab = ctx.vocab
    if vocab is None or getattr(vocab, "aliases", None) is None:
        return
    values = query.filter_values()
    for field_name in ("require", "exclude"):
        text = values.get(field_name)
        if not text:
            continue
        seen: set[str] = set()
        for group in parse_tag_groups(text):
            for term in group:
                if term in seen or "*" in term or "?" in term:
                    continue
                seen.add(term)
                target = vocab.alias_of(term)
                if target is not None:
                    yield Diagnostic(
                        kind="tag_alias",
                        message=msg(
                            "{term!r} is an old name for {target!r}; searching for {target!r}, as the site does",
                            term=term,
                            target=target,
                        ),
                        field_path=(field_name,),
                        severity="info",
                        detail={"term": term, "tag": target},
                    )


def _tag_slips(query: QueryBase, ctx: FilterContext) -> Iterable[Diagnostic]:
    """A term that is a rare tag reading as a slip for one used far more
    (:meth:`~boorulab.db.tags.TagVocab.slips`) is searched for as written -- it is the
    site's tag -- and the other is named: ``sitting_on_the_ground`` is on one post, and
    a search with it finds next to nothing where ``sitting_on_ground`` finds thousands."""
    from .filters.tags import parse_tag_groups

    vocab = ctx.vocab
    if vocab is None or not hasattr(vocab, "slips"):
        return
    values = query.filter_values()
    seen: set[str] = set()
    for field_name in ("require", "exclude"):
        text = values.get(field_name)
        if not text:
            continue
        for group in parse_tag_groups(text):
            for term in group:
                if term in seen or "*" in term or "?" in term:
                    continue
                seen.add(term)
                slips = vocab.slips(term)
                if not slips:
                    continue
                count = vocab.post_count_of(term)
                yield Diagnostic(
                    kind="tag_slip",
                    message=msgn(
                        "{term!r} is a tag on {n:,} post; {meant} may be what was meant",
                        "{term!r} is a tag on {n:,} posts; {meant} may be what was meant",
                        count,
                        term=term,
                        meant=" or ".join(f"{s['name']!r} ({s['post_count']:,})" for s in slips),
                    ),
                    field_path=(field_name,),
                    severity="info",
                    detail={"term": term, "post_count": count, "tags": [s["name"] for s in slips]},
                )


#: Every check a query is run through. A plugin point, like the registries.
CHECKS: list[Check] = [_tag_conflicts, _blank_columns, _tag_aliases, _tag_slips]


def register_check(check: Check) -> Check:
    """Run ``check(query, ctx)`` for every query from now on; it yields Diagnostics."""
    CHECKS.append(check)
    return check


def diagnose(query: QueryBase, ctx: FilterContext) -> list[Diagnostic]:
    """Run every check. Pure: builds no frames and touches no files."""
    found: list[Diagnostic] = []
    for check in CHECKS:
        found.extend(check(query, ctx))
    return found


def naming_diagnostics(options: DownloadOptions) -> list[Diagnostic]:
    """What is worth saying about a set of download naming options.

    Separate from :func:`diagnose`, which checks a query: naming belongs to
    ``DownloadOptions``. Pure -- it parses the templates and touches nothing.
    """
    from .attributes import ATTRIBUTES
    from .template import Template, stem_template

    found: list[Diagnostic] = []
    templates = [("filename", stem_template(options.filename))]
    if options.subdir:
        templates.append(("subdir", Template(options.subdir, field_path=("subdir",))))
    for field_name, template in templates:
        unstable = [
            name
            for name in template.names
            if name in ATTRIBUTES and not ATTRIBUTES.lookup(name, "post").stable
        ]
        if unstable and options.skip_existing:
            names = ", ".join("{" + n + "}" for n in unstable)
            found.append(
                Diagnostic(
                    kind="unstable_name",
                    message=(
                        msg(
                            "{field_name} uses {names}, which can change between exports; a post whose value changes gets a new name, so the next run will not recognise the file it already has and will download it again. Fine for a one-off; for a folder you keep adding to, name by stable attributes such as {{id}} or {{md5}}",
                            field_name=field_name,
                            names=names,
                        )
                    ),
                    field_path=(field_name,),
                    detail={"attributes": unstable},
                )
            )
    return found


def emit(diagnostics: Iterable[Diagnostic], *, stacklevel: int = 2) -> None:
    """Raise each diagnostic as a warning of its kind's class."""
    for item in diagnostics:
        category = WARNING_CLASSES.get(item.kind, BooruLabWarning)
        warnings.warn(item.message, category, stacklevel=stacklevel + 1)


__all__ = [
    "BlankColumnWarning",
    "CHECKS",
    "Diagnostic",
    "BooruLabWarning",
    "TagConflictWarning",
    "TagSlipWarning",
    "UnstableNameWarning",
    "naming_diagnostics",
    "diagnose",
    "emit",
    "register_check",
]
