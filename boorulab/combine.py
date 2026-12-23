"""Which pictures several databases searched together show: the combine rules.

Searching several databases, each picture -- each md5 -- is selected by some of them: its
*holders*. A combine rule keeps a picture or leaves it out by who its holders are. The
built-in ones: ``any`` (one holder is enough), ``every`` (every database holds it),
``only`` (the home database alone), and ``at_least:N`` (N of them or more: a picture
several sites agree on). A rule is a polars expression over two columns a picture has
while the rules are applied -- ``held``, a bit per database, and ``holders``, how many
-- built from a :class:`CombineContext`, so an extension adds one with
:func:`register_combine`::

    register_combine(CombineRule(
        "not_on", "Not on {db}", "Pictures the chosen database doesn't have.",
        keep=lambda ctx, arg: ~ctx.on(arg), takes="database",
    ))

A rule that takes a value is written ``name:value`` wherever a rule is named: a
collection batch's ``combine``, the service's arguments, the app's choice.

A picture with no md5 can't be told the same as another, so its one holder is the
database it is on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Literal

import polars as pl

from ._registry import Registry
from .errors import ConfigError
from .i18n import msg

__all__ = [
    "COMBINE",
    "CombineContext",
    "CombineRule",
    "combine_rows",
    "parse_combine",
    "register_combine",
]


@dataclass(frozen=True)
class CombineContext:
    """What a rule is told: the databases in the catalog's order, the home one first."""

    dbs: tuple[str, ...]
    home: str

    def on(self, db: str) -> pl.Expr:
        """True for a picture ``db`` holds. A name the catalog lacks holds nothing."""
        if db not in self.dbs:
            return pl.lit(False)
        return (pl.col("held") & (1 << self.dbs.index(db))) != 0

    @property
    def holders(self) -> pl.Expr:
        """How many of the databases hold a picture."""
        return pl.col("holders")


@dataclass(frozen=True)
class CombineRule:
    """One way of choosing pictures by which databases hold them.

    ``keep(ctx, value)`` gives the expression: true to keep a picture. ``takes`` says
    what value the rule needs after a colon: ``""`` none, ``"count"`` a whole number of
    at least 1, ``"database"`` a database's name. ``label`` may name the value as
    ``{n}`` or ``{db}``. ``order`` places the rule in a list, lowest first.
    """

    name: str
    label: str
    help: str = ""
    keep: Callable[[CombineContext, str | None], pl.Expr] = field(
        default=lambda ctx, value: pl.lit(True), repr=False
    )
    takes: Literal["", "count", "database"] = ""
    order: int = 100

    @property
    def keeps_everything(self) -> bool:
        """True for ``any``: nothing to compare."""
        return self.name == "any"


class _CombineRegistry(Registry[CombineRule]):
    def _order(self, spec: CombineRule) -> tuple:
        return (spec.order, spec.name)


#: Every combine rule, by name: the built-in ones and those extensions add.
COMBINE: Registry[CombineRule] = _CombineRegistry("combine")


def register_combine(rule: CombineRule) -> CombineRule:
    """Add a combine rule: the app's **Show images** choices, a collection batch's
    ``combine`` and :meth:`~boorulab.catalog.Catalog.page` take it by name."""
    return COMBINE.add(rule)


def parse_combine(value: str) -> tuple[CombineRule, str | None]:
    """``"at_least:2"`` as its rule and value; a ConfigError for a rule there is no such
    rule, or a value the rule doesn't take or needs."""
    name, colon, written = value.partition(":")
    rule = COMBINE.lookup(name.strip())
    given = written.strip() if colon else None
    if not rule.takes:
        if given is not None:
            raise _bad(value, msg("{name!r} takes no value", name=rule.name))
        return rule, None
    if not given:
        raise _bad(value, msg("{name!r} needs a value after a colon", name=rule.name))
    if rule.takes == "count" and not (given.isdigit() and int(given) >= 1):
        raise _bad(value, msg("{name!r} takes a whole number of at least 1", name=rule.name))
    return rule, given


def _bad(value: str, why: str) -> ConfigError:
    return ConfigError(
        msg("combine {value!r}: {why}", value=value, why=why),
        field_path=("combine",),
        input_value=value,
    )


def combine_rows() -> list[dict[str, str]]:
    """Each rule's name, label, help and what value it takes, in the order a list shows
    them."""
    return [{"name": r.name, "label": r.label, "help": r.help, "takes": r.takes} for r in COMBINE]


register_combine(
    CombineRule(
        "any",
        "On any of them",
        "Every image the search finds on any of the databases, once each.",
        order=0,
    )
)
register_combine(
    CombineRule(
        "every",
        "On every one",
        "Only images that every chosen database holds, matched as the same file by md5.",
        keep=lambda ctx, value: ctx.holders == len(ctx.dbs),
        order=10,
    )
)
register_combine(
    CombineRule(
        "only",
        "Only on the first",
        "Images the first database holds and none of the others do.",
        keep=lambda ctx, value: ctx.on(ctx.home) & (ctx.holders == 1),
        order=20,
    )
)
register_combine(
    CombineRule(
        "at_least",
        "On at least {n} of them",
        "Images that many of the databases hold or more: pictures several sites agree on.",
        keep=lambda ctx, value: ctx.holders >= int(value or 1),
        takes="count",
        order=30,
    )
)
