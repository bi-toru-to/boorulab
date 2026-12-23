"""Several databases' merged results in order, and the pages the grid shows of them.

Merged rows have one order whatever each site's own is (:func:`_merge_order`,
:func:`_sort_key`). :meth:`boorulab.catalog.Catalog.page` chooses between the two ways
to cut a page of them: a search each site can be asked a page of is merged from every
site's first rows (:func:`union_page`); any other is cut from the save's own match
(:func:`assigned_page`). Either way the grid shows exactly the posts a save of the same
search takes, in the same order.

Every site's first rows are merged in one place (:func:`_firsts`), which the first N of
several sites together is taken from as well (:func:`first_of_merged`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Mapping, Sequence

import polars as pl

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .catalog import Catalog
    from .options.query import QueryBase
    from .prefer import PreferRule

__all__ = ["CatalogPage", "assigned_page", "first_of_merged", "union_page"]

#: The columns merged rows are ordered by (:func:`_sort_key`), read where a site has them.
_MERGE_COLUMNS = ("created_at", "score", "fav_count", "file_size")
#: How many of a site's rows its pictures are asked about at a time: a page's, and the
#: ones after them to the end of this many. A scroll then asks once, as a site's rows
#: come a window at a time. Asking is a read of the whole database (1.2 s of a
#: six-million-post one), so it is not done a page at a time.
_AHEAD = 1_000
#: The searches a database keeps its answers for, and the pictures of one search.
_ANSWERS_KEPT = 4
_ANSWERS_MOST = 100_000
#: The largest first N of several sites together that is taken from each site's first
#: rows (:func:`first_of_merged`). A larger one is matched from the whole selections:
#: its pictures would be asked about by the hundred thousand.
_FIRST_MOST = 100_000


@dataclass
class CatalogPage:
    """One page of merged results: ``order`` is ``(db, post id)`` per row, ``posts`` each
    database's rows as a PostSet, ``sites`` which databases hold each md5 and its post id
    on each, home first, then the others in the order they were given."""

    order: list[tuple[str, int]]
    posts: dict[str, Any]
    sites: dict[str, dict[str, int]]
    has_more: bool
    notes: list[str] = field(default_factory=list)


def _merge_order(query: QueryBase) -> QueryBase:
    """``query`` asking each site for its posts in the order they are merged by. Merged
    rows are ordered by date when the query's own order isn't comparable across sites
    (none, ids, random); each site's first rows must then be its newest, or which posts
    a page shows would depend on how many it asks for -- the grid's 60 against a
    preview's 5 -- and a later page could hold posts newer than an earlier one's."""
    sort_by = getattr(query, "sort_by", None)
    if _shaped(query):
        # What a site keeps depends on its own order (its first N, one per pool): asking
        # in another order would change the posts, not just their order.
        return query
    column, descending = _sort_key(sort_by)
    if column == "created_at" and sort_by not in ("date_desc", "date_asc"):
        return _with(query, sort_by="date_desc" if descending else "date_asc")
    return query


def _shaped(query: QueryBase) -> bool:
    """Whether the search has shaping steps or keeps its first N: what a site keeps of
    it is then known only from its whole selection, and comes in the site's own order."""
    return bool(getattr(query, "top_n", None) or getattr(query, "shape", None))


def _first_alone(query: QueryBase) -> bool:
    """Whether the search keeps its first N and has no steps: across sites, those are
    the first N of the plain search's merged results, which each site's first rows
    give (:func:`first_of_merged`)."""
    top_n = getattr(query, "top_n", None)
    return bool(top_n and top_n <= _FIRST_MOST and not getattr(query, "shape", None))


def _sort_key(sort_by: str | None) -> tuple[str, bool]:
    """The column merged rows are ordered by, and whether descending. Ids are not
    comparable across sites, so they order by date; no order is newest first."""
    if not sort_by or sort_by == "random":
        return "created_at", True
    column, _, direction = sort_by.rpartition("_")
    if column in ("id", "date", ""):
        column = "created_at"
    return column, direction != "asc"


