"""Saving what a several-site grid shows: the whole merged selection, each picture given
to one site (:meth:`boorulab.catalog.Catalog.assign`), and file names that no two sites'
parts share (:func:`boorulab.download.plan.resolve_across`).

Three small sites partly overlap (``tests.fixtures.OVERLAP_POSTS``): picture E is on all
three, D on "one" and "two", G on "two" and "three", and each site numbers its posts from
1, so the same id is a different picture on each. The grid's pages are the reference: a
save must hold exactly what the grid shows, in its order. Sample data is SFW.
"""

from __future__ import annotations

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.catalog import Catalog
from boorulab.db import build_database
from boorulab.download.plan import plan_downloads, resolve_across
from boorulab.errors import BooruLabError
from boorulab.options import DownloadOptions

from . import fixtures
from .fixtures import overlap_md5

SITES = ("one", "two", "three")


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    out = {}
    for name in SITES:
        root = tmp_path_factory.mktemp(f"overlap_{name}")
        fixtures.write_overlap_exports(root / "samples", name)
        build_database(root, site="e621")
        out[name] = Workspace(root).load_db()
    return out


def catalog(ws, order=SITES):
    return Catalog({name: ws[name] for name in order})


def pictures(assignment) -> list[tuple[str, str]]:
    """(site, picture letter) per row, in order."""
    letter = {overlap_md5(p): p for p in "ABCDEFGH"}
    return [(db, letter[m]) for db, m in assignment.rows.select("db", "md5").iter_rows()]


def test_each_picture_goes_to_the_first_site_that_has_it(ws):
    got = catalog(ws).assign(Query())
    assert pictures(got) == [
        ("three", "H"),
        ("two", "G"),
        ("two", "F"),
        ("one", "E"),
        ("one", "D"),
        ("one", "C"),
        ("one", "B"),
        ("one", "A"),
    ]
    assert got.counts() == {"one": 5, "two": 2, "three": 1}
    assert got.ids("two").to_list() == [4, 3]


def test_the_users_order_decides_which_site_gives_a_shared_picture(ws):
    got = catalog(ws, ("three", "two", "one")).assign(Query())
    assert pictures(got) == [
        ("three", "H"),
        ("three", "G"),
        ("three", "E"),
        ("two", "F"),
        ("two", "D"),
        ("one", "C"),
        ("one", "B"),
        ("one", "A"),
    ]
    assert got.counts() == {"three": 3, "two": 2, "one": 3}


QUERIES = [
    Query(),
    Query(require="river"),
    Query(require="forest", exclude="lake"),
    Query(sort_by="score_desc"),
    Query(sort_by="date_asc"),
    Query(min_score=20),
]


PREFERS = ["order", "most_tags", "score"]
COMBINES = ["any", "every", "only", "at_least:2"]


@pytest.mark.parametrize("prefer", PREFERS)
@pytest.mark.parametrize("order", [SITES, ("two", "three", "one"), ("three", "one", "two")])
@pytest.mark.parametrize("combine", COMBINES)
@pytest.mark.parametrize("query", QUERIES, ids=lambda q: repr(q.filter_values()) or "all")
def test_a_save_holds_exactly_what_the_grid_shows(ws, order, combine, query, prefer):
    cat = catalog(ws, order)
    page = cat.page(query, 0, 500, combine=combine, prefer=prefer)
    got = cat.assign(query, combine=combine, prefer=prefer)
    assert list(got.rows.select("db", "id").iter_rows()) == page.order


@pytest.mark.parametrize("prefer", PREFERS)
@pytest.mark.parametrize("order", [SITES, ("three", "one", "two")])
@pytest.mark.parametrize("combine", COMBINES)
@pytest.mark.parametrize("query", QUERIES + [Query(top_n=3, sort_by="score_desc")], ids=repr)
def test_a_save_without_the_grids_order_gives_the_same_pictures_to_the_same_sites(
    ws, order, combine, query, prefer
):
    cat = catalog(ws, order)
    ordered = cat.assign(query, combine=combine, prefer=prefer)
    unordered = cat.assign(query, combine=combine, ordered=False, prefer=prefer)
    as_set = lambda a: sorted(a.rows.select("db", "id", "md5").iter_rows())  # noqa: E731
    assert as_set(unordered) == as_set(ordered)


def test_every_and_only_are_the_home_sites_pictures(ws):
    cat = catalog(ws)
    assert pictures(cat.assign(Query(), combine="every")) == [("one", "E")]
    assert sorted(pictures(cat.assign(Query(), combine="only"))) == [
        ("one", "A"),
        ("one", "B"),
        ("one", "C"),
    ]


def test_a_site_the_search_cannot_be_asked_of_gives_nothing_and_says_so(ws):
    got = catalog(ws).assign(Query(only_ids=("1", "2")))
    assert set(got.rows["db"]) == {"one"}
    assert got.counts() == {"one": 2, "two": 0, "three": 0}
    assert any("left out" in note for note in got.notes)


