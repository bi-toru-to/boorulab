"""Several databases searched as one -- e621's exports beside a Danbooru fetch and a
Gelbooru fetch, say.

A query is written for one site, its *home*: its rating words, its tags. The catalog
translates it for each of the others:

* **ratings by meaning**, through the shared scale general, sensitive, questionable,
  explicit (:attr:`~boorulab.sites.Site.rating_levels`): e621's ``safe`` is
  ``general`` elsewhere. A rating with no equal on a site matches nothing there --
  never everything;
* **tags as written**, each site's own aliases resolving them. A required tag a site
  lacks means it has no such posts; an excluded tag it lacks excludes nothing;
* **every other filter as it is** -- score, dates, sizes, media and file types are the
  same columns on every site -- except those naming one site's own posts or pools
  (pools, numeric post ids, lists of ids). A site such a query cannot be said on is
  left out, with a note, rather than searched without the filter.

Results are merged by md5 -- the same image on two sites is one row naming both -- and
combined by a rule (:mod:`boorulab.combine`) over which databases hold each image:
``any`` (on any of the sites), ``every`` (on every one), ``only`` (on the home site and
none of the others), ``at_least:N``, or one an extension adds. Which site's post an image shown once is --
its tags, its details -- is the *preference*'s to say (:mod:`boorulab.prefer`): the
first site in the order unless told otherwise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Mapping

import polars as pl

from .catalog_pages import (
    _MERGE_COLUMNS,
    CatalogPage,
    _first_alone,
    _merge_order,
    _shaped,
    _sort_key,
    _with,
    assigned_page,
    first_of_merged,
    union_page,
)
from .errors import ConfigError
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    from .combine import CombineRule
    from .options.query import QueryBase
    from .prefer import PreferRule
    from .sites.base import Site

__all__ = ["Assignment", "Catalog", "CatalogPage", "SHARED_RATINGS", "SiteCount", "Translation"]

#: The scale ratings are translated through.
SHARED_RATINGS = ("general", "sensitive", "questionable", "explicit")
#: A combine rule's name, with its value after a colon where it takes one: ``"any"``,
#: ``"at_least:2"`` (:mod:`boorulab.combine`).
Combine = str
#: How many several-site matches a database keeps: the grid's, in its order, and the
#: Save dialog's, without.
_MEMO_SIZE = 2
#: Filters that name one site's own posts or pools.
_SITE_BOUND = ("pools", "not_in_pools", "in_pool")
_MD5 = re.compile(r"^[0-9a-f]{32}$")
_ROWS_SCHEMA = {"db": pl.String, "id": pl.Int64, "md5": pl.String}
_HOLDERS_SCHEMA = {"md5": pl.String, "db": pl.String, "id": pl.Int64}
_HELD_SCHEMA = {"md5": pl.String, "held": pl.Int64, "holders": pl.UInt32}


@dataclass
class Translation:
    """A query as one site can be asked it; ``query`` None when it cannot be."""

    query: Any
    notes: list[str] = field(default_factory=list)
    #: The site certainly has none (a required tag it lacks): no need to search.
    empty: bool = False

    def identity(self) -> tuple:
        """What the site is asked, as a hashable value (:meth:`QueryBase.identity
        <boorulab.options.query.QueryBase.identity>`)."""
        return () if self.query is None or self.empty else self.query.identity()


@dataclass
class SiteCount:
    """How many posts a query selects on one database, of how many, with notes."""

    db: str
    site: str
    count: int | None
    total: int
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """The count as plain data."""
        return {
            "db": self.db,
            "site": self.site,
            "count": self.count,
            "total": self.total,
            "notes": self.notes,
        }


@dataclass
class Assignment:
    """A whole merged selection, each image given to one database: what saving the
    several-site grid saves.

    ``rows`` holds ``db``, ``id``, ``md5`` (and ``file_size`` where the sites record
    it) in the grid's order, one row per image
    (an image is its md5; rows with no md5 stay their database's own). Each image goes
    to the database the preference names among those selecting it -- by default the
    first in the catalog's order, the home one, then the others as given -- as
    :meth:`Catalog.page` does, so the grid and a save agree.
    """

    rows: pl.DataFrame
    notes: list[str] = field(default_factory=list)

    def ids(self, db: str) -> pl.Series:
        """The post ids given to ``db``, in the grid's order."""
        return self.rows.filter(pl.col("db") == db)["id"]

    def counts(self) -> dict[str, int]:
        """How many images each database gives, every database of the catalog named."""
        counted = dict(self.rows.group_by("db", maintain_order=True).len().iter_rows())
        return {db: int(counted.get(db, 0)) for db in self.dbs}

    #: The catalog's databases in order, so :meth:`counts` names those giving none.
    dbs: list[str] = field(default_factory=list)
    #: The posts the grid last read of it, a window of its rows for each database
    #: (:func:`~boorulab.catalog_pages.assigned_page`): kept with the match, gone with it.
    read: dict[tuple, pl.DataFrame] = field(default_factory=dict, repr=False, compare=False)


def _home_only(values: Mapping[str, Any], home: str) -> str | None:
    """Why a query cannot be asked of another database: it names the home site's own
    pools, post ids or lists of ids. None when it can."""
    for name in _SITE_BOUND:
        if values.get(name):
            return f"{name} names {home}'s own pools"
    for name in ("only_ids", "skip_ids"):
        entries = [str(v) for v in values.get(name) or ()]
        if entries and not all(_MD5.match(e.lower()) for e in entries):
            return f"post ids are {home}'s own (md5s are shared)"
    for name in ("in_lists", "not_in_lists"):
        if values.get(name) and not _lists_of_md5s(values[name]):
            return f"a post list of ids is {home}'s own"
    return None


def _ratings_on(ratings: frozenset, home: Site, target: Site) -> list[str]:
    """The target site's ratings at the levels the home site's ``ratings`` are."""
    levels = {home.rating_level(r) for r in ratings}
    return [r.name for r in target.ratings if target.rating_level(r.name) in levels]


def _tags_on(text: str, vocab: TagVocab) -> tuple[str, list[str]]:
    """The tag groups of ``text`` whose every tag the database has, written back as
    text, and the tags it lacks."""
    from .filters.tags import parse_tag_groups

    groups = parse_tag_groups(text)
    kept = [g for g in groups if all(vocab.resolve(t) for t in g)]
    missing = sorted({t for g in groups for t in g if not vocab.resolve(t)})
    return " | ".join(", ".join(g) for g in kept), missing


class Catalog:
    """Workspaces by name, searched together. ``home`` is the one queries are written
    for; the first by default."""

    def __init__(
        self,
        workspaces: Mapping[str, Any],
        home: str | None = None,
        *,
        written: Mapping[str, QueryBase | Translation] | None = None,
    ) -> None:
        if not workspaces:
            raise ConfigError(
                msg("a catalog needs at least one database"), field_path=("workspaces",)
            )
        self.workspaces = dict(workspaces)
        self.home = home or next(iter(self.workspaces))
        if self.home not in self.workspaces:
            raise ConfigError(
                msg("no database named {home!r}", home=self.home), field_path=("home",)
            )
        #: Queries already written for other databases (the search read with their own
        #: aliases): asked as they are, but for what belongs to one site. A
        #: :class:`Translation` is that database's own already, its post ids included
        #: (the posts picked from a grid), and is asked as it stands.
        self.written = dict(written or {})

    # -- translating -----------------------------------------------------------------

    def translate(self, query: QueryBase, to: str) -> Translation:
        """``query``, written for the home site, as the database ``to`` can be asked it.
        Tags are checked on the home database too: one a site lacks is said, not an
        error, since it may be another site's word."""
        home, target = self.workspaces[self.home], self.workspaces[to]
        own = self.written.get(to) if to != self.home else None
        if isinstance(own, Translation):
            return own
        if own is not None:
            query = own
        values = query.filter_values()
        title = target.site.title or target.site.name
        if to == self.home:
            values = {k: v for k, v in values.items() if k in ("require", "exclude")}
        reason = _home_only(values, home.site.name)
        if reason:
            return Translation(None, [f"{reason}: {title} is left out"])
        update: dict[str, Any] = {}
        notes: list[str] = []
        if to != self.home:
            update.update(self._elsewhere(query, values))
        if values.get("ratings") and to != self.home and own is None:
            wanted = _ratings_on(values["ratings"], home.site, target.site)
            if not wanted:
                return Translation(
                    None,
                    [
                        f"{title} has no rating like "
                        f"{', '.join(sorted(map(str, values['ratings'])))}"
                    ],
                    empty=True,
                )
            update["ratings"] = tuple(wanted)
            levels = {home.site.rating_level(r) for r in values["ratings"]}
            if len(levels) > len({target.site.rating_level(w) for w in wanted}):
                notes.append(f"ratings on {title}: {', '.join(wanted)}")
        if values.get("require"):
            kept, missing = _tags_on(values["require"], target.vocab)
            if not kept:
                return Translation(None, [f"{title} has no tag {', '.join(missing)}"], empty=True)
            if missing:
                notes.append(f"{title} has no tag {', '.join(missing)}")
            update["require"] = kept
        if values.get("exclude"):
            update["exclude"] = _tags_on(values["exclude"], target.vocab)[0] or None
        return Translation(_with(query, **update) if update else query, notes)

    def _elsewhere(self, query: QueryBase, values: Mapping[str, Any]) -> dict[str, Any]:
        """The filter values that name something of the home database's own, as another
        database is asked them (:meth:`~boorulab.registry.FilterSpec.elsewhere`)."""
        from .registry import REGISTRY, FilterSpec

        asked: dict[str, Any] = {}
        context = None
        for name, value in values.items():
            spec = REGISTRY.get(query.entity, name)
            if type(spec).elsewhere is FilterSpec.elsewhere:
                continue  # as nearly every filter: its value means the same anywhere
            context = context or self.workspaces[self.home].context(query)
            there = spec.elsewhere(value, context)
            if there != value:
                asked[name] = there
        return asked

    # -- counting --------------------------------------------------------------------

    def counts(self, query: QueryBase) -> list[SiteCount]:
        """How many posts the query selects on each database."""
        from .errors import BooruLabError

        out = []
        for db, ws in self.workspaces.items():
            t = self.translate(query, db)
            notes = list(t.notes)
            try:
                count = 0 if t.empty else (ws.count(t.query) if t.query is not None else None)
            except BooruLabError as exc:  # one site's trouble is said beside its count
                count = None
                notes.append(str(exc))
            out.append(SiteCount(db, ws.site.name, count, ws.total_posts(), notes))
        return out

    def combined_count(
        self,
        query: QueryBase,
        combine: Combine = "any",
        *,
        cap: int = 200_000,
        prefer: str = "order",
        shape_across: bool = False,
    ) -> int | None:
        """How many distinct images the combined results hold, by the combine rule. Compares
        md5s alone; None when a site's selection is over ``cap`` (the per-site counts
        still say). A search with steps or a first N counts the save's own match, in
        the grid's order: the one its pages are then cut from (:meth:`page`), so the
        count and the first page work it out once. The first N of every site together
        is counted whatever the sites select: its match reads only their first rows, or
        over the largest N that is so, one site alone holding N pictures makes it N."""
        from .collect import lazy_select
        from .merged_shaping import unshaped

        rule, value = self._combine(combine)
        together = _together(query, shape_across)
        if together or _shaped(query):
            for db, ws in self.workspaces.items():
                t = self.translate(query, db)
                if t.query is None or t.empty or _from_first_rows(query, rule, together):
                    continue
                if ws.count(unshaped(t.query) if together else t.query) > cap:
                    first_alone = together and rule.keeps_everything and not query.shape
                    return query.top_n if first_alone and self._holds(query) else None
            found = self.assign(query, combine=combine, prefer=prefer, shape_across=shape_across)
            return found.rows.height
        sets: dict[str, pl.Series] = {}
        for db, ws in self.workspaces.items():
            t = self.translate(query, db)
            if t.query is None or t.empty:
                continue
            if ws.count(t.query) > cap:
                return None
            frame = lazy_select(ws.scan(), t.query, ws.context(t.query), ordered=False)
            sets[db] = frame.select("md5").collect()["md5"]
        if rule.keeps_everything:
            return pl.concat(list(sets.values())).drop_nulls().n_unique() if sets else 0
        return self._held(sets).filter(rule.keep(self._combine_context(), value)).height

    def _holds(self, query: QueryBase) -> bool:
        """Whether one site's selection alone holds ``query.top_n`` pictures. Every
        site's together then hold as many, so the first N of them are N, with no
        site's whole selection compared with another's. N of the site's md5s are read:
        a site may hold a file twice, and a post with no md5 is its own picture."""
        from .merged_shaping import unshaped

        n = query.top_n or 0
        for db, ws in self.workspaces.items():
            t = self.translate(query, db)
            if t.query is None or t.empty or ws.count(unshaped(t.query)) < n:
                continue
            md5 = ws.selection(unshaped(t.query)).select("md5").head(n).collect()["md5"]
            if md5.drop_nulls().n_unique() + md5.null_count() >= n:
                return True
        return False

    def _combine(self, combine: str) -> tuple[CombineRule, str | None]:
        """The combine rule ``combine`` names and its value, a database's name checked
        against this catalog's: a misspelt one would hold nothing, silently."""
        rule, value = _combine(combine)
        if rule.takes == "database" and value not in self.workspaces:
            raise ConfigError(
                msg(
                    "combine {value!r}: no database named {name!r} is searched (searched: {known})",
                    value=combine,
                    name=value,
                    known=", ".join(self.workspaces),
                ),
                field_path=("combine",),
                input_value=combine,
            )
        return rule, value

    def _combine_context(self) -> Any:
        from .combine import CombineContext

        return CombineContext(tuple(self.workspaces), self.home)

    def _held(self, md5s: Mapping[str, pl.Series]) -> pl.DataFrame:
        """Each md5 some database holds, with ``held`` (a bit per database, in the
        catalog's order) and ``holders`` (how many): what a combine rule reads."""
        dbs = list(self.workspaces)
        parts = [
            pl.DataFrame({"md5": series})
            .filter(pl.col("md5").is_not_null())
            .unique()
            .with_columns(pl.lit(1 << dbs.index(db), dtype=pl.Int64).alias("bit"))
            for db, series in md5s.items()
        ]
        if not parts:
            return pl.DataFrame(schema=_HELD_SCHEMA)
        return (
            pl.concat(parts)
            .group_by("md5")
            .agg(pl.col("bit").sum().alias("held"), pl.len().alias("holders"))
        )

    def present(self, db: str, query: QueryBase, md5s: list) -> dict[str, int]:
        """Which of ``md5s`` the query selects on ``db``, each with its post id there."""
        md5s = [m for m in dict.fromkeys(md5s) if m]
        if not md5s:
            return {}
        t = self.translate(query, db)
        if t.query is None:
            return {}
        frame = self.workspaces[db].collect(_with(t.query, only_ids=tuple(md5s))).df
        return _first_each(frame["md5"].to_list(), frame["id"].to_list())

    def also_on(self, md5s: list) -> dict[str, list[str]]:
        """md5 -> every database holding that image, whatever its search."""
        from .options.query import query_model
        from .registry import POST

        everything = query_model(POST)()
        found: dict[str, list[str]] = {}
        for db, ws in self.workspaces.items():
            hits = ws.collect(_with(everything, only_ids=tuple(md5s)))
            for md5 in hits.df["md5"].to_list():
                found.setdefault(md5, []).append(db)
        return found

    def holders(self, md5s: Iterable[str]) -> pl.DataFrame:
        """``md5``, ``db`` and ``id`` for every database holding each image, whatever
        its search, in the catalog's order: where each site's own tags for an image
        are. Reads only the ``md5`` and ``id`` columns."""
        wanted = pl.Series("md5", [m for m in dict.fromkeys(md5s) if m], dtype=pl.String)
        frames = [
            ws.scan()
            .filter(pl.col("md5").is_in(wanted.implode()))
            .select("md5", pl.lit(db).alias("db"), pl.col("id").cast(pl.Int64))
            .collect()
            for db, ws in self.workspaces.items()
        ]
        return pl.concat(frames) if frames else pl.DataFrame(schema=_HOLDERS_SCHEMA)

    # -- the whole merged selection --------------------------------------------------------

    def assign(
        self,
        query: QueryBase,
        *,
        combine: Combine = "any",
        ordered: bool = True,
        prefer: str = "order",
        shape_across: bool = False,
    ) -> Assignment:
        """Every image the merged results hold, each given to one database, in the
        grid's order: what saving the several-site grid saves (:class:`Assignment`).

        Reads only the ids, md5s and sort columns, lazily, and collects them after
        filtering, so memory follows the selection's size, not the tables'. ``combine``
        names the :mod:`~boorulab.combine` rule keeping images by which databases hold
        them. ``ordered=False`` leaves the order out -- the same images, given to the same
        sites, for a save, which needs the set and not the grid's order; it reads
        only ids and md5s (on a million posts a site, 400 MB less). ``prefer`` names
        the :mod:`~boorulab.prefer` rule choosing an image's post where several
        databases select it; a rule other than ``order`` reads what it compares too.
        ``shape_across`` runs the search's shaping steps and ``top_n`` once, on the
        merged selection (:mod:`~boorulab.merged_shaping`), rather than on each site's.
        The first N of every site together, with no steps and every picture kept, is
        merged from each site's first rows instead, whatever the sites select
        (:func:`~boorulab.catalog_pages.first_of_merged`).
        """
        how, value = self._combine(combine)
        rule = _rule(prefer)
        # Kept on the first site's workspace, the last two: the same search of the same
        # databases, none reloaded since, is the same match (the Save dialog asks again
        # on every edit, most of them to names or tag options, and a grid of other than
        # "any" pages through it).
        together = _together(query, shape_across)
        key = self._assign_key(query, combine, ordered, prefer, together)
        memo = getattr(self.workspaces[self.home], "_assign_memo", None)
        if memo is not None:
            # Without the order, the match the grid is showing does as well: the same
            # images, given to the same sites, in the grid's order besides.
            twin = key if ordered else self._assign_key(query, combine, True, prefer, together)
            for held in (key, twin):
                if held in memo:
                    memo.move_to_end(held)
                    return memo[held]
        found = self._assign(query, how, value, ordered, rule, together=together)
        if memo is not None:
            memo[key] = found
            while len(memo) > _MEMO_SIZE:
                memo.popitem(last=False)
        return found

    def _assign_key(
        self, query: QueryBase, combine: str, ordered: bool, prefer: str, together: bool
    ) -> tuple:
        """What a match depends on: the search, how it combines and whose post an image
        is, each database -- the same object, not reloaded since -- and each one's own
        reading of the search."""
        identity = getattr(query, "identity", None)
        return (
            combine,
            ordered,
            prefer,
            together,
            identity() if identity else repr(query),
            tuple(
                (
                    name,
                    id(ws),
                    getattr(ws, "_memo_generation", 0),
                    self.written[name].identity() if name in self.written else None,
                )
                for name, ws in self.workspaces.items()
            ),
        )

    def _assign(
        self,
        query: QueryBase,
        how: CombineRule,
        value: str | None,
        ordered: bool,
        rule: PreferRule,
        *,
        together: bool = False,
    ) -> Assignment:
        from .merged_shaping import shape_together, unshaped

        dbs = list(self.workspaces)
        if _from_first_rows(query, how, together):
            rows, notes = first_of_merged(self, query, rule)
            return _assignment(rows, notes, dbs)
        # Cut to the merged top_n, the merged order is needed.
        ordered = ordered or (together and query.top_n is not None)
        frames, notes = {}, []
        for db in dbs:
            t = self.translate(query, db)
            notes += t.notes
            if t.query is None or t.empty:
                continue
            own = unshaped(t.query) if together else t.query
            # A selection that keeps its first N posts needs its order, even unordered.
            asked = _merge_order(own) if ordered else own
            frames[db] = self._selected(
                db, asked, ordered=ordered or own.top_n is not None, columns=ordered, rule=rule
            )
        if not how.keeps_everything:
            frames = self._combined(frames, how, value)
        rows = self._first_holders(frames, dbs, query, ordered=ordered, rule=rule)
        if together:
            rows = shape_together(self, rows, query)
        return _assignment(rows, notes, dbs)

    def _selected(
        self,
        db: str,
        query: QueryBase,
        *,
        ordered: bool,
        columns: bool = True,
        rule: PreferRule | None = None,
    ) -> pl.DataFrame:
        """``db``'s selection as ``id``, ``md5``, its own ``rank``, the size, with
        ``columns`` the sort columns, and with a ``rule`` its keys (computed before
        collecting: a post's tag count, not its tags)."""
        from .collect import lazy_select
        from .engine import with_seed

        ws = self.workspaces[db]
        query = with_seed(query)
        frame = lazy_select(ws.scan(), query, ws.context(query), ordered=ordered)
        names = frame.collect_schema().names()
        wanted = _MERGE_COLUMNS if columns else ("file_size",)
        present = [c for c in wanted if c in names]
        keys = rule.key_columns(names) if rule is not None and not rule.by_order else []
        return (
            frame.select(pl.col("id").cast(pl.Int64), "md5", *present, *keys)
            .with_row_index("rank")
            .collect()
        )

    def _first_holders(
        self,
        frames: Mapping[str, pl.DataFrame],
        dbs: list[str],
        query: QueryBase,
        *,
        ordered: bool = True,
        rule: PreferRule | None = None,
    ) -> pl.DataFrame:
        """``any``: each image given to the first database selecting it -- or the one
        ``rule`` prefers -- then every image ordered as :meth:`page` orders them."""
        if not frames:
            return pl.DataFrame(schema=_ROWS_SCHEMA)
        # In priority order already, the site as a small number until the end: on a
        # million posts a site, a text key per row and a sort by site held 600 MB.
        order = [db for db in dbs if db in frames]
        # Each site's images once (a site may hold one twice), and its rows with no md5,
        # which can't be told the same image as another and so stay their own.
        firsts_of, loose = [], []
        for i, db in enumerate(order):
            frame = frames[db].with_columns(pl.lit(i, dtype=pl.UInt8).alias("priority"))
            firsts_of.append(
                frame.filter(pl.col("md5").is_not_null()).unique(
                    "md5", keep="first", maintain_order=True
                )
            )
            loose.append(frame.filter(pl.col("md5").is_null()))
        kept = []
        if rule is None or rule.by_order:
            # Site by site: each keeps the images no earlier site took.
            taken = pl.DataFrame(schema={"md5": pl.String})
            for first, rest in zip(firsts_of, loose, strict=True):
                if taken.height:
                    first = first.join(taken, on="md5", how="anti", maintain_order="left")
                kept += [first, rest]
                taken = pl.concat([taken, first.select("md5")])
        else:
            # Every site's copy compared at once, by the rule's keys alone.
            keys = rule.key_names()
            best = rule.best(pl.concat([f.select("md5", "priority", *keys) for f in firsts_of]))
            for i, (first, rest) in enumerate(zip(firsts_of, loose, strict=True)):
                mine = best.filter(pl.col("priority") == i).select("md5")
                kept += [first.join(mine, on="md5", how="semi", maintain_order="left"), rest]
        firsts = pl.concat(kept, how="diagonal_relaxed")
        column, descending = _sort_key(getattr(query, "sort_by", None))
        if ordered and column in firsts.columns:
            # Posts equal in both come site by site, as :meth:`_union` has them.
            firsts = firsts.sort(
                [column, "rank"],
                descending=[descending, False],
                nulls_last=True,
                maintain_order=True,
            )
        return firsts.with_columns(
            pl.col("priority")
            .replace_strict(list(range(len(order))), order, return_dtype=pl.String)
            .alias("db")
        )

    def _combined(
        self, frames: Mapping[str, pl.DataFrame], how: CombineRule, value: str | None
    ) -> dict[str, pl.DataFrame]:
        """Each database's rows of the images ``how`` keeps, in their own order. A row
        with no md5 is its database's alone."""
        ctx = self._combine_context()
        keep = how.keep(ctx, value)
        held = self._held({db: frame["md5"] for db, frame in frames.items()})
        kept = held.filter(keep)["md5"]
        out = {}
        for db, frame in frames.items():
            alone = (
                pl.DataFrame(
                    {"held": [1 << ctx.dbs.index(db)], "holders": [1]},
                    schema={"held": pl.Int64, "holders": pl.UInt32},
                )
                .select(keep)
                .item()
            )
            out[db] = frame.filter(
                pl.col("md5").is_in(kept.implode())
                | (pl.col("md5").is_null() & pl.lit(bool(alone)))
            )
        return out

    # -- a page of merged results ----------------------------------------------------------

    def page(
        self,
        query: QueryBase,
        offset: int = 0,
        limit: int = 60,
        *,
        combine: Combine = "any",
        prefer: str = "order",
        shape_across: bool = False,
    ) -> CatalogPage:
        """Rows ``offset`` to ``offset + limit`` of the merged results, the images the
        ``combine`` rule keeps, each the post of the database ``prefer`` names
        (:mod:`~boorulab.prefer`). ``any`` asks each site for a page's worth; any other
        rule needs every site's whole selection to say which images it keeps, so its
        pages are cut from the save's match (:meth:`assign`), kept while the search is
        the same. So are those of a search with shaping steps or a ``top_n``, on each
        site or across them (``shape_across``): what a site keeps of it is in the site's
        own order, so its first rows are not the merged results' first rows."""
        how, _ = self._combine(combine)
        rule = _rule(prefer)
        together = _together(query, shape_across)
        if how.keeps_everything and not _shaped(query):
            return union_page(self, query, offset, limit, rule)
        return assigned_page(self, query, offset, limit, combine, prefer, together)


def _together(query: QueryBase, shape_across: bool) -> bool:
    """Whether the search's shaping runs on the merged selection: asked to, and there
    is some -- a step, or a top_n."""
    return bool(
        shape_across
        and (getattr(query, "shape", None) or getattr(query, "top_n", None) is not None)
    )


def _from_first_rows(query: QueryBase, how: CombineRule, together: bool) -> bool:
    """Whether the match is the sites' first rows merged: the first N of every site's
    pictures together, with no steps and every picture kept
    (:func:`~boorulab.catalog_pages.first_of_merged`)."""
    return together and how.keeps_everything and _first_alone(query)


def _assignment(rows: pl.DataFrame, notes: list[str], dbs: list[str]) -> Assignment:
    """The match of ``rows``: who gives each picture, and the size too, where the
    sites record it -- what a plan adds up before a save."""
    sized = [pl.col("file_size").cast(pl.Int64)] if "file_size" in rows.columns else []
    return Assignment(rows.select("db", "id", "md5", *sized), notes, dbs)


def _combine(combine: str) -> tuple[CombineRule, str | None]:
    """The combine rule ``combine`` names, and its value; a ConfigError naming the rules
    there are."""
    from .combine import parse_combine

    return parse_combine(combine)


def _rule(prefer: str) -> PreferRule:
    """The preference named ``prefer``, or a ConfigError naming the ones there are."""
    from .prefer import PREFER

    return PREFER.lookup(prefer)


def _first_each(keys: list, ids: list) -> dict[str, int]:
    """``keys`` to ``ids``, the first id where a key repeats (a site holding an image
    twice)."""
    out: dict[str, int] = {}
    for key, post_id in zip(keys, ids, strict=True):
        out.setdefault(key, int(post_id))
    return out


def _lists_of_md5s(names: Iterable[str]) -> bool:
    from .lists import read_list

    try:
        return all(_MD5.match(e) for name in names for e in read_list(str(name)))
    except ConfigError:
        return False
