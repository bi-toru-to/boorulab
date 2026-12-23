"""Several databases searched as one (:mod:`boorulab.catalog`).

Two databases built from the shared fixture exports hold the same images (the same
md5s), so merging, "every" and "only" have something to find; a third reads the same
exports as another site, with other rating words, for translation. Sample data is SFW.
"""

from __future__ import annotations

import pytest

from boorulab import Query, Workspace
from boorulab.catalog import Catalog
from boorulab.db import build_database
from boorulab.service import Service, ServiceError
from boorulab.sites import DANBOORU, E621, SITES, register_site

from . import fixtures


@pytest.fixture(scope="module")
def roots(tmp_path_factory):
    """Three databases of the same posts: e621 twice, and as 'scalebooru', whose
    ratings are general, questionable and explicit."""
    register_site(
        E621.replace(
            name="scalebooru",
            title="Scalebooru",
            ratings=(("s", "general"), ("q", "questionable"), ("e", "explicit")),
            rating_levels={},
        ),
        replace=True,
    )
    out = {}
    for name, site in (("a", "e621"), ("b", "e621"), ("scale", "scalebooru")):
        root = tmp_path_factory.mktemp(f"catalog_{name}")
        fixtures.write_all(root / "samples")
        build_database(root, site=site)
        out[name] = root
    yield out
    SITES.discard("scalebooru")


@pytest.fixture(scope="module")
def ws(roots):
    return {name: Workspace(root).load_db() for name, root in roots.items()}


def test_ratings_are_translated_by_meaning(ws):
    cat = Catalog({"a": ws["a"], "scale": ws["scale"]})
    t = cat.translate(Query(ratings={"safe"}), "scale")
    assert set(t.query.filter_values()["ratings"]) == {"general"}
    counts = {c.db: c.count for c in cat.counts(Query(ratings={"safe"}))}
    assert counts["a"] == counts["scale"] > 0


def test_a_rating_with_no_equal_matches_nothing_there(ws):
    class Stub:  # a database that is Danbooru as far as translation goes
        site, vocab = DANBOORU, ws["a"].vocab

    cat = Catalog({"scale": ws["scale"], "dan": Stub()})
    assert set(
        cat.translate(Query(ratings={"general"}), "dan").query.filter_values()["ratings"]
    ) == {"general"}
    cat = Catalog({"dan": Stub(), "scale": ws["scale"]})
    t = cat.translate(Query(ratings={"sensitive"}), "scale")
    assert t.query is None and t.empty and "no rating like sensitive" in t.notes[0]


def test_tags_a_site_lacks_are_said_not_raised(ws):
    cat = Catalog({"a": ws["a"], "b": ws["b"]})
    counts = cat.counts(Query(require="no_such_tag_here | cat"))
    assert all(c.count > 0 and "no tag no_such_tag_here" in c.notes[0] for c in counts)
    none = cat.counts(Query(require="no_such_tag_here"))
    assert all(c.count == 0 for c in none)
    excluded = cat.translate(Query(exclude="no_such_tag_here"), "b")
    assert not excluded.query.filter_values().get("exclude")


def test_site_bound_filters_leave_the_others_out(ws):
    cat = Catalog({"a": ws["a"], "b": ws["b"]})
    ids = ws["a"].page(Query(), 0, 2).posts.ids()
    t = cat.translate(Query(only_ids=tuple(map(str, ids))), "b")
    assert t.query is None and "own" in t.notes[0]
    md5s = ws["a"].page(Query(), 0, 2).posts.md5s()
    assert cat.translate(Query(only_ids=tuple(md5s)), "b").query is not None


def test_merging_by_md5_and_combining(ws):
    a, b = ws["a"], ws["b"]
    cat = Catalog({"a": a, "b": b})
    everything = a.count(Query())
    page = cat.page(Query(), 0, 500)
    assert len(page.order) == everything  # the same images: each once
    assert all(list(sites) == ["a", "b"] for sites in page.sites.values())  # home first
    assert cat.combined_count(Query(), "any") == everything
    assert cat.combined_count(Query(), "every") == everything
    assert cat.combined_count(Query(), "only") == 0  # nothing is on a alone
    md5s = a.collect(Query(require="cat")).md5s()
    assert cat.present("b", Query(exclude="cat"), md5s) == {}
    on_b = cat.present("b", Query(require="cat"), md5s)
    assert sorted(on_b) == sorted(md5s) and all(isinstance(i, int) for i in on_b.values())
    assert cat.also_on(md5s) == {m: ["a", "b"] for m in md5s}