def test_holders_name_every_site_with_a_picture_whatever_its_search(ws):
    held = catalog(ws).holders([overlap_md5("E"), overlap_md5("G"), overlap_md5("A")])
    by = {}
    for md5, db, post_id in held.iter_rows():
        by.setdefault(md5, []).append((db, post_id))
    assert by == {
        overlap_md5("E"): [("one", 5), ("two", 2), ("three", 1)],
        overlap_md5("G"): [("two", 4), ("three", 2)],
        overlap_md5("A"): [("one", 1)],
    }


def test_combine_is_checked(ws):
    with pytest.raises(BooruLabError, match="combine"):
        catalog(ws).assign(Query(), combine="most")
    for wrong, why in (
        ("at_least", "needs a value"),
        ("at_least:0", "whole number"),
        ("at_least:two", "whole number"),
        ("any:2", "takes no value"),
    ):
        with pytest.raises(BooruLabError, match=why):
            catalog(ws).assign(Query(), combine=wrong)
        with pytest.raises(BooruLabError, match=why):
            catalog(ws).page(Query(), combine=wrong)


# -- which pictures, by which sites hold them ------------------------------------------------
#
# D is on one and two, E on all three, G on two and three; the rest on one site each.


def test_at_least_n_keeps_the_pictures_that_many_sites_hold(ws):
    cat = catalog(ws)
    two = cat.assign(Query(), combine="at_least:2")
    assert sorted(pictures(two)) == [("one", "D"), ("one", "E"), ("two", "G")]
    assert (
        list(two.rows.select("db", "id").iter_rows())
        == cat.page(Query(), 0, 60, combine="at_least:2").order
    )
    assert pictures(cat.assign(Query(), combine="at_least:3")) == [("one", "E")]
    assert sorted(pictures(cat.assign(Query(), combine="at_least:1"))) == sorted(
        pictures(cat.assign(Query()))
    )


def test_the_combined_count_follows_the_rule(ws):
    cat = catalog(ws)
    counted = {
        how: cat.combined_count(Query(), how)
        for how in ("any", "every", "only", "at_least:2", "at_least:4")
    }
    assert counted == {"any": 8, "every": 1, "only": 3, "at_least:2": 3, "at_least:4": 0}


def test_a_page_of_a_rule_names_every_site_holding_each_picture(ws):
    page = catalog(ws).page(Query(), 0, 60, combine="at_least:2")
    assert page.sites[overlap_md5("G")] == {"two": 4, "three": 2}
    assert page.sites[overlap_md5("E")] == {"one": 5, "two": 2, "three": 1}
    assert not page.has_more
    first = catalog(ws).page(Query(), 0, 2, combine="at_least:2")
    rest = catalog(ws).page(Query(), 2, 2, combine="at_least:2")
    assert first.has_more and not rest.has_more
    assert first.order + rest.order == page.order


def test_an_extensions_rule_is_used_with_its_value(ws):
    from boorulab.combine import COMBINE, CombineRule, register_combine

    register_combine(
        CombineRule(
            "not_on_test",
            "Not on {db}",
            keep=lambda ctx, value: ~ctx.on(value),
            takes="database",
        )
    )
    try:
        cat = catalog(ws)
        got = cat.assign(Query(), combine="not_on_test:two")
        assert sorted(pictures(got)) == [("one", "A"), ("one", "B"), ("one", "C"), ("three", "H")]
        assert cat.combined_count(Query(), "not_on_test:two") == 4
        # A database the search doesn't have is named, not taken as holding nothing.
        with pytest.raises(BooruLabError, match="no database named 'four'"):
            cat.combined_count(Query(), "not_on_test:four")
        with pytest.raises(BooruLabError, match="no database named 'four'"):
            cat.page(Query(), combine="not_on_test:four")
        with pytest.raises(BooruLabError, match="needs a value"):
            cat.assign(Query(), combine="not_on_test")
    finally:
        COMBINE.discard("not_on_test")


# -- whose post a shared picture is ----------------------------------------------------------
#
# E is on all three (tags 3, 3, 2; scores 10, 15, 5), D on one and two (2 tags each; 20,
# 25), G on two and three (1 tag each; 45, 55).


def test_the_highest_scored_post_gives_a_shared_picture(ws):
    got = catalog(ws).assign(Query(), prefer="score")
    chosen = {letter: db for db, letter in pictures(got)}
    assert {k: chosen[k] for k in "DEG"} == {"D": "two", "E": "two", "G": "three"}
    # A picture on one site alone is that site's whatever the rule.
    assert {k: chosen[k] for k in "ABCFH"} == {
        "A": "one",
        "B": "one",
        "C": "one",
        "F": "two",
        "H": "three",
    }
    assert got.counts() == {"one": 3, "two": 3, "three": 2}


def test_the_best_tagged_post_wins_and_the_order_breaks_a_tie(ws):
    got = catalog(ws, ("three", "two", "one")).assign(Query(), prefer="most_tags")
    chosen = {letter: db for db, letter in pictures(got)}
    # E: three has 2 tags, two and one 3 -- two comes first of those. D and G tie.
    assert {k: chosen[k] for k in "DEG"} == {"D": "two", "E": "two", "G": "three"}


