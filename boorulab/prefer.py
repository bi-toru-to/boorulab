"""Which site's post a picture comes from, when several sites have it.

Searching several databases together, the same picture -- the same file, by md5 -- can
be on more than one of them, each with its own post: its own tags, score, favourites
and record. The grid shows it once, and a save saves it once; a *preference* says whose
post that is. The file is the same whichever it is; what differs is what comes with it
-- the tags its tag file holds, the details its name is made from, the site whose CDN
it is fetched from and whose record says it was saved.

A preference is a sort: keys over a post's columns, best first, the sites' order (the
database in the picker, then the others as listed) breaking every tie. ``order`` has no
keys, so the order alone decides, as it always has. The grid and a save use the same
preference, so what a save takes from each site is what the grid shows from it.

An extension adds one with :func:`register_prefer`::

    register_prefer(PreferRule(
        "oldest", "The oldest post", "The post uploaded first: often the original.",
        columns=("created_at",), keys=lambda: [(pl.col("created_at"), False)],
    ))
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

import polars as pl

from ._registry import Registry

__all__ = ["DEFAULT_PREFER", "PREFER", "PreferRule", "register_prefer", "prefer_rows"]

#: The preference a several-site search has unless told otherwise.
DEFAULT_PREFER = "order"
#: The columns a rule's keys are held in while copies are compared.
_KEY = "_prefer{}"


def _no_keys() -> Sequence[tuple[pl.Expr, bool]]:
    return ()


@dataclass(frozen=True)
class PreferRule:
    """One way of choosing a picture's post among the sites holding it.

    ``keys`` gives the sort, best first: each an expression over a post's columns and
    whether higher is better. ``columns`` names what they read; a site without one of
    them has its posts compared last, as a post missing the value is. ``order`` places
    the rule in a list (the app's menu), lowest first.
    """

    name: str
    label: str
    help: str = ""
    columns: tuple[str, ...] = ()
    keys: Callable[[], Sequence[tuple[pl.Expr, bool]]] = field(default=_no_keys, repr=False)
    order: int = 100

    @property
    def by_order(self) -> bool:
        """True when the sites' order alone decides: nothing to read or compare."""
        return not self.columns and not self.keys()

    def key_names(self) -> list[str]:
        """The columns :meth:`key_columns` adds, in sort order."""
        return [_KEY.format(i) for i in range(len(self.keys()))]

    def key_columns(self, names: Iterable[str]) -> list[pl.Expr]:
        """The rule's keys as columns of a site's posts, whose columns are ``names``:
        nulls where the site lacks a column the rule reads. As numbers, so every site's
        keys compare."""
        names = set(names)
        have = all(c in names for c in self.columns)
        return [
            (expr if have else pl.lit(None)).cast(pl.Float64).alias(_KEY.format(i))
            for i, (expr, _) in enumerate(self.keys())
        ]

    def best(self, copies: pl.DataFrame) -> pl.DataFrame:
        """``md5`` and ``priority`` of each picture's preferred post, from ``copies``:
        one row per picture and site, with ``md5``, ``priority`` (the site's place in
        the order, first lowest) and :meth:`key_columns`. Ties go to the earlier site."""
        keys = self.key_names()
        higher = [h for _, h in self.keys()]
        return (
            copies.sort([*keys, "priority"], descending=[*higher, False], nulls_last=True)
            .unique("md5", keep="first")
            .select("md5", "priority")
        )


class _PreferRegistry(Registry[PreferRule]):
    def _order(self, spec: PreferRule) -> tuple:
        return (spec.order, spec.name)


#: Every preference, by name: the built-in ones and those extensions add.
PREFER: Registry[PreferRule] = _PreferRegistry("prefer")


def register_prefer(rule: PreferRule) -> PreferRule:
    """Add a preference: the app's "When several sites have a picture" menu, a
    collection batch's ``prefer`` and :meth:`~boorulab.catalog.Catalog.page` take it by
    name."""
    return PREFER.add(rule)


def prefer_rows() -> list[dict[str, str]]:
    """Each preference's name, label and help, in the order a menu lists them."""
    return [{"name": r.name, "label": r.label, "help": r.help} for r in PREFER]


register_prefer(
    PreferRule(
        "order",
        "The first site in your order",
        "The database in the picker first, then the others as listed in + Sites.",
        order=0,
    )
)
register_prefer(
    PreferRule(
        "most_tags",
        "The post with the most tags",
        "The best-tagged post, whose tag file says the most. Sites tag differently: e621 "
        "posts carry more tags than most.",
        columns=("tags",),
        keys=lambda: [(pl.col("tags").list.len(), True)],
        order=10,
    )
)
register_prefer(
    PreferRule(
        "score",
        "The highest-scored post",
        "Each site's own score: a site with more voters scores higher.",
        columns=("score",),
        keys=lambda: [(pl.col("score"), True)],
        order=20,
    )
)
register_prefer(
    PreferRule(
        "favourites",
        "The most favourited post",
        "Each site's own favourite count. A site that doesn't count favourites comes last.",
        columns=("fav_count",),
        keys=lambda: [(pl.col("fav_count"), True)],
        order=30,
    )
)
