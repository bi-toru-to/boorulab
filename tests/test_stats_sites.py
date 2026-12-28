"""The Stats of several databases searched together (``multi_stats``): what the merged
results are made of, counted as their count counts them.

Two small sites that share two pictures (C and D), one in e621's rating words, one in
general/questionable/explicit. Sample data is SFW scenery.
"""

from __future__ import annotations

import pytest

from boorulab.catalog import Catalog
from boorulab.db import build_database
from boorulab.service import Service
from boorulab.sites import E621, SITES, register_site

from . import fixtures

# (site, id, picture, tags, score, day of January 2025)
POSTS = [
    ("one", 1, "A", "forest river", 50, 1),
    ("one", 2, "B", "forest", 40, 2),
    ("one", 3, "C", "river lake", 30, 3),
    ("one", 4, "D", "forest lake", 20, 4),
    ("two", 1, "C", "river lake", 90, 5),
    ("two", 2, "D", "forest lake", 5, 6),
    ("two", 3, "E", "lake", 60, 7),
    ("three", 1, "F", "forest", 10, 8),
]
TAGS = [("forest", 0, 4), ("river", 0, 2), ("lake", 0, 4)]
SIZE = 1001  # each picture's file: write_overlap_exports gives 1000 + its name's length


@pytest.fixture(scope="module")
def svc(tmp_path_factory):
    register_site(
        E621.replace(
            name="statsbooru",
            title="Statsbooru",
            ratings=(("s", "general"), ("q", "questionable"), ("e", "explicit")),
            rating_levels={},
        ),
        replace=True,
    )
    roots = {}
    for name, site in (("one", "e621"), ("two", "statsbooru"), ("three", "e621")):
        root = tmp_path_factory.mktemp(f"stats_{name}")
        fixtures.write_overlap_exports(root, name, POSTS, TAGS)
        build_database(root, site=site)
        roots[name] = root
    service = Service(roots, config_dir=tmp_path_factory.mktemp("stats_config"))
    yield service
    service.close()
    SITES.discard("statsbooru")


def stats(svc, *others, **args):
    return svc.call("multi_stats", {"db": "one", "dbs": list(others), "query": {}, **args})


def counted(svc, *others, **args):
    return svc.call("multi_counts", {"db": "one", "dbs": list(others), "query": {}, **args})


def test_two_sites_are_measured_each_picture_once_as_their_count_counts_them(svc):
    """One site alone has 4 posts; with the other, 5 pictures (C and D on both)."""
    assert svc.call("stats", {"db": "one", "query": {}})["posts"] == 4
    out = stats(svc, "two")
    assert out["posts"] == counted(svc, "two")["combined"] == 5
    assert out["sites"] == {"one": 4, "two": 1}  # C and D are the first site's posts
    assert out["apart"] is False
    assert (out["bytes"], out["unsized"]) == (5 * SIZE, 0)
    # The sites name their ratings differently: each says whose it is.
    assert out["ratings"] == [
        {"name": "safe (one)", "count": 4},
        {"name": "general (two)", "count": 1},
    ]
    assert sum(r["count"] for r in out["ext"]) == sum(r["count"] for r in out["media"]) == 5
    assert sum(r["count"] for r in out["score"]) == 5
    assert out["years"] == [{"name": 2025, "count": 5}]


def test_a_shared_picture_is_measured_on_the_post_the_save_takes(svc):
    """By the highest score, C is the second site's post (90 against 30)."""
    out = stats(svc, "two", prefer="score")
    assert out["posts"] == 5
    assert out["sites"] == {"one": 3, "two": 2}


def test_the_combine_rule_and_a_best_n_count_as_in_the_grid(svc):
    assert stats(svc, "two", combine="every")["posts"] == 2  # C and D
    assert stats(svc, "two", combine="only")["posts"] == 2  # A and B
    best = svc.call(
        "multi_stats",
        {"db": "one", "dbs": ["two"], "query": {"top_n": 2, "sort_by": "score_desc"}},
    )
    assert best["posts"] == 2 and best["sites"] == {"one": 1, "two": 1}  # C (90), E (60)


def test_sites_that_name_ratings_alike_are_added_up(svc):
    out = stats(svc, "three")
    assert out["ratings"] == [{"name": "safe", "count": 5}]


def test_too_many_to_compare_measures_each_site_on_its_own(svc, monkeypatch):
    """Over the count's cap there is no distinct count: the grid shows each site's count
    added up, and the Stats measure the same posts, saying so."""
    real = Catalog.combined_count
    monkeypatch.setattr(
        Catalog, "combined_count", lambda self, *a, **k: real(self, *a, **{**k, "cap": 1})
    )
    assert counted(svc, "two")["combined"] is None
    out = stats(svc, "two")
    assert out["apart"] is True
    assert out["posts"] == sum(s["count"] for s in counted(svc, "two")["sites"]) == 7
    assert out["sites"] == {"one": 4, "two": 3}
    assert out["bytes"] == 7 * SIZE
