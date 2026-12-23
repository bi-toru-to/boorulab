"""The post/pool bridge, held to a slow reference implementation.

The reference is deliberately naive: Python sets over each pool's listed ids, the
posts that exist, and the posts the inner query selects. Every bridge filter must agree
with it for every inner query here, which is what makes the vectorised semi-join
trustworthy -- including on the edges: a pool whose listed posts are all gone, an empty
pool, a post listed by two pools.
"""

from __future__ import annotations

import json
import math

import pytest
from pydantic import ValidationError

from boorulab import PoolQuery, Query, Workspace

from . import fixtures
from .test_pools import POOLS

#: Pool 15 lists only a deleted post (6) and one that never existed (999).
BRIDGE_POOLS = POOLS + [
    (15, "Gone_Pool", "2025-01-01 10:00:00.5", "f", "series", "", "{6,999}"),
]


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("bridge_ws")
    samples = root / "samples"
    samples.mkdir()
    fixtures.write_posts_csv(samples / "posts-2026-01-01.csv")
    fixtures.write_tags_csv(samples / "tags-2026-01-01.csv")
    lines = [fixtures.POOLS_HEADER]
    for pid, name, created, active, category, desc, ids in BRIDGE_POOLS:
        quoted = '"' + desc + '"' if desc else ""
        lines.append(f'{pid},{name},{created},{created},7,{quoted},{active},{category},"{ids}"')
    (samples / "pools-2026-01-01.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    build_database(root)
    return Workspace(root).load_db()


# ----------------------------------------------------------------- the reference


def listed() -> dict[int, list[int]]:
    return {
        pid: [int(x) for x in ids.strip("{}").split(",") if x] for pid, *_rest, ids in BRIDGE_POOLS
    }


def reference(ws, inner: Query, kind: str, at_least: float = 1.0) -> set[int]:
    existing = set(ws.collect(Query()).ids())
    selected = set(ws.collect(inner).ids())
    out = set()
    for pid, ids in listed().items():
        present = [i for i in ids if i in existing]
        hits = sum(1 for i in present if i in selected)
        if kind == "any" and hits >= 1:
            out.add(pid)
        elif kind == "all" and present and hits == len(present):
            out.add(pid)
        elif kind == "frac" and present and hits >= math.ceil(at_least * len(present) - 1e-9):
            out.add(pid)
    return out


INNER = [
    Query(ratings={"safe"}),
    Query(require="cat"),
    Query(require="dog | landscape"),
    Query(min_score=5),
    Query(min_score=5, max_score=10),
    Query(require="solo", exclude="dog"),
    Query(only_ids=(123456,)),  # selects nothing
]


def pool_ids(ws, **criteria) -> set[int]:
    return set(ws.collect_pools(PoolQuery(**criteria)).ids())


@pytest.mark.parametrize(
    "inner",
    INNER,
    ids=lambda q: json.dumps(q.model_dump(mode="json", exclude_defaults=True), sort_keys=True),
)
def test_every_bridge_filter_agrees_with_the_reference(ws, inner):
    assert pool_ids(ws, any_post=inner) == reference(ws, inner, "any")
    assert pool_ids(ws, all_posts=inner) == reference(ws, inner, "all")
    for fraction in (0.5, 2 / 3, 0.9, 1.0):
        assert pool_ids(ws, frac_posts=(inner, ">=", fraction)) == reference(
            ws, inner, "frac", fraction
        ), fraction


def test_the_reference_is_not_vacuous(ws):
    """Each comparison separates something on this fixture, or the test above proves
    less than it seems: any differs from all, and a fraction sits between them."""
    safe = Query(ratings={"safe"})
    assert reference(ws, safe, "any") == {10, 11, 13, 14}
    assert reference(ws, safe, "all") == {10, 13, 14}  # pool 11 has a q page
    assert reference(ws, safe, "frac", 0.5) == {10, 11, 13, 14}


@pytest.mark.parametrize("inner", INNER[:6])
def test_all_within_fraction_within_any(ws, inner):
    every = pool_ids(ws, all_posts=inner)
    most = pool_ids(ws, frac_posts=(inner, 0.9))
    some = pool_ids(ws, any_post=inner)
    assert every <= most <= some
    assert pool_ids(ws, frac_posts=(inner, 1.0)) == every


def test_a_pool_with_nothing_left_never_matches_vacuously(ws):
    """Pool 15 lists only gone posts and pool 12 nothing at all: "every page is safe"
    is not true of a pool with no pages."""
    anything = Query()
    assert {12, 15}.isdisjoint(pool_ids(ws, all_posts=anything))
    assert {12, 15}.isdisjoint(pool_ids(ws, frac_posts=(anything, 0.1)))
    assert {12, 15}.isdisjoint(pool_ids(ws, any_post=anything))


def test_bridges_combine_with_ordinary_pool_filters(ws):
    assert pool_ids(ws, categories={"series"}, any_post=Query(require="cat")) == {10, 13}


# ---------------------------------------------------------------- the reverse


def test_in_pool_is_the_posts_of_the_matching_pools(ws):
    series = PoolQuery(categories={"series"})
    posts = ws.collect(Query(in_pool=series))
    existing = set(ws.collect(Query()).ids())
    expected = {i for pid in (10, 12, 13, 15) for i in listed()[pid]} & existing
    assert set(posts.ids()) == expected == {8, 1, 12, 3}


def test_in_pool_round_trips_with_posts_in(ws):
    query = PoolQuery(categories={"collection"})
    via_filter = ws.collect(Query(in_pool=query, sort_by="pool_order"))
    via_method = ws.posts_in(query)
    assert via_filter.ids() == via_method.ids()
    # Pool order is the pool query's own order (by id here), then page order.
    assert via_filter.df.select("pool_id", "pool_position").rows() == [
        (11, 1),
        (11, 2),
        (11, 3),
        (14, 1),
        (14, 2),
    ]
    assert via_filter.ids() == [5, 11, 2, 7, 4]


def test_posts_in_takes_names_in_the_order_given(ws):
    assert ws.posts_in(["FunCircle_by_Tom", 10]).ids() == [7, 4, 8, 1, 12]
    assert ws.posts_in(10, ratings={"safe"}, min_score=5).ids() == [1, 12]


def test_pools_for_a_selection(ws):
    found = ws.pools_for(ws.collect(Query(require="dog")))
    assert set(found.ids()) == {11}
    assert set(ws.pools_for(ws.collect(Query(only_ids=(1,)))).ids()) == {10, 13}


def test_nesting_goes_both_ways(ws):
    """Posts in a pool that has a page tagged dog -- a query inside a query inside a
    query, each one ordinary."""
    posts = ws.collect(Query(in_pool=PoolQuery(any_post=Query(require="dog"))))
    assert set(posts.ids()) == {5, 11, 2}


# ------------------------------------------------------------- identity and cost


def test_the_inner_query_is_joined_once(ws, monkeypatch):
    import boorulab.collect as collect_module

    calls = []
    real = collect_module.lazy_select

    def counting(base, query, ctx, **kwargs):
        calls.append(query.entity)
        return real(base, query, ctx, **kwargs)

    monkeypatch.setattr(collect_module, "lazy_select", counting)
    inner = Query(require="cat", min_score=2)
    ws._bridge_memo.clear()
    pool_ids(ws, any_post=inner)
    pool_ids(ws, frac_posts=(inner, 0.5))
    pool_ids(ws, all_posts=Query(min_score=2, require="cat"))  # same query, respelled
    assert calls.count("post") == 1


def test_step_identity_follows_the_inner_result(ws):
    def step(query):
        return next(s for s in query.steps() if s.name in ("in_pool", "any_post"))

    a = step(PoolQuery(any_post=Query(require="cat")))
    assert a == step(PoolQuery(any_post={"require": "cat"}))
    assert a == step(PoolQuery(any_post="require=cat"))
    assert a != step(PoolQuery(any_post=Query(require="dog")))
    # Truncation changes which posts the inner query selects, so it changes the key.
    assert a != step(PoolQuery(any_post=Query(require="cat", sort_by="score_desc", top_n=1)))
    b = step(Query(in_pool=PoolQuery(categories={"series"})))
    assert b != step(Query(in_pool=PoolQuery(categories={"collection"})))


def test_in_pool_queries_share_the_post_cache(ws):
    query = Query(in_pool=PoolQuery(categories={"series"}), min_score=2)
    first = set(ws.collect(query).ids())
    before = ws.cache_stats.hits
    assert set(ws.collect(Query(in_pool={"categories": ["series"]}, min_score=2)).ids()) == first
    assert ws.cache_stats.hits > before


# ------------------------------------------------------- plain data and errors


def test_bridged_queries_round_trip_through_json(ws):
    query = PoolQuery(
        any_post=Query(require="cat", ratings={"safe"}),
        frac_posts=(Query(min_score=2), ">=", 0.5),
        categories={"series"},
    )
    restored = PoolQuery.model_validate(json.loads(query.model_dump_json()))
    assert restored == query
    assert pool_ids(ws, **restored.model_dump(exclude_defaults=True)) == {10, 13}
    outer = Query(in_pool=query)
    assert Query.model_validate(json.loads(outer.model_dump_json())) == outer


@pytest.mark.parametrize(
    "bad",
    [
        {"frac_posts": (Query(), 1.5)},
        {"frac_posts": (Query(), "<=", 0.5)},
        {"frac_posts": "ratings=safe"},
        {"any_post": PoolQuery()},
        {"any_post": {"nonsense": 1}},
        {"any_post": "min_score=lots"},
    ],
)
def test_malformed_bridges_are_validation_errors(bad):
    with pytest.raises((ValidationError, ValueError)):
        PoolQuery(**bad)


def test_criteria_strings_for_the_command_line(ws, capsys):
    from boorulab.__main__ import main

    root = str(ws.paths.root)
    assert (
        main(
            ["pools", "--root", root, "--any-post", "require=cat; min_score=2", "--count", "--json"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {
        "count": len(reference(ws, Query(require="cat", min_score=2), "any"))
    }
    assert (
        main(
            [
                "pools",
                "--root",
                root,
                "--frac-posts",
                "at_least=1; ratings=safe",
                "--count",
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {"count": 3}
    assert (
        main(["query", "--root", root, "--in-pool", "categories=collection", "--count", "--json"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["count"] == 5