def test_every_takes_each_picture_from_the_preferred_site_in_the_home_sites_order(ws):
    cat = catalog(ws)
    assert pictures(cat.assign(Query(), combine="every", prefer="score")) == [("two", "E")]
    page = cat.page(Query(), 0, 60, combine="every", prefer="score")
    assert page.order == [("two", 2)]
    assert page.sites[overlap_md5("E")] == {"one": 5, "two": 2, "three": 1}


def test_only_has_nothing_to_prefer(ws):
    cat = catalog(ws)
    assert cat.assign(Query(), combine="only", prefer="score").rows.equals(
        cat.assign(Query(), combine="only").rows
    )


def test_an_extensions_rule_is_used_and_a_site_without_its_column_comes_last(ws):
    import polars as pl

    from boorulab.prefer import PREFER, PreferRule, register_prefer

    register_prefer(
        PreferRule(
            "oldest_test",
            "The oldest post",
            columns=("created_at",),
            keys=lambda: [(pl.col("created_at").dt.epoch("s"), False)],
        )
    )
    register_prefer(
        PreferRule(
            "absent_test",
            "A column no site has",
            columns=("no_such_column",),
            keys=lambda: [(pl.col("no_such_column"), True)],
        )
    )
    try:
        cat = catalog(ws, ("three", "two", "one"))
        # E was posted on day 9 on one, 10 on two, 12 on three; D 7 and 8; G 13 and 14.
        chosen = {letter: db for db, letter in pictures(cat.assign(Query(), prefer="oldest_test"))}
        assert {k: chosen[k] for k in "DEG"} == {"D": "one", "E": "one", "G": "two"}
        # Nobody has the column: the order alone decides, as "order" does.
        absent = cat.assign(Query(), prefer="absent_test")
        assert absent.rows.equals(cat.assign(Query()).rows)
    finally:
        PREFER.discard("oldest_test")
        PREFER.discard("absent_test")


def test_the_preference_is_checked_and_kept_apart_in_the_memo(ws):
    cat = catalog(ws)
    with pytest.raises(BooruLabError, match="most_tags"):
        cat.assign(Query(), prefer="newest")
    with pytest.raises(BooruLabError, match="score"):
        cat.page(Query(), prefer="newest")
    by_order = cat.assign(Query())
    by_score = cat.assign(Query(), prefer="score")
    assert by_order.counts() != by_score.counts()


# -- shaping the merged selection as one --------------------------------------------------
#
# Every post is from 2025; scores: A 50, B 40, C 30, D 20/25, E 10/15/5, F 35, G 45/55, H 60.

ONE_A_YEAR = Query(shape=({"op": "limit_per", "group": "year", "n": 1},))


def test_a_shaping_step_counts_every_sites_pictures_together(ws):
    cat = catalog(ws)
    # Each site's best of the year: one's A, two's G, three's H.
    assert sorted(pictures(cat.assign(ONE_A_YEAR))) == [("one", "A"), ("three", "H"), ("two", "G")]
    # All of them together: H alone.
    together = cat.assign(ONE_A_YEAR, shape_across=True)
    assert pictures(together) == [("three", "H")]
    assert cat.page(ONE_A_YEAR, 0, 60, shape_across=True).order == [("three", 3)]
    assert cat.combined_count(ONE_A_YEAR, shape_across=True) == 1


def test_top_n_together_is_the_best_n_of_every_site(ws):
    best = Query(top_n=3, sort_by="score_desc")
    cat = catalog(ws)
    assert len(cat.assign(best).rows) == 8  # three a site, merged
    together = cat.assign(best, shape_across=True)
    # G is two's post (the first site that has it), at its score there, 45.
    assert pictures(together) == [("three", "H"), ("one", "A"), ("two", "G")]
    assert sorted(pictures(cat.assign(best, shape_across=True, ordered=False))) == sorted(
        pictures(together)
    )


# -- scrolling: sites too large for one page ------------------------------------------------

MANY = {"one": 300, "two": 260, "three": 120}
THREE_AN_ARTIST = ({"op": "limit_per", "group": "artist", "n": 3},)
#: Searches a grid is scrolled through, by what they try: a plain one, each order, a
#: filter, steps and a first N in an order the sites share and in one they don't.
SCROLLED = {
    "everything": (Query(), False),
    "best first": (Query(sort_by="score_desc"), False),
    "oldest first": (Query(sort_by="date_asc"), False),
    "shuffled": (Query(sort_by="random", seed=3), False),
    "river": (Query(require="river"), False),
    "three an artist": (Query(shape=THREE_AN_ARTIST), False),
    "three an artist, best first": (Query(shape=THREE_AN_ARTIST, sort_by="score_desc"), False),
    "three an artist of every site": (Query(shape=THREE_AN_ARTIST), True),
    "best 100": (Query(top_n=100, sort_by="score_desc"), False),
    "first 100": (Query(top_n=100), False),
    "100 at random": (Query(top_n=100, sort_by="random", seed=3), False),
}