def _in_order(rows: pl.DataFrame, query: QueryBase) -> pl.DataFrame:
    """Merged rows in the grid's order: by the search's column, then each site's own
    rank; rows equal in both stay as they are, site by site."""
    column, descending = _sort_key(getattr(query, "sort_by", None))
    if column not in rows.columns:
        return rows
    return rows.sort(
        [column, "rank"], descending=[descending, False], nulls_last=True, maintain_order=True
    )


def _with(query: QueryBase, **update: Any) -> QueryBase:
    """``query`` with some filters changed, validated as any query is."""
    data = query.model_dump()
    data.update(update)
    return type(query).model_validate(data)


def _asked(catalog: Catalog, query: QueryBase, own: Any = None) -> tuple[dict[str, Any], list]:
    """``query`` as each database that can be asked it is, in the merged order, and
    what the others say. ``own`` changes a database's query before the order is set."""
    asked: dict[str, QueryBase] = {}
    notes: list[str] = []
    for db in catalog.workspaces:
        t = catalog.translate(query, db)
        notes += t.notes
        if t.query is not None and not t.empty:
            asked[db] = _merge_order(own(t.query) if own else t.query)
    return asked, notes


@dataclass
class _Firsts:
    """Every site's first rows as the merged results have them (:func:`_firsts`)."""

    #: The merged rows in the grid's order: ``priority`` (the site's place in the
    #: order), ``id``, ``md5``, the sort columns and each site's own ``rank``.
    rows: pl.DataFrame
    #: Each site's first copy of each picture among the rows read of it.
    named: dict[str, pl.DataFrame]
    #: How many rows of each site were used.
    taken: dict[str, int]


