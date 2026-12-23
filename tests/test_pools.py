"""Pools: the build, the index, PoolQuery, and downloading a pool in order.

A pools export of its own over the shared fixture posts, so that no other test's
counts move. Every expectation is worked out by hand from the fixture:

    post  rating score  tags                          (6 is deleted; 999 never existed)
       1  s       30    cat solo outdoors
       2  q        5    dog solo 16:9 3d_(artwork)
       3  s        1    cat comic
       4  s       62    animation landscape
       5  s        2    dog
       7  s       17    landscape outdoors
       8  s        4    cat
      11  s        8    dog solo
      12  s        6    cat solo<U+3000> ゴジラ

16:9, 3d_(artwork), comic and animation are meta tags, which top_tags leaves out.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from boorulab import PoolQuery, Query, Workspace
from boorulab.errors import ConfigError, PoolsNotBuiltError
from boorulab.options import DownloadOptions

from . import fixtures

#: (id, name, created, active, category, description, post_ids)
POOLS = [
    (
        10,
        "Cat_Comic_by_Alpha/Volume_One",
        "2020-01-05 10:00:00.5",
        "t",
        "series",
        "A short comic.\n\nThree pages, all cats.",
        "{8,1,12}",
    ),
    (
        11,
        "Dog_Collection",
        "2021-03-01 10:00:00.5",
        "f",
        "collection",
        "Dogs, collected.",
        "{5,11,2}",
    ),
    (12, "Empty_Pool", "2022-01-01 10:00:00.5", "t", "series", "", "{}"),
    (
        13,
        "Mixed_Pool",
        "2023-01-01 10:00:00.5",
        "t",
        "series",
        "Names a deleted post and one that never existed.",
        "{1,6,999,3}",
    ),
    (14, "FunCircle_by_Tom", "2024-06-01 10:00:00.5", "t", "collection", "Landscapes.", "{7,4}"),
]


def write_pools(path: Path) -> None:
    lines = [fixtures.POOLS_HEADER]
    for pid, name, created, active, category, desc, ids in POOLS:
        quoted = '"' + desc.replace('"', '""') + '"' if desc else ""
        lines.append(f'{pid},{name},{created},{created},7,{quoted},{active},{category},"{ids}"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("pools_ws")
    samples = root / "samples"
    samples.mkdir()
    fixtures.write_posts_csv(samples / "posts-2026-01-01.csv")
    fixtures.write_tags_csv(samples / "tags-2026-01-01.csv")
    write_pools(samples / "pools-2026-01-01.csv")
    build_database(root)
    return Workspace(root).load_db()


def stats(ws, pool_id: int) -> dict:
    return ws.pools.by_id(pool_id)


def top_names(ws, pool_id: int) -> list[str]:
    return [ws.vocab.names[t] for t in stats(ws, pool_id)["top_tags"]]


# ------------------------------------------------------------------- the build


def test_members_keep_the_listed_order_from_one(ws):
    members = ws.pools.members.filter(pl.col("pool_id") == 10)
    assert members.select("post_id", "position").rows() == [(8, 1), (1, 2), (12, 3)]
    assert ws.pools.members.filter(pl.col("pool_id") == 12).is_empty()
    assert ws.pools.members.height == 3 + 3 + 0 + 4 + 2


def test_present_count_says_what_exists(ws):
    mixed = stats(ws, 13)
    assert (mixed["post_count"], mixed["present_count"]) == (4, 2)  # 6 deleted, 999 absent
    empty = stats(ws, 12)
    assert (empty["post_count"], empty["present_count"], empty["top_tags"]) == (0, 0, [])


def test_statistics_over_the_members(ws):
    cats = stats(ws, 10)  # scores 4, 30, 6
    assert cats["median_score"] == 6 and round(cats["mean_score"], 2) == 13.33
    assert cats["dominant_rating"] == "s"
    assert cats["min_date"].year == 2020 and cats["max_date"].month == 12
    dogs = stats(ws, 11)  # s, s, q
    assert dogs["median_score"] == 5 and dogs["dominant_rating"] == "s"


def test_top_tags_are_the_commonest_and_leave_out_meta(ws):
    assert top_names(ws, 11)[:2] == ["dog", "solo"]
    assert "16:9" not in top_names(ws, 11) and "3d_(artwork)" not in top_names(ws, 11)
    assert top_names(ws, 10)[0] == "cat"
    assert "comic" not in top_names(ws, 13)


def test_names_and_descriptions_are_kept_verbatim(ws):
    assert stats(ws, 10)["name"] == "Cat_Comic_by_Alpha/Volume_One"
    assert stats(ws, 10)["description"] == "A short comic.\n\nThree pages, all cats."


# ------------------------------------------------------------------- the index


@pytest.mark.parametrize(
    "text, expected",
    [
        ("volume cat", [10]),  # any order
        ("vol", [10]),  # word prefixes
        ("fun circle", [14]),  # camel case is a boundary
        ("by", [10, 14]),  # ranked by size: 10 has 3 posts, 14 has 2
        ("olume", []),  # not the middle of a word
    ],
)
def test_search_matches_words_in_any_order(ws, text, expected):
    assert ws.pools.search(text)["id"].to_list() == expected


def test_resolve_accepts_ids_and_forgiving_names(ws):
    assert ws.pools.resolve([11, "cat comic by alpha/volume one", "MIXED_POOL"]) == [11, 10, 13]
    with pytest.raises(ConfigError, match="did you mean 'Dog_Collection'"):
        ws.pools.resolve(["dog collectio"])
    with pytest.raises(ConfigError, match="no pool with id 77"):
        ws.pools.resolve([77])


def test_pools_for_a_post(ws):
    found = ws.pools_for(1)
    assert found.select("id", "position").rows() == [(10, 2), (13, 1)]


def test_top_is_a_leaderboard(ws):
    assert ws.pools.top("median_score", limit=2)["id"].to_list() == [14, 13]
    assert ws.pools.top("present_count", category="collection")["id"].to_list() == [11, 14]


# ----------------------------------------------------------------- PoolQuery


@pytest.mark.parametrize(
    "criteria, expected",
    [
        ({"categories": {"collection"}}, {11, 14}),
        ({"is_active": False}, {11}),
        ({"min_post_count": 3}, {10, 11}),
        ({"max_post_count": 0}, {12}),
        ({"name": "comic alpha"}, {10}),
        ({"name_matches": "*/*"}, {10}),
        ({"name_matches": "*_by_tom"}, {14}),
        ({"description_contains": "NEVER EXISTED"}, {13}),
        ({"any_top_tag": "dog, landscape"}, {11, 14}),
        ({"all_top_tags": "cat, outdoors"}, {10, 13}),
        ({"any_top_tag": "cat*"}, {10, 13}),
        # The empty pool has no median and no dominant rating. Under the library's rule an
        # unknown value is not grounds for exclusion, so it passes unless asked otherwise.
        ({"dominant_rating": {"safe"}}, {10, 11, 12, 13, 14}),
        ({"dominant_rating": {"safe"}, "on_missing": "drop"}, {10, 11, 13, 14}),
        ({"min_median_score": 10}, {12, 13, 14}),
        ({"min_median_score": 10, "on_missing": "drop"}, {13, 14}),
        ({"created_after": "2023"}, {13, 14}),
        ({"created_before": "2021-03"}, {10, 11}),
    ],
)
def test_pool_filters(ws, criteria, expected):
    assert set(ws.collect_pools(PoolQuery(**criteria)).ids()) == expected
    assert ws.count_pools(PoolQuery(**criteria)) == len(expected)


def test_pool_queries_sort_and_round_trip(ws):
    query = PoolQuery(categories={"series"}, sort_by="median_score_desc")
    assert ws.collect_pools(query).ids()[:2] == [13, 10]
    assert PoolQuery.model_validate(json.loads(query.model_dump_json())) == query
    with pytest.raises(ValueError):
        PoolQuery(sort_by="score_desc")  # a post ordering
    with pytest.raises(ValueError):
        Query(sort_by="median_score_desc")  # a pool ordering


def test_an_unknown_topic_tag_is_named(ws):
    from boorulab.errors import UnknownTagError

    with pytest.raises(UnknownTagError, match="'kat'"):
        ws.collect_pools(PoolQuery(any_top_tag="kat"))


def test_explain_counts_pools(ws):
    rows = ws.explain_pools(PoolQuery(categories={"series"}, min_post_count=1))
    assert rows[0]["description"] == "all pools" and rows[0]["rows"] == 5
    assert rows[1]["description"] == "categories = ['series']"
    assert [r["rows"] for r in rows[1:]] == [3, 2]


# ------------------------------------------------- the posts of a pool, in order


def test_pool_order_is_the_listed_order_not_id_order(ws):
    posts = ws.collect(Query(pools=("Cat_Comic_by_Alpha/Volume_One",), sort_by="pool_order"))
    assert posts.ids() == [8, 1, 12]
    assert posts.df["pool_position"].to_list() == [1, 2, 3]
    assert set(posts.df["pool"]) == {"Cat_Comic_by_Alpha/Volume_One"}


def test_several_pools_keep_the_order_they_were_named_in(ws):
    posts = ws.collect(Query(pools=(13, 10), sort_by="pool_order"))
    # Post 1 is in both; it takes its page in the first pool named.
    assert posts.ids() == [1, 3, 8, 12]
    assert posts.df.select("pool_id", "pool_position").rows() == [
        (13, 1),
        (13, 4),
        (10, 1),
        (10, 3),
    ]


def test_the_pools_filter_combines_with_others_and_shares_the_cache(ws):
    narrowed = ws.collect(Query(pools=(10,), min_score=5, sort_by="pool_order"))
    assert narrowed.ids() == [1, 12]
    before = ws.cache_stats.hits
    again = ws.collect(Query(pools=(10,), min_score=5))
    assert ws.cache_stats.hits == before + 1  # the same steps: the result is reused whole
    # Named rather than numbered, the same pool selects the same posts. (A name and an
    # id are different cache keys -- resolving one needs the pool index, and a step's
    # key is pure -- so this one is filtered afresh.)
    named = ws.collect(Query(pools=("cat comic by alpha/volume one",), min_score=5))
    assert set(named.ids()) == set(again.ids())


def test_pool_order_without_a_pool_says_why(ws):
    with pytest.raises(ConfigError, match="needs posts selected through a pool"):
        ws.collect(Query(min_score=1, sort_by="pool_order"))


def test_a_pool_downloads_into_one_folder_in_page_order(ws, tmp_path):
    posts = ws.collect(Query(pools=(10,), sort_by="pool_order"))
    plan = ws.plan_download(
        posts,
        tmp_path,
        DownloadOptions(
            subdir="{pool}",
            filename="{pool_position:04d}_{id}",
        ),
    )
    names = [p.split(tmp_path.as_posix() + "/")[1] for p in plan["path"]]
    # The "/" inside the pool's name does not make a second folder.
    assert names == [
        "Cat_Comic_by_Alpha_Volume_One/0001_8.png",
        "Cat_Comic_by_Alpha_Volume_One/0002_1.jpg",
        "Cat_Comic_by_Alpha_Volume_One/0003_12.png",
    ]
    old = ws.plan_download(posts, tmp_path, DownloadOptions(pool_index_prefix=True))
    assert old["path"][0].endswith("/0001_8.png")


def test_a_pool_set_turns_back_into_posts(ws):
    pools = ws.collect_pools(PoolQuery(categories={"series"}, min_post_count=2, sort_by="id_asc"))
    assert pools.ids() == [10, 13]
    posts = pools.posts(min_score=2)
    # Pool 10's pages in order. Pool 13 adds only post 3 (post 1 is already
    # placed by pool 10), and post 3 scores 1, below the threshold.
    assert posts.ids() == [8, 1, 12]


def test_union_keeps_pool_columns(ws):
    from_pool = ws.collect(Query(pools=(14,), sort_by="pool_order"))
    other = ws.collect(Query(only_ids=(5,)))
    both = from_pool | other
    assert set(both.ids()) == {7, 4, 5}
    assert both.df.filter(pl.col("id") == 5)["pool_position"][0] is None


# ---------------------------------------------------------------- no pools built


def test_without_a_pools_export_pool_questions_say_so(tmp_path):
    from boorulab.db import build_database

    root = tmp_path / "nopools"
    fixtures.write_posts_csv(
        (root / "samples").mkdir(parents=True) or root / "samples" / "posts-2026-01-01.csv"
    )
    fixtures.write_tags_csv(root / "samples" / "tags-2026-01-01.csv")
    build_database(root)
    workspace = Workspace(root).load_db()
    assert workspace.pools.built is False
    with pytest.raises(PoolsNotBuiltError):
        workspace.count_pools(PoolQuery())
    with pytest.raises(PoolsNotBuiltError):
        workspace.collect(Query(pools=(1,)))
    assert workspace.count(Query(min_score=1)) > 0  # posts are unaffected


# --------------------------------------------------------------------- the CLI


def test_the_pools_command(ws, capsys):
    from boorulab.__main__ import main

    root = str(ws.paths.root)
    assert main(["pools", "--root", root, "--name", "volume cat", "--preview", "5"]) == 0
    out = capsys.readouterr().out
    assert "Cat_Comic_by_Alpha/Volume_One" in out and "about: cat" in out
    assert main(["pools", "--root", root, "--for-post", "1"]) == 0
    out = capsys.readouterr().out
    assert "page    2 of    3 in Cat_Comic_by_Alpha/Volume_One" in out
    assert main(["pools", "--root", root, "--categories", "collection", "--count", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"count": 2}


def test_pools_combine_as_tags_do(ws):
    """pool:a,b is either pool, pool:a pool:b both, -pool:a leaves a pool out; a search
    saved before (a plain tuple) still means either, and pool order still applies."""
    from boorulab import syntax

    def ids(text):
        parsed = syntax.parse(text)
        assert parsed.ok, parsed.problems
        return sorted(ws.collect(Query(**parsed.query)).ids())

    assert ids("pool:10 pool:13") == [1]
    assert ids("pool:10 -pool:13") == [8, 12]
    assert set(ids("pool:10,13")) == set(ids("pool:10")) | set(ids("pool:13"))
    assert sorted(ws.collect(Query(pools=(10, 13))).ids()) == ids("pool:10,13")
    both = ws.collect(Query(pools=((10,), (13,)), sort_by="pool_order"))
    assert list(both.ids()) == [1]
    assert (
        ws.explain(Query(pools=((10, 11), (13,))))[-1]["description"]
        == "in pools (10 or 11) and 13"
    )


# ------------------------------------------------------------- pools as attributes


def test_a_posts_pools_are_an_attribute(ws, tmp_path):
    """{pools}: every pool a post is in, in pool id order -- for names and the grid."""
    from boorulab import Query
    from boorulab.attributes import resolve
    from boorulab.errors import ConfigError

    frame = ws.collect(Query()).df.filter(pl.col("id").is_in([1, 5, 9])).sort("id")
    got = resolve(frame, ["pools"], vocab=ws.vocab, pools=ws.pools)["pools"].to_list()
    assert got == [["Cat_Comic_by_Alpha/Volume_One", "Mixed_Pool"], ["Dog_Collection"], []]
    with pytest.raises(ConfigError, match="needs the database's pools"):
        resolve(frame, ["pools"], vocab=ws.vocab)
    # A folder per post's first pool; the "/" in a name stays inside it.
    planned = ws.plan_download(frame, tmp_path, DownloadOptions(subdir="{pools|first}"))
    folders = [Path(p).parent.name for p in planned.sort("id")["path"]]
    assert folders == ["Cat_Comic_by_Alpha_Volume_One", "Dog_Collection", "unnamed"]


def test_a_page_carries_the_attributes_its_labels_ask_for(ws, tmp_path):
    from boorulab.service import Service

    svc = Service({"main": ws.paths.root}, config_dir=tmp_path / "config")
    try:
        wanted = ["pools", "pool", "pool_position", "no_such_attribute"]
        plain = svc.call("page", {"query": {"require": "cat"}, "attributes": wanted})["posts"]
        # No pool search: no pool or position to give, so those are left out.
        assert all(set(p["attrs"]) == {"pools"} for p in plain)
        one = next(p for p in plain if p["id"] == 1)
        assert one["attrs"]["pools"] == ["Cat_Comic_by_Alpha/Volume_One", "Mixed_Pool"]
        comic = svc.call(
            "page", {"query": {"pools": ["10"], "sort_by": "pool_order"}, "attributes": wanted}
        )["posts"]
        assert [(p["id"], p["attrs"]["pool_position"]) for p in comic] == [(8, 1), (1, 2), (12, 3)]
        assert {p["attrs"]["pool"] for p in comic} == {"Cat_Comic_by_Alpha/Volume_One"}
        assert "attrs" not in svc.call("page", {"query": {}})["posts"][0]
    finally:
        svc.close()