@pytest.fixture(scope="module")
def many(tmp_path_factory):
    """Three sites of a few hundred posts. A quarter of "two" and "three" are pictures
    "one" has too, posted on another day with another score, so a picture's copies come
    at different places in each site's results."""
    import random

    rng = random.Random(7)
    artists = [f"artist_{i:02d}" for i in range(40)]
    posts = []
    for site, count in MANY.items():
        for pid in range(1, count + 1):
            picture = f"one{pid}" if pid % 4 == 0 else f"{site}{pid}"
            words = f"{rng.choice(artists)} {rng.choice(['forest', 'river', 'lake'])}"
            posts.append((site, pid, picture, words, rng.randint(0, 500), rng.randint(1, 28)))
    tags = [*fixtures.OVERLAP_TAGS, *((artist, 1, 5) for artist in artists)]
    out = {}
    for name in MANY:
        root = tmp_path_factory.mktemp(f"many_{name}")
        fixtures.write_overlap_exports(root / "samples", name, posts, tags)
        build_database(root, site="e621")
        out[name] = Workspace(root).load_db()
    return out


@pytest.mark.parametrize("prefer", PREFERS)
@pytest.mark.parametrize("order", [("one", "two"), ("two", "one"), ("three", "one", "two")])
@pytest.mark.parametrize("search", SCROLLED)
def test_scrolling_shows_each_post_of_the_save_once_in_its_order(many, order, search, prefer):
    """The grid, a page of 60 at a time, shows exactly the save's posts in its order.

    Two things broke it. What a site keeps of a search with steps or a first N is in the
    site's own order, so each site's first rows weren't the merged results' first rows,
    and they changed with how many were asked for. And a picture two sites hold was the
    post of whichever showed it first, until the other's copy came into view. Either
    way a scrolled grid repeated pictures and never showed some posts."""
    query, together = SCROLLED[search]
    cat = catalog(many, order)
    whole = list(
        cat.assign(query, prefer=prefer, shape_across=together).rows.select("db", "id").iter_rows()
    )
    assert len(whole) > 60  # more than a page
    seen: list[tuple[str, int]] = []
    while True:
        page = cat.page(query, len(seen), 60, prefer=prefer, shape_across=together)
        seen += page.order
        if not page.has_more:
            break
        assert len(page.order) == 60, "more was promised and a short page came"
    assert len(set(seen)) == len(seen)  # no post twice
    assert set(seen) == set(whole)  # none left out, none that a save wouldn't hold
    assert seen == whole
    assert cat.page(query, 0, 480, prefer=prefer, shape_across=together).order == whole[:480]


def test_a_picture_is_looked_up_only_where_its_copy_may_be_out_of_sight(ws, many, monkeypatch):
    """Whose post a shared picture is needs a site's copy that is further down than the
    rows read. With the order deciding, only the sites before one are asked, and not
    where every row of theirs was read; a rule that compares copies asks every site."""
    asked = []
    from boorulab import catalog_pages

    looked_up = catalog_pages._copies

    def counting(catalog, db, query, md5s, rule, *more):
        asked.append(db)
        return looked_up(catalog, db, query, md5s, rule, *more)

    monkeypatch.setattr(catalog_pages, "_copies", counting)
    catalog(ws).page(Query(), 0, 60)  # eight pictures: each site's rows are all it has
    assert asked == []
    catalog(many, ("one", "two", "three")).page(Query(), 0, 60)
    assert set(asked) == {"one", "two"}  # nothing is asked of the last site
    asked.clear()
    catalog(many, ("one", "two", "three")).page(Query(), 0, 60, prefer="score")
    assert set(asked) == {"one", "two", "three"}  # the best copy may be on any of them


def scrolled(cat, query, **how) -> list[tuple[str, int]]:
    """Every row of the grid, a page of 60 at a time, as scrolling to its end shows them."""
    seen: list[tuple[str, int]] = []
    while True:
        page = cat.page(query, len(seen), 60, **how)
        seen += page.order
        if not page.has_more:
            return seen


@pytest.fixture()
def questions(many, monkeypatch):
    """The databases asked which pictures a search selects, one name a question, from
    cold: each is a read of the whole database, whichever way it is asked."""
    asked: list[str] = []
    selected = Catalog._selected

    def selecting(self, db, query, **how):
        asked.append(db)
        return selected(self, db, query, **how)

    monkeypatch.setattr(Catalog, "_selected", selecting)
    for name, site in many.items():
        site.clear_caches()
        collect = site.collect

        def collecting(query, _name=name, _collect=collect, **how):
            asked.append(_name)
            return _collect(query, **how)

        monkeypatch.setattr(site, "collect", collecting)
    return asked