def _firsts(
    catalog: Catalog,
    asked: Mapping[str, QueryBase],
    need: int,
    query: QueryBase,
    rule: PreferRule,
    read: Any,
) -> _Firsts:
    """At least the first ``need`` rows of the merged results, where there are as
    many: every site's first rows in the merged order, each picture left to the site
    the save gives it to (:meth:`~boorulab.catalog.Catalog.assign`) -- the first in
    the order whose search selects it, or the one ``rule`` prefers -- wherever that
    site's copy comes in its own results.

    ``read(db, n)`` gives a site's first ``n`` rows in its order: ``id``, ``md5``, the
    sort columns it has and the rule's keys.

    A copy further down a site's results than the rows asked for is looked up. Taken
    from the rows at hand alone, a picture two sites hold would be the post of whichever
    shows it first, until the other's copy comes into view: the picture would then move
    down the grid, one post would never be shown, and the grid would differ from the save.

    Looking up reads the whole of the other database, so it is done for a window of
    rows at a time and kept (:func:`_copies`): the next pages of a scroll ask nothing.
    A site that loses rows to another is read further, until it has ``need`` of its own
    or what it was not asked for comes after them (:func:`_out_of_reach`).
    """
    order = list(asked)
    #: Each site's first copy of each picture among the rows read, and whether those
    #: rows are all it has: what a later site's rows are compared with.
    seen: dict[str, tuple[pl.DataFrame, bool]] = {}
    taken: dict[str, int] = {}
    frames: list[pl.DataFrame] = []
    for priority, db in enumerate(order):
        take = need
        while True:
            # To the end of a window: its rows are read together anyway, and the
            # pictures after these are asked about with them.
            reached = read(db, -(-take // _AHEAD) * _AHEAD)
            ahead = reached["md5"].drop_nulls().to_list()
            rows = (
                reached.head(take)
                .select(pl.lit(priority, dtype=pl.Int32).alias("priority"), pl.all())
                .with_row_index("rank")
            )
            whole = rows.height < take
            named = rows.filter(pl.col("md5").is_not_null()).unique(
                "md5", keep="first", maintain_order=True
            )
            mine = _owned(catalog, named, priority, order, asked, seen, rule, ahead)
            # A row with no md5 can't be told the same picture as another: its own.
            kept = pl.concat([mine, rows.filter(pl.col("md5").is_null())]).sort("rank")
            if whole or kept.height >= need or _out_of_reach(frames, rows, need, query):
                break
            # As many more rows as should hold what is missing, by the share of its rows
            # the site kept so far, and half as many again; at most twice as many, so
            # a site that keeps next to none is asked again whether it is out of reach.
            short, share = need - kept.height, kept.height / take
            take += min(take, max(2 * short, int(1.5 * short / share) if share else take))
        taken[db] = take
        seen[db] = (named, whole)
        frames.append(kept)
    merged = pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()
    return _Firsts(_in_order(merged, query), {db: seen[db][0] for db in order}, taken)


def _merge_columns(names: Sequence[str], rule: PreferRule) -> list[Any]:
    """What the merge reads of a site's posts, whose columns are ``names``: the id, the
    md5, the sort columns it has and the keys ``rule`` compares."""
    return [
        pl.col("id").cast(pl.Int64),
        "md5",
        *(c for c in _MERGE_COLUMNS if c in names),
        *([] if rule.by_order else rule.key_columns(names)),
    ]


def union_page(
    catalog: Catalog, query: QueryBase, offset: int, limit: int, rule: PreferRule
) -> CatalogPage:
    """A page of a search each site can be asked a page of, cut from every site's
    first rows in the merged order (:func:`_firsts`). The posts are read a window at a
    time and kept by each site (:meth:`~boorulab.workspace.Workspace.page`)."""
    asked, notes = _asked(catalog, query)
    reached: dict[str, Any] = {}

    def read(db: str, n: int) -> pl.DataFrame:
        reached[db] = catalog.workspaces[db].page(asked[db], 0, n, total=False).posts
        return reached[db].df.select(_merge_columns(reached[db].df.columns, rule))

    if not asked:
        return CatalogPage([], {}, {}, False, notes)
    firsts = _firsts(catalog, asked, offset + limit + 1, query, rule, read)
    order = list(asked)
    window = firsts.rows.slice(offset, limit)
    # Each picture's badges: the sites whose rows read hold it, in the order.
    wanted = pl.DataFrame({"md5": window["md5"].drop_nulls().unique()})
    sites: dict[str, dict[str, int]] = {}
    for db in order:
        held = firsts.named[db].join(wanted, on="md5", how="semi")
        for md5, post_id in zip(held["md5"], held["id"], strict=True):
            sites.setdefault(md5, {})[db] = post_id
    return CatalogPage(
        [(order[p], i) for p, i in zip(window["priority"], window["id"], strict=True)],
        {db: replace(posts, df=posts.df.head(firsts.taken[db])) for db, posts in reached.items()},
        sites,
        firsts.rows.height > offset + limit,
        notes,
    )


def first_of_merged(
    catalog: Catalog, query: QueryBase, rule: PreferRule
) -> tuple[pl.DataFrame, list[str]]:
    """The first ``query.top_n`` pictures of every site's together, for a search with
    no steps: ``db``, ``id``, ``md5`` and the sort columns in the grid's order, and
    what the sites that can't be asked say.

    They are the first N rows of the same search without its N, so they are merged from
    each site's first rows, as a page of that search is (:func:`_firsts`), and not from
    every site's whole selection: of two six-million-post sites that would hold twelve
    million rows to keep a hundred. Only the ids, md5s and sort columns are read.
    """
    from .merged_shaping import unshaped

    asked, notes = _asked(catalog, query, unshaped)
    order = list(asked)

    def read(db: str, n: int) -> pl.DataFrame:
        ws = catalog.workspaces[db]
        ids = ws.first_ids(asked[db], n)
        base = ws.scan()
        rows = (
            base.filter(pl.col("id").is_in(ids.unique().implode()))
            .select(_merge_columns(base.collect_schema().names(), rule))
            .collect()
        )
        # In the site's order, as the ids are.
        return pl.DataFrame({"id": ids.cast(pl.Int64)}).join(
            rows, on="id", how="left", maintain_order="left"
        )

    if not asked:
        return pl.DataFrame(schema={"db": pl.String, "id": pl.Int64, "md5": pl.String}), notes
    n = query.top_n or 0
    firsts = _firsts(catalog, asked, n, query, rule, read).rows.head(n)
    places = list(range(len(order)))
    db = pl.col("priority").replace_strict(places, order, return_dtype=pl.String).alias("db")
    return firsts.with_columns(db), notes


def _owned(
    catalog: Catalog,
    named: pl.DataFrame,
    priority: int,
    order: list[str],
    asked: Mapping[str, QueryBase],
    read: Mapping[str, tuple[pl.DataFrame, bool]],
    rule: PreferRule,
    ahead: Sequence[str] = (),
) -> pl.DataFrame:
    """The rows of ``named`` -- a site's first rows, one a picture -- that are that
    site's in the merged results: the pictures no site before it in the order
    selects, or with a ``rule`` the ones whose copy here is the preferred one.
    ``ahead`` are the pictures of the site's next rows, asked about with these."""
    if named.is_empty():
        return named
    keys = [] if rule.by_order else rule.key_names()
    md5s = named.select("md5")
    others = []
    # With the order alone deciding, only the sites before this one can take a picture.
    for place, other in enumerate(order[:priority] if rule.by_order else order):
        if place == priority:
            continue
        if other in read:
            rows, whole = read[other]
            found = rows.join(md5s, on="md5", how="semi").select("md5", *keys)
            if not whole:  # its copy may be further down than the rows read
                rest = md5s.join(found, on="md5", how="anti")["md5"].to_list()
                more = _copies(catalog, other, asked[other], rest, rule, ahead)
                found = pl.concat([found, more])
        else:
            found = _copies(catalog, other, asked[other], md5s["md5"].to_list(), rule, ahead)
        others.append(found.with_columns(pl.lit(place, dtype=pl.Int32).alias("priority")))
    if not others:
        return named
    if rule.by_order:
        taken = pl.concat(others).select("md5").unique()
        return named.join(taken, on="md5", how="anti", maintain_order="left")
    copies = pl.concat([named.select("md5", *keys, "priority"), *others])
    best = rule.best(copies).filter(pl.col("priority") == priority).select("md5")
    return named.join(best, on="md5", how="semi", maintain_order="left")


def _out_of_reach(
    frames: list[pl.DataFrame], rows: pl.DataFrame, need: int, query: QueryBase
) -> bool:
    """Whether the rows a site was not asked for all come after the page: the sites
    before it (``frames``, their own rows) fill ``need`` rows already, and the last of
    ``rows`` -- what was read of this one -- comes after the last of those. A site
    whose pictures are mostly another's needs no page of its own then: reading it until
    it had one would read every row it has."""
    if not frames or rows.is_empty():
        return False
    before = _in_order(pl.concat(frames, how="diagonal_relaxed"), query)
    if before.height < need:
        return False
    # The best place a row not read can have: the last one read's, a rank further on.
    edge = rows.tail(1).with_columns(pl.col("rank") + 1)
    pair = _in_order(pl.concat([before.slice(need - 1, 1), edge], how="diagonal_relaxed"), query)
    return bool(pair["priority"][0] != edge["priority"][0])


def _copies(
    catalog: Catalog,
    db: str,
    query: QueryBase,
    md5s: list,
    rule: PreferRule,
    ahead: Sequence[str] = (),
) -> pl.DataFrame:
    """``db``'s first copy, in its own results, of each of ``md5s`` that ``query``
    selects there: ``md5`` and, with a rule that compares, its keys."""
    keys = [] if rule.by_order else rule.key_names()
    return _answers(catalog, db, query, md5s, rule, ahead).select("md5", *keys)


def _answers(
    catalog: Catalog,
    db: str,
    query: QueryBase,
    md5s: Sequence[str],
    rule: PreferRule | None = None,
    ahead: Sequence[str] = (),
) -> pl.DataFrame:
    """Which of ``md5s`` ``query`` selects on ``db``: ``md5``, the ``id`` of its first
    copy in the database's own results and, with a ``rule`` that compares, its keys.

    The database is asked only about pictures not asked about before, and then about
    ``ahead`` too; the answers are kept on its workspace while the search is the same
    and it is not reloaded. Only the md5s and what the rule compares are read, not
    the posts: asked as a search of whole posts, each question would hold several
    hundred megabytes more."""
    compared = rule is not None and not rule.by_order
    keys = rule.key_names() if rule is not None and compared else []
    schema = {"md5": pl.String, "id": pl.Int64, **dict.fromkeys(keys, pl.Float64)}
    found = pl.DataFrame(schema=schema)
    md5s = [m for m in dict.fromkeys(md5s) if m]
    if not md5s:
        return found
    ws = catalog.workspaces[db]
    memo, lock = getattr(ws, "_copies_memo", None), getattr(ws, "_lock", None)
    generation = getattr(ws, "_memo_generation", 0)
    identity = getattr(query, "identity", None)
    key = (identity() if identity else repr(query), rule.name if rule and compared else None)
    known: frozenset[str] = frozenset()
    if memo is not None and lock is not None:
        with lock:
            if key in memo:
                memo.move_to_end(key)
                known, found = memo[key]
    if not known.issuperset(md5s):
        new = [m for m in dict.fromkeys([*md5s, *ahead]) if m and m not in known]
        rows = catalog._selected(
            db, _with(query, only_ids=tuple(new)), ordered=True, columns=False, rule=rule
        )
        first = rows.select(*schema).unique("md5", keep="first", maintain_order=True)
        known, found = known.union(new), pl.concat([found, first])
        if memo is not None and lock is not None and len(known) <= _ANSWERS_MOST:
            with lock:
                if generation == getattr(ws, "_memo_generation", 0):
                    memo[key] = (known, found)
                    while len(memo) > _ANSWERS_KEPT:
                        memo.popitem(last=False)
    wanted = pl.DataFrame({"md5": md5s}, schema={"md5": pl.String})
    return found.join(wanted, on="md5", how="semi")


def assigned_page(
    catalog: Catalog,
    query: QueryBase,
    offset: int,
    limit: int,
    combine: str,
    prefer: str,
    together: bool = False,
) -> CatalogPage:
    """A page cut from the save's own match (:meth:`~boorulab.catalog.Catalog.assign`),
    kept while the search is the same: for a rule that needs every site's whole
    selection, and for a search whose steps or best N give each site an order of its own.

    The posts of the page, and which sites also hold each picture, are read for the
    window of rows the page is in and kept with the match, so a scroll reads each
    database once a window and not once a page. A picture is marked as on every
    database whose search selects it before any steps: what a site's steps would keep
    of a handful of pictures says nothing of what they keep of its whole selection.
    """
    from .merged_shaping import unshaped

    found = catalog.assign(query, combine=combine, prefer=prefer, shape_across=together)
    window = found.rows.slice(offset, limit)
    first = offset // _AHEAD * _AHEAD
    around = found.rows.slice(first, -(-(offset + limit) // _AHEAD) * _AHEAD - first)
    posts = {}
    for db in catalog.workspaces:
        ids = window.filter(pl.col("db") == db)["id"]
        if len(ids):
            posts[db] = _posts(catalog, found, db, ids, (first, around.height), around)
    # Each image's badges: every database whose search selects it, home first.
    md5s = window["md5"].drop_nulls().to_list()
    ahead = around["md5"].drop_nulls().to_list()
    sites: dict[str, dict[str, int]] = {}
    for db in catalog.workspaces:
        t = catalog.translate(query, db)
        if t.query is None:
            continue
        held = _answers(catalog, db, unshaped(t.query), md5s, ahead=ahead)
        for md5, post_id in zip(held["md5"], held["id"], strict=True):
            sites.setdefault(md5, {})[db] = post_id
    return CatalogPage(
        list(window.select("db", "id").iter_rows()),
        posts,
        sites,
        found.rows.height > offset + limit,
        list(found.notes),
    )


def _posts(
    catalog: Catalog, found: Any, db: str, ids: pl.Series, window: tuple, around: pl.DataFrame
) -> Any:
    """``db``'s posts with ``ids``, whole. Read with the rest of ``around`` -- the
    window of the match the page is in -- and kept with the match (the last window):
    finding posts by id reads the database's id column through, the same for 1,000 as
    for 60."""
    from .collect import PostSet, rows_for

    ws = catalog.workspaces[db]
    rows = found.read.get((db, window))
    if rows is None:
        base = ws.scan()
        schema = base.collect_schema()
        mine = around.filter(pl.col("db") == db).select(pl.col("id").cast(schema["id"]))
        rows = rows_for(base, mine, schema)
        for old in [k for k in found.read if k[1] != window]:
            found.read.pop(old, None)
        found.read[(db, window)] = rows
    wanted = ids.cast(rows.schema["id"])
    return PostSet(
        df=rows.filter(pl.col("id").is_in(wanted.implode())), workspace=ws, origin="page"
    )