def test_the_service_searches_several_databases(roots, tmp_path):
    svc = Service({"a": roots["a"], "b": roots["b"]}, config_dir=tmp_path / "config")
    try:
        counted = svc.call("multi_counts", {"db": "a", "dbs": ["b"], "query": {}})
        assert [s["db"] for s in counted["sites"]] == ["a", "b"]
        assert counted["combined"] == counted["sites"][0]["count"]
        page = svc.call(
            "multi_page", {"db": "a", "dbs": ["b"], "query": {}, "limit": 5, "combine": "every"}
        )
        assert len(page["posts"]) == 5
        assert all(p["db"] == "a" and p["sites"] == ["a", "b"] for p in page["posts"])
        # Each copy, home first, with its page on its site: the inspector links them all.
        first = page["posts"][0]
        assert [o["db"] for o in first["on"]] == ["a", "b"]
        home = first["on"][0]
        assert (home["db"], home["id"], home["page"]) == ("a", first["id"], first["page"])
        assert first["on"][1]["page"].endswith(str(first["on"][1]["id"]))
        with pytest.raises(ServiceError, match="live search is one site"):
            svc.call("multi_counts", {"db": "a", "dbs": ["live:e621"], "query": {}})
    finally:
        svc.close()


def test_each_site_reads_the_search_with_its_own_aliases(roots, tmp_path):
    """'pet' is cat on e621 and dog on scalebooru: searched together, each is asked
    its own meaning."""
    svc = Service({"a": roots["a"], "scale": roots["scale"]}, config_dir=tmp_path / "config")
    try:
        svc.call(
            "settings_update",
            {"patch": {"search_aliases": {"e621": {"pet": "cat"}, "scalebooru": {"pet": "dog"}}}},
        )
        query = svc.call("parse", {"db": "a", "text": "pet"})["query"]
        assert query == {"require": "cat"}
        counted = svc.call(
            "multi_counts", {"db": "a", "dbs": ["scale"], "query": query, "text": "pet"}
        )
        cats = svc.call("count", {"db": "a", "query": {"require": "cat"}})["count"]
        dogs = svc.call("count", {"db": "scale", "query": {"require": "dog"}})["count"]
        assert [s["count"] for s in counted["sites"]] == [cats, dogs] and cats != dogs
        # Without the text, the other site is asked the home site's meaning.
        plain = svc.call("multi_counts", {"db": "a", "dbs": ["scale"], "query": query})
        assert plain["sites"][1]["count"] == cats
        # Alias words come first among suggestions, saying what they stand for.
        assert svc.call("suggest", {"db": "a", "needle": "pe"})[0] == {
            "name": "pet",
            "category": "alias",
            "post_count": None,
            "stands_for": "cat",
        }
        svc.call("settings_update", {"patch": {"search_aliases_on": False}})
        assert svc.call("parse", {"db": "a", "text": "pet"})["query"] == {"require": "pet"}
    finally:
        svc.close()


@pytest.mark.parametrize(
    "query", [Query(), Query(sort_by="id_desc"), Query(sort_by="score_desc")], ids=repr
)
def test_a_page_of_the_grid_doesnt_depend_on_how_many_it_asks_for(ws, query):
    """With no sort, each site gave its first rows in its own order (by id) and the
    merge then ordered them by date: where ids and dates disagree, page one of five and
    page one of sixty showed different posts."""
    cat = Catalog({"a": ws["a"], "scale": ws["scale"]})
    everything = cat.page(query, 0, 500).order
    for size in (1, 2, 3, 5):
        assert cat.page(query, 0, size).order == everything[:size]
        assert cat.page(query, size, size).order == everything[size : 2 * size]


@pytest.mark.filterwarnings("ignore::boorulab.diagnostics.TagAliasWarning")
def test_each_database_says_what_it_made_of_the_search(roots, tmp_path, monkeypatch):
    """compare_databases gave counts alone: an old name each site followed went unsaid,
    and a model told its user 'smiling' was an e621 tag; a combined count left out was
    unexplained (the MCP check of 2026-12-15)."""
    from boorulab.service.agent import run_tool

    named = {}
    for name in ("a", "b"):  # with the site's old names, which the shared ones lack
        named[name] = tmp_path / name
        fixtures.write_all(named[name] / "samples")
        fixtures.write_aliases_csv(named[name] / "samples" / "tag_aliases-2026-01-01.csv")
        build_database(named[name])
    svc = Service(named, config_dir=tmp_path / "config")
    try:
        said = run_tool(svc, "compare_databases", {"search": "kitty", "dbs": ["a", "b"]})
        cats = svc.call("count", {"db": "a", "query": {"require": "cat"}})["count"]
        assert said["distinct_images"] == cats and "notes" not in said
        for site in said["databases"]:
            assert site["count"] == cats
            assert any("'kitty' is an old name for 'cat'" in n for n in site["notes"]), site
        # Said of a database that counts none, too: the name was followed there as well.
        said = run_tool(
            svc, "compare_databases", {"search": "kitty score:>999999", "dbs": ["a", "b"]}
        )
        for site in said["databases"]:
            assert site["count"] == 0
            assert any("'kitty' is an old name for 'cat'" in n for n in site["notes"]), site
        monkeypatch.setattr(Catalog, "combined_count", lambda *a, **k: None)
        said = run_tool(svc, "compare_databases", {"search": "kitty", "dbs": ["a", "b"]})
        assert said["notes"][0].startswith("distinct_images is not counted")
    finally:
        svc.close()