@pytest.mark.parametrize(("ahead", "most"), [(1_000, 1), (100, 3)])
def test_a_scroll_asks_a_database_about_a_picture_once(many, questions, monkeypatch, ahead, most):
    """Whose post a shared picture is, is asked of a database for a window of rows at a
    time and kept while the search is the same -- not asked again on every page.

    Measured on a six-million-post database searched with a small one: every page
    scrolled read the big one again, 2.6 s a page where it had been 0.02 s."""
    from boorulab import catalog_pages

    monkeypatch.setattr(catalog_pages, "_AHEAD", ahead, raising=False)
    cat = catalog(many, ("one", "two"))
    whole = list(cat.assign(Query()).rows.select("db", "id").iter_rows())
    questions.clear()
    assert scrolled(cat, Query()) == whole  # five pages of "two" and more of "one"
    assert set(questions) == {"one"}
    assert len(questions) <= most  # "two" has 260 posts: one window of 1,000, three of 100
    questions.clear()
    assert scrolled(cat, Query()) == whole
    assert questions == []  # scrolled again, nothing is asked


@pytest.mark.parametrize("together", [False, True])
def test_a_scroll_of_a_search_with_steps_reads_each_database_once(
    many, questions, monkeypatch, together
):
    """A search with steps is paged from the save's match. The page's posts, and the
    marks saying which sites hold each picture, are read for the window of rows the
    page is in and kept with the match. Read for each page, every page scrolled was two
    reads of each database: 2.6 s a page of a six-million-post one, and memory that
    grew with every page."""
    from boorulab import collect

    reads = []
    rows_for = collect.rows_for

    def reading(*args):
        reads.append(1)
        return rows_for(*args)

    monkeypatch.setattr(collect, "rows_for", reading)
    cat = catalog(many, ("one", "two"))
    query = Query(shape=THREE_AN_ARTIST)
    whole = list(cat.assign(query, shape_across=together).rows.select("db", "id").iter_rows())
    assert len(whole) >= 120  # two pages and more
    questions.clear()
    seen = []
    while len(seen) < len(whole):
        page = cat.page(query, len(seen), 60, shape_across=together)
        seen += page.order
        # Each row is its own database's post of the picture, and is marked so.
        for db, posts in page.posts.items():
            for i, md5 in zip(posts.ids(), posts.md5s(), strict=True):
                assert (db, i) in page.order and page.sites[md5][db] == i
        assert sum(len(posts) for posts in page.posts.values()) == len(page.order)
    assert seen == whole
    assert len(questions) <= 2  # the marks: each database asked once
    assert len(reads) <= 2  # the posts: each database read once
    again = len(reads)
    questions.clear()
    assert scrolled(cat, query, shape_across=together) == whole
    assert questions == [] and len(reads) == again


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize("search", ["three an artist", "best 100", "first 100"])
def test_the_count_the_grid_and_the_save_of_a_search_with_steps_are_one_match(
    many, monkeypatch, search, together
):
    """A search with steps or a first N is counted from the save's own match, which the
    grid's pages are then cut from and a save's plan reads: worked out once, where the
    count, the first page and the plan each did (ten seconds each on two
    six-million-post sites). Counted apart from it, a first N on each site counted every
    post the sites have."""
    matched = []
    match = Catalog._assign

    def matching(self, *args, **how):
        matched.append(1)
        return match(self, *args, **how)

    monkeypatch.setattr(Catalog, "_assign", matching)
    for site in many.values():
        site.clear_caches()
    query = SCROLLED[search][0]
    cat = catalog(many, ("one", "two"))
    counted = cat.combined_count(query, shape_across=together)
    shown = scrolled(cat, query, shape_across=together)
    saved = cat.assign(query, ordered=False, shape_across=together)
    assert counted == len(shown) == saved.rows.height
    assert sorted(saved.rows.select("db", "id").iter_rows()) == sorted(shown)
    assert len(matched) == 1


@pytest.mark.parametrize("prefer", PREFERS)
@pytest.mark.parametrize("search", ["everything", "best first", "oldest first", "river"])
def test_a_site_whose_pictures_are_all_anothers_is_not_read_to_its_end(
    many, monkeypatch, search, prefer
):
    """Every picture of the second database is the first's too (a site and its mirror, a
    database ticked under two names), so none of its rows is its own. It is read until
    its rows come after the page, not until it has a page of its own: that was every row
    it has, a few more at each try."""
    from boorulab import catalog_pages

    monkeypatch.setattr(catalog_pages, "_AHEAD", 100, raising=False)
    query = SCROLLED[search][0]
    twin = Catalog({"a": many["one"], "b": many["one"]})
    whole = list(twin.assign(query, prefer=prefer).rows.select("db", "id").iter_rows())
    assert {db for db, _ in whole} == {"a"}
    limits = []
    page = many["one"].page

    def paging(query, offset=0, limit=100, **how):
        limits.append(limit)
        return page(query, offset, limit, **how)

    monkeypatch.setattr(many["one"], "page", paging)
    assert twin.page(query, 0, 60, prefer=prefer).order == whole[:60]
    assert max(limits) <= 200  # of 300 (river: about 100, all read either way)
    assert scrolled(twin, query, prefer=prefer) == whole


#: A first N of every site's pictures together, by what it tries: one picture, a page,
#: more than a site has, more than they all have, each order, a filter.
FIRSTS = {
    "the newest": Query(top_n=1),
    "the newest 60": Query(top_n=60),
    "the newest 280": Query(top_n=280),
    "more than there are": Query(top_n=5_000),
    "the best 100": Query(top_n=100, sort_by="score_desc"),
    "the oldest 100": Query(top_n=100, sort_by="date_asc"),
    "100 at random": Query(top_n=100, sort_by="random", seed=3),
    "50 of the river": Query(top_n=50, require="river"),
}


def whole_match(cat, monkeypatch, query, **how):
    """The match as every site's whole selection gives it: the reference for one taken
    from the sites' first rows."""
    from boorulab import catalog_pages

    for site in cat.workspaces.values():
        site.clear_caches()
    with monkeypatch.context() as patch:
        patch.setattr(catalog_pages, "_FIRST_MOST", 0, raising=False)
        found = cat.assign(query, shape_across=True, **how)
    for site in cat.workspaces.values():
        site.clear_caches()
    return found


@pytest.mark.parametrize("prefer", PREFERS)
@pytest.mark.parametrize(
    "order", [("one", "two"), ("two", "one"), ("three", "one", "two"), ("one", "one again")]
)
@pytest.mark.parametrize("search", FIRSTS)
def test_the_first_n_of_every_site_together_is_the_whole_matchs_first_n(
    many, monkeypatch, search, order, prefer
):
    """The first N of several sites' pictures together is taken from each site's first
    rows, and is the match their whole selections give: the same pictures from the
    same sites in the same order, with their sizes."""
    from boorulab import catalog_pages
    from boorulab.merged_shaping import unshaped

    monkeypatch.setattr(catalog_pages, "_AHEAD", 100, raising=False)
    query = FIRSTS[search]
    cat = Catalog({name: many[name.split()[0]] for name in order})
    whole = whole_match(cat, monkeypatch, query, prefer=prefer)
    got = cat.assign(query, prefer=prefer, shape_across=True)
    assert got.rows.rows() == whole.rows.rows()
    assert got.rows.columns == whole.rows.columns and got.notes == whole.notes
    # Which is the first N of the same search without its N.
    plain = cat.assign(unshaped(query), prefer=prefer).rows.head(query.top_n)
    assert got.rows.rows() == plain.rows()
    assert scrolled(cat, query, prefer=prefer, shape_across=True) == list(
        whole.rows.select("db", "id").iter_rows()
    )


@pytest.mark.parametrize("prefer", PREFERS)
def test_the_first_n_of_every_site_together_reads_no_site_whole(many, monkeypatch, prefer):
    """A hundred pictures of two sites together were matched from every row both sites
    select: of two six-million-post sites, twelve million rows held at once, and more
    memory than the computer had. They are read from each site's first rows."""
    from boorulab import catalog_pages

    monkeypatch.setattr(catalog_pages, "_AHEAD", 100, raising=False)
    read: list[int] = []
    selected = Catalog._selected

    def selecting(self, db, query, **how):
        rows = selected(self, db, query, **how)
        read.append(rows.height)
        return rows

    monkeypatch.setattr(Catalog, "_selected", selecting)
    for site in many.values():
        site.clear_caches()
        first_ids = site.first_ids

        def first(query, n, _first=first_ids):
            read.append(n)
            return _first(query, n)

        monkeypatch.setattr(site, "first_ids", first)
    cat = catalog(many, ("one", "two"))  # 300 and 260 posts
    query = Query(top_n=60, sort_by="score_desc")
    assert cat.combined_count(query, shape_across=True) == 60
    assert len(cat.page(query, 0, 60, prefer=prefer, shape_across=True).order) == 60
    assert cat.assign(query, prefer=prefer, shape_across=True, ordered=False).rows.height == 60
    assert read and max(read) <= 200


def test_the_first_n_of_every_site_together_is_counted_whatever_the_sites_select(many):
    """The combined count gives up (None) where a site selects more than the cap, as
    counting reads every site's whole selection. A first N together doesn't."""
    cat = catalog(many, ("one", "two"))
    assert cat.combined_count(Query(), cap=100) is None
    assert cat.combined_count(Query(top_n=60), shape_across=True, cap=100) == 60
    # With steps, or kept by which sites have it, the whole selections are still read.
    steps = Query(top_n=60, shape=THREE_AN_ARTIST)
    assert cat.combined_count(steps, shape_across=True, cap=100) is None
    assert cat.combined_count(Query(top_n=60), "every", shape_across=True, cap=100) is None


def test_a_first_n_together_past_the_cap_is_n_where_one_site_holds_as_many(many, monkeypatch):
    """Over the largest N taken from the sites' first rows, counting reads every site's
    whole selection, so past the cap it gave up and the page showed the sites' counts
    added: 200,002 for the first 100,001. One site alone holding N pictures settles it."""
    from boorulab import catalog_pages

    monkeypatch.setattr(catalog_pages, "_FIRST_MOST", 0, raising=False)
    cat = catalog(many, ("one", "two"))  # 300 and 260 posts
    query = Query(top_n=120, sort_by="score_desc")
    assert cat.assign(query, shape_across=True).rows.height == 120  # what a save takes
    for site in many.values():
        site.clear_caches()
    matched = []
    monkeypatch.setattr(Catalog, "assign", lambda *a, **k: matched.append(a))
    assert cat.combined_count(query, shape_across=True, cap=100) == 120
    assert cat.combined_count(query, shape_across=True, prefer="score", cap=100) == 120
    assert matched == []  # counted without matching every site's selection
    # More than any one site holds: not known without reading them all.
    assert cat.combined_count(Query(top_n=301), shape_across=True, cap=100) is None
    # With steps, kept by which sites have it, or each site's own first N: as before.
    steps = Query(top_n=120, shape=THREE_AN_ARTIST)
    assert cat.combined_count(steps, shape_across=True, cap=100) is None
    assert cat.combined_count(query, "every", shape_across=True, cap=100) is None
    assert cat.combined_count(query, cap=100) is None
    # A site may hold a file twice: its posts are then no measure of its pictures.
    same = pl.LazyFrame({"md5": ["0" * 32] * 300})
    for site in many.values():
        monkeypatch.setattr(site, "selection", lambda query: same, raising=False)
    assert cat.combined_count(query, shape_across=True, cap=100) is None


def test_a_first_n_too_large_to_ask_about_is_matched_from_the_whole_selections(many, monkeypatch):
    from boorulab import catalog_pages

    cat = catalog(many, ("one", "two"))
    query = Query(top_n=100, sort_by="score_desc")
    near = cat.assign(query, shape_across=True).rows.rows()
    monkeypatch.setattr(catalog_pages, "_FIRST_MOST", 99, raising=False)
    for site in many.values():
        site.clear_caches()
    asked = []
    monkeypatch.setattr(many["one"], "first_ids", lambda *a: asked.append(a), raising=False)
    assert cat.assign(query, shape_across=True).rows.rows() == near
    assert asked == []


def test_the_first_ids_of_a_search_are_its_pages(many):
    site = many["one"]
    for query in (Query(), Query(sort_by="score_desc", require="river")):
        assert site.first_ids(query, 70).to_list() == site.page(query, 0, 70).posts.ids()
    assert site.first_ids(Query(), 5_000).len() == 300


@pytest.mark.parametrize("combine", COMBINES)
@pytest.mark.parametrize("prefer", PREFERS)
def test_shaped_together_the_grid_and_the_save_agree(ws, combine, prefer):
    cat = catalog(ws, ("two", "three", "one"))
    query = Query(shape=({"op": "top_percent", "q": 0.5},), sort_by="score_desc")
    got = cat.assign(query, combine=combine, prefer=prefer, shape_across=True)
    page = cat.page(query, 0, 500, combine=combine, prefer=prefer, shape_across=True)
    assert list(got.rows.select("db", "id").iter_rows()) == page.order
    unordered = cat.assign(query, combine=combine, prefer=prefer, shape_across=True, ordered=False)
    assert sorted(unordered.rows.select("db", "id").iter_rows()) == sorted(page.order)


def test_a_tag_grouping_matches_every_sites_tags_by_name(tmp_path, monkeypatch):
    """With "river" an artist tag, at most one picture per artist: each site keeps its
    own best river picture; together, only the best of all of them stays."""
    monkeypatch.setattr(
        fixtures, "OVERLAP_TAGS", [("forest", 0, 7), ("river", 1, 6), ("lake", 0, 6)]
    )
    built = {}
    for name in SITES:
        fixtures.write_overlap_exports(tmp_path / name / "samples", name)
        build_database(tmp_path / name, site="e621")
        built[name] = Workspace(tmp_path / name).load_db()
    cat = catalog(built)
    query = Query(shape=({"op": "limit_per", "group": "artist", "n": 1},))
    each = sorted(letter for _, letter in pictures(cat.assign(query)))
    assert each == ["A", "B", "D", "E", "F", "G", "H"]
    together = sorted(letter for _, letter in pictures(cat.assign(query, shape_across=True)))
    # River on A (50), C (30), E (10) and F (35), counted together: A alone stays.
    assert together == ["A", "B", "D", "G", "H"]


def test_without_steps_together_changes_nothing(ws):
    cat = catalog(ws)
    assert cat.assign(Query(), shape_across=True).rows.equals(cat.assign(Query()).rows)


def test_a_step_on_one_sites_pools_cant_shape_sites_together(ws):
    from boorulab.shaping import SHAPERS, ShapeSpec, register_shaper

    @register_shaper
    class PoolsTest(ShapeSpec):
        name = "pools_test"
        needs = frozenset({"pools"})

        def apply(self, frame, params, ctx):
            return frame

    try:
        query = Query(shape=({"op": "pools_test"},))
        with pytest.raises(BooruLabError, match="can't shape several sites together"):
            catalog(ws).assign(query, shape_across=True)
    finally:
        SHAPERS.discard("pools_test")


def test_ratings_meet_on_the_home_sites_codes():
    import polars as pl

    from boorulab.merged_shaping import _home_rating
    from boorulab.sites import SITES

    e621, danbooru = SITES.get("e621"), SITES.get("danbooru")
    frame = pl.DataFrame({"rating": ["g", "s", "q", "e"]})
    # Danbooru's general is e621's safe; its sensitive has no equal on e621.
    assert frame.select(_home_rating(danbooru, e621))["rating"].to_list() == ["s", None, "q", "e"]


# -- file names across sites ---------------------------------------------------------------


def plan(rows: list[tuple[int, str]]) -> pl.DataFrame:
    return pl.DataFrame(
        {"id": [i for i, _ in rows], "path": [p for _, p in rows]},
        schema={"id": pl.UInt32, "path": pl.String},
    )


def test_names_no_two_sites_share_are_left_alone():
    plans = {"one": plan([(1, "out/1.png")]), "two": plan([(2, "out/2.png")])}
    assert resolve_across(plans) == plans


def test_every_name_in_a_clash_gets_its_site_whatever_the_order():
    plans = {
        "one": plan([(1, "out/1.png"), (2, "out/2.png")]),
        "two": plan([(1, "out/1.png")]),
        "three": plan([(9, "out/Forest.jpg")]),
        "four": plan([(8, "out/forest.png")]),
    }
    fixed = resolve_across(plans)
    assert fixed["one"]["path"].to_list() == ["out/1_one.png", "out/2.png"]
    assert fixed["two"]["path"].to_list() == ["out/1_two.png"]
    # Case and extension aside, as within one site: Windows and macOS see one file.
    assert fixed["three"]["path"].to_list() == ["out/Forest_three.jpg"]
    assert fixed["four"]["path"].to_list() == ["out/forest_four.png"]
    flipped = resolve_across(dict(reversed(list(plans.items()))))
    assert {db: f["path"].to_list() for db, f in flipped.items()} == {
        db: f["path"].to_list() for db, f in fixed.items()
    }


def test_a_clash_takes_the_ending_you_choose_and_says_when_it_still_clashes():
    plans = {"one": plan([(1, "out/1.png")]), "two": plan([(1, "out/1.png")])}
    fixed = resolve_across(
        plans, suffix=" ({site} {database})", sites={"one": "e621", "two": "danbooru"}
    )
    assert fixed["one"]["path"].to_list() == ["out/1 (e621 one).png"]
    assert fixed["two"]["path"].to_list() == ["out/1 (danbooru two).png"]
    # Two databases of one site: {site} alone can't tell them apart.
    with pytest.raises(BooruLabError, match="still clash after adding _{site}"):
        resolve_across(plans, suffix="_{site}", sites={"one": "e621", "two": "e621"})


def test_a_clash_can_be_refused_instead():
    plans = {"one": plan([(1, "out/1.png")]), "two": plan([(1, "out/1.png")])}
    with pytest.raises(BooruLabError, match="different sites would share a name"):
        resolve_across(plans, "error")


def test_a_several_site_save_into_one_folder_names_every_file_apart(ws, tmp_path):
    """The grid's pictures, each planned by its own site with ids for names: two sites'
    post 1 would otherwise be one file."""
    cat = catalog(ws)
    got = cat.assign(Query())
    options = DownloadOptions(filename="{id}")
    plans = {}
    for db in SITES:
        ids = tuple(str(i) for i in got.ids(db).to_list())
        if ids:
            posts = ws[db].collect(Query(only_ids=ids))
            plans[db] = plan_downloads(posts, tmp_path, options)
    fixed = resolve_across(plans)
    paths = [p for f in fixed.values() for p in f["path"].to_list()]
    assert len(paths) == len(set(p.lower() for p in paths)) == 8
    names = sorted(p.replace("\\", "/").rsplit("/", 1)[1] for p in paths)
    # "one" gives posts 1-5, "two" posts 3 and 4, "three" post 3: 3 and 4 clash.
    assert names == [
        "1.png",
        "2.png",
        "3_one.png",
        "3_three.png",
        "3_two.png",
        "4_one.png",
        "4_two.png",
        "5.png",
    ]


def test_the_same_search_of_the_same_sites_is_matched_once(ws):
    """The Save dialog plans on every edit; the match is kept while the search, the
    sites, how they combine and the databases stay the same."""
    first = catalog(ws).assign(Query(), ordered=False)
    assert catalog(ws).assign(Query(), ordered=False) is first  # a new Catalog, same match
    assert catalog(ws).assign(Query(), combine="every", ordered=False) is not first
    assert catalog(ws, ("two", "one", "three")).assign(Query(), ordered=False) is not first
    # The last two are kept -- the grid's and the Save dialog's -- so a third pushes the
    # oldest out.
    catalog(ws).assign(Query(), combine="at_least:2", ordered=False)
    again = catalog(ws).assign(Query(), ordered=False)
    assert again is not first
    assert catalog(ws).assign(Query(), ordered=False) is again
    # Any of the sites reloaded -- not only the first -- is a new match.
    ws["two"].clear_caches()
    kept = catalog(ws).assign(Query(), ordered=False)
    assert kept is not again
    ws["one"].clear_caches()
    assert catalog(ws).assign(Query(), ordered=False) is not kept
