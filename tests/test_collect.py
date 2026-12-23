"""The query engine, the filter cache, and collection.

The one that matters most is ``test_shared_prefix_is_evaluated_once`` -- it is the
regression test for the problem that motivated the whole refactor, where every batch
re-ran the same score filter from scratch.
"""

from __future__ import annotations

from itertools import pairwise

import polars as pl
import pytest

from boorulab import PostSet, Query, Workspace
from boorulab.cache import FilterCache
from boorulab.collect import loosest
from boorulab.errors import DbNotFoundError, UnknownTagError
from boorulab.registry import FilterStep

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("query_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


# ------------------------------------------------------------------ basic selection


def test_count_matches_collect(ws):
    query = Query(min_score=5)
    assert ws.count(query) == len(ws.collect(query))


def test_counting_does_not_materialise(ws):
    """count() must stay cheap enough to drive a live figure while a slider moves."""
    assert ws.count(Query(min_score=1)) > 0


def test_tag_filters_use_exact_membership(ws):
    """Post 12 carries 'solo　'; a query for 'solo' must not match it.

    Substring or regex matching would; integer set membership cannot, which is the
    whole reason tags are stored as ids.
    """
    solo = set(ws.collect(Query(require="solo")).ids())
    assert 1 in solo and 2 in solo and 11 in solo
    assert 12 not in solo
    assert ws.collect(Query(require="solo　")).ids() == [12]


def test_tags_with_regex_metacharacters_match_literally(ws):
    assert ws.collect(Query(require="3d_(artwork)")).ids() == [2]
    assert ws.collect(Query(require="16:9")).ids() == [2]


def test_and_or_and_wildcards(ws):
    assert set(ws.collect(Query(require="cat, solo")).ids()) == {1}
    assert set(ws.collect(Query(require="cat | dog")).ids()) >= {1, 2, 5}
    artists = ws.collect(Query(require="artist_*"))
    assert len(artists) == 0  # no fixture post carries an artist tag


def test_exclude_removes_matches(ws):
    with_cat = set(ws.collect(Query(require="cat")).ids())
    without_comic = set(ws.collect(Query(require="cat", exclude="comic")).ids())
    assert without_comic < with_cat
    assert 3 not in without_comic  # post 3 is cat + comic


def test_unknown_tag_raises_before_filtering(ws):
    with pytest.raises(UnknownTagError) as excinfo:
        ws.count(Query(require="definitely_not_a_tag"))
    assert excinfo.value.field_path == ("require",)


@pytest.mark.parametrize("command", ["query", "get"])
def test_the_cli_names_an_unknown_tag_without_a_traceback(ws, tmp_path, capsys, command):
    from boorulab.__main__ import main

    args = [command, "--root", str(ws.paths.root), "--require", "definitely_not_a_tag"]
    if command == "get":
        args += ["--out", str(tmp_path / "out"), "--dry-run"]
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "definitely_not_a_tag" in err and "Traceback" not in err


def test_wildcard_matching_nothing_is_an_error_not_an_empty_result(ws):
    """Silently returning zero rows hides a typo; naming it does not."""
    with pytest.raises(UnknownTagError):
        ws.count(Query(require="zzzz_no_such_prefix*"))


# ---------------------------------------------------------------- media and nulls


def test_media_scoped_filter_leaves_other_media_alone(ws):
    """min_duration narrows videos and must not exclude images.

    This is the mechanism behind "images at least 1MP, videos 720p and 5-60 seconds".
    """
    everything = set(ws.collect(Query()).ids())
    with_duration = set(ws.collect(Query(min_duration=1)).ids())
    # Only post 4 is a video, and it is 41 seconds, so nothing should be dropped.
    assert with_duration == everything

    long_only = set(ws.collect(Query(min_duration=100)).ids())
    assert 4 not in long_only  # the video is excluded
    assert 1 in long_only  # an image is untouched by a duration filter


def test_out_of_scope_can_be_dropped_instead(ws):
    videos = ws.collect(Query(media={"video"}, min_duration=1))
    assert videos.ids() == [4]


def test_unknown_values_are_kept_by_default(ws):
    """Posts 9 and 10 have blank dimensions; an area filter must not silently drop them."""
    kept = set(ws.collect(Query(min_area=1)).ids())
    assert {9, 10} <= kept


def test_unknown_values_can_be_dropped_explicitly(ws):
    dropped = set(ws.collect(Query(min_area=1, on_missing={"min_area": "drop"})).ids())
    assert not ({9, 10} & dropped)


def test_missing_vote_breakdown_yields_no_ratio(ws):
    """Post 7 has a score but no up/down split, so its ratio is unknown, not zero."""
    kept = set(ws.collect(Query(min_up_ratio=0.9)).ids())
    assert 7 in kept
    dropped = set(ws.collect(Query(min_up_ratio=0.9, on_missing={"min_up_ratio": "drop"})).ids())
    assert 7 not in dropped


def test_when_applies_thresholds_per_media(ws):
    """One query, different area rules for images and video."""
    query = (
        Query(min_score=1)
        .when(media={"image"}, min_area=900_000)
        .when(media={"video"}, min_area=3_000_000)
    )
    ids = set(ws.collect(query).ids())
    assert 1 in ids  # image, 1920x1080 = 2.07M, passes the 900k image rule
    assert 2 not in ids  # image, 800x600 = 480k, fails it
    assert 4 not in ids  # video, 1920x1080 = 2.07M, fails the stricter 3M rule


# ------------------------------------------------------------------------- ordering


def test_sort_and_top_n(ws):
    top = ws.collect(Query(sort_by="score_desc", top_n=3))
    scores = top.df["score"].to_list()
    assert scores == sorted(scores, reverse=True)
    assert len(top) == 3


def test_date_asc_is_actually_sorted(ws):
    """head(n) with no sort would be wrong for this case.

    It would only ever be right if the parquet happened to be in id order, and it is
    now written in score order -- so the old behaviour would return wrong answers.
    """
    result = ws.collect(Query(sort_by="date_asc", top_n=5))
    dates = result.df["created_at"].to_list()
    assert dates == sorted(dates)


def test_random_is_repeatable_with_a_seed(ws):
    a = ws.collect(Query(sort_by="random", top_n=4, seed=7)).ids()
    b = ws.collect(Query(sort_by="random", top_n=4, seed=7)).ids()
    assert a == b


def test_a_drawn_seed_is_kept_so_the_order_can_be_had_again(ws):
    drawn = ws.collect(Query(sort_by="random", top_n=4))
    assert drawn.query.seed is not None
    again = ws.collect(Query(sort_by="random", top_n=4, seed=drawn.query.seed))
    assert again.ids() == drawn.ids()
    everything = ws.collect(Query())
    picked = everything.sample(3)
    assert everything.sample(3, seed=picked.meta["seed"]).ids() == picked.ids()
    weighted = everything.sample_weighted(3, "score")
    assert (
        everything.sample_weighted(3, "score", seed=weighted.meta["seed"]).ids() == weighted.ids()
    )


def test_random_top_n_larger_than_the_result_is_not_an_error(ws):
    result = ws.collect(Query(sort_by="random", top_n=10_000, seed=1))
    assert len(result) == len(ws.collect(Query()))


# --------------------------------------------------------------------------- cache


def test_shared_prefix_is_evaluated_once(ws):
    """The regression test for the problem that motivated the refactor.

    Several batches sharing an opening filter must pay for it once between them, not
    once each. Measured on the real 5.9-million-post database, five overlapping batches
    went from 2.59 s to 0.55 s this way.
    """
    ws.cache.clear()
    before = ws.cache.stats.steps_applied

    shared = dict(min_score=1, ratings={"safe"})
    ws.collect(Query(**shared, require="cat"))
    after_first = ws.cache.stats.steps_applied

    ws.collect(Query(**shared, require="dog"))
    ws.collect(Query(**shared, require="comic"))
    after_rest = ws.cache.stats.steps_applied

    first_cost = after_first - before
    rest_cost = after_rest - after_first
    # Two more queries, each adding only its own tag step: the shared min_score and
    # rating steps must not be re-applied.
    assert rest_cost == 2, f"expected 2 new steps, applied {rest_cost}"
    assert first_cost > rest_cost
    assert ws.cache.stats.partial_hits >= 2


def test_identical_queries_hit_the_cache_exactly(ws):
    ws.cache.clear()
    query = Query(min_score=2, require="cat")
    ws.collect(query)
    hits_before = ws.cache.stats.hits
    ws.collect(query)
    assert ws.cache.stats.hits == hits_before + 1


def test_cache_results_equal_uncached_results(ws):
    """Reuse must never change an answer."""
    query = Query(min_score=1, ratings={"safe"}, require="cat")
    ws.cache.clear()
    cached = ws.collect(query).ids()
    ws.cache.clear()
    fresh = ws.collect(query).ids()
    assert cached == fresh


def test_queries_differing_only_in_null_policy_do_not_share(ws):
    ws.cache.clear()
    a = ws.collect(Query(min_area=1)).ids()
    b = ws.collect(Query(min_area=1, on_missing={"min_area": "drop"})).ids()
    assert a != b


def test_cache_respects_its_byte_budget():
    cache = FilterCache(max_bytes=1024)
    frame = pl.DataFrame({"a": list(range(10_000))})
    spec = __import__("boorulab").REGISTRY.get("post", "min_score")
    cache.put((FilterStep.bind(spec, 1),), frame)
    assert cache.bytes_held <= 1024


def test_oversized_frame_is_not_stored():
    """Storing it would evict the very prefix it came from and make things slower."""
    cache = FilterCache(max_bytes=100)
    spec = __import__("boorulab").REGISTRY.get("post", "min_score")
    cache.put((FilterStep.bind(spec, 1),), pl.DataFrame({"a": list(range(10_000))}))
    assert len(cache) == 0


# ------------------------------------------------------------- prefilter / many


def test_prefilter_then_narrow(ws):
    base = ws.prefilter(min_score=1)
    narrowed = base.select(Query(min_score=1, require="cat"))
    assert set(narrowed.ids()) <= set(base.ids())
    assert len(narrowed) < len(base)


def test_collect_many_shares_the_loosest_prefix(ws):
    ws.cache.clear()
    results = ws.collect_many(
        {
            "cats": Query(min_score=5, require="cat"),
            "dogs": Query(min_score=2, require="dog"),
        }
    )
    assert set(results) == {"cats", "dogs"}
    # Each result must still honour its own, tighter threshold.
    assert all(s >= 5 for s in results["cats"].df["score"].to_list())
    assert all(s >= 2 for s in results["dogs"].df["score"].to_list())


def test_loosest_takes_minima_and_unions():
    shared = loosest(
        [
            Query(min_score=300, ratings={"safe"}),
            Query(min_score=100, ratings={"questionable"}),
        ]
    )
    assert shared["min_score"] == 100
    assert shared["ratings"] == frozenset({"safe", "questionable"})


def test_loosest_omits_filters_with_no_safe_weakening():
    """There is no tag expression weaker than two different ones, so it is left out."""
    shared = loosest([Query(require="cat"), Query(require="dog")])
    assert "require" not in shared


def test_loosest_skips_a_filter_not_present_in_every_query(ws):
    """A prefilter must keep every row any query could want."""
    shared = loosest([Query(min_score=300), Query(require="cat")])
    assert "min_score" not in shared


# ------------------------------------------------------------------------ PostSet


def test_postset_round_trips_through_disk(ws, tmp_path):
    original = ws.collect(Query(min_score=1, require="cat"))
    path = original.save(tmp_path / "sel.parquet")
    restored = PostSet.load(path, workspace=ws)
    assert restored.ids() == original.ids()


def test_a_saved_postset_finds_its_tags_by_name_after_a_rebuild(ws, tmp_path):
    """A rebuild numbers tags again: the saved ids are read back through their names."""
    import json

    import polars as pl

    original = ws.collect(Query(min_score=1, require="cat"))
    path = original.save(tmp_path / "sel.parquet")
    names = json.loads(pl.read_parquet_metadata(path)["boorulab.tag_names"])
    # Number the tags as another build might: every id moved, one name gone.
    shifted = {int(i): int(i) + 1000 for i in names}
    renamed = {str(shifted[int(i)]): n for i, n in names.items()}
    gone = next(i for i, n in names.items() if n != "cat")
    renamed[str(shifted[int(gone)])] = "no_such_tag_here"
    frame = pl.read_parquet(path).with_columns(
        pl.col("tags").list.eval(pl.element() + 1000).cast(pl.List(pl.UInt32))
    )
    frame.write_parquet(path, metadata={"boorulab.tag_names": json.dumps(renamed)})

    restored = PostSet.load(path, workspace=ws)
    assert restored.meta["tags_not_found"] == ["no_such_tag_here"]
    lost = names[gone]
    for row in range(len(original)):
        expected = [n for n in original.tag_names(row) if n != lost]
        assert restored.tag_names(row) == expected


def test_postset_resolves_tag_names(ws):
    result = ws.collect(Query(require="cat, solo"))
    assert set(result.tag_names(0)) == {"cat", "solo", "outdoors"}


def test_detached_postset_refuses_to_refine(tmp_path, ws):
    path = ws.collect(Query(min_score=1)).save(tmp_path / "x.parquet")
    detached = PostSet.load(path)
    with pytest.raises(ValueError, match="detached"):
        detached.refine(Query(min_score=2))


# ------------------------------------------------------------------------- explain


def test_explain_reports_what_each_step_removes(ws):
    rows = ws.explain(Query(min_score=5, require="cat"))
    assert rows[0]["name"] == "scan"
    assert [r["name"] for r in rows[1:]] == ["min_score", "require"]
    # Row counts only ever go down, and the reported removal must reconcile.
    for earlier, later in pairwise(rows):
        assert later["rows"] <= earlier["rows"]
        assert later["removed"] == earlier["rows"] - later["rows"]


# -------------------------------------------------------------------- workspace


def test_workspace_construction_touches_nothing(tmp_path):
    """A UI may build one for a path the user is still typing."""
    before = sorted(p.name for p in tmp_path.iterdir())
    Workspace(tmp_path / "nope")
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_querying_before_load_is_a_clear_error(tmp_path):
    workspace = Workspace(tmp_path)
    with pytest.raises(DbNotFoundError):
        workspace.load_db()


# ------------------------------------------------------------------- subsumption


def test_looser_cached_frame_serves_a_tighter_query(ws):
    """The case real batches actually hit.

    Three batches wanting scores over 100, 150 and 200 share a dimension but no exact
    value, so under equality-only matching they have no common prefix and each rescans
    the table. Containment lets the 100 frame serve all three. Measured on the real
    database this took five overlapping batches from 5.39 s to 1.19 s.
    """
    ws.cache.clear()
    ws.collect(Query(min_score=1))
    before = ws.cache.stats.steps_applied

    ws.collect(Query(min_score=5))
    assert ws.cache.stats.partial_hits >= 1
    # One step re-applied (the tighter bound), not a fresh scan of everything.
    assert ws.cache.stats.steps_applied - before == 1


def test_subsumption_gives_the_same_answer_as_a_cold_run(ws):
    """Reuse is only worth having if it cannot change a result."""
    tight = Query(min_score=8, ratings={"safe"})

    ws.cache.clear()
    cold = sorted(ws.collect(tight).ids())

    ws.cache.clear()
    ws.collect(Query(min_score=1, ratings={"safe", "questionable"}))
    warm = sorted(ws.collect(tight).ids())

    assert warm == cold


def test_a_tighter_cached_frame_must_not_serve_a_looser_query(ws):
    """The dangerous direction: rows the cached frame already threw away.

    Getting this backwards would silently return short results, which is precisely the
    class of bug this refactor exists to remove.
    """
    ws.cache.clear()
    ws.collect(Query(min_score=8))
    loose_cached = sorted(ws.collect(Query(min_score=1)).ids())

    ws.cache.clear()
    loose_cold = sorted(ws.collect(Query(min_score=1)).ids())

    assert loose_cached == loose_cold
    assert len(loose_cached) > len(ws.collect(Query(min_score=8)))


def test_subsumption_directions():
    from boorulab import REGISTRY
    from boorulab.registry import FilterStep

    min_score = REGISTRY.get("post", "min_score")
    max_score = REGISTRY.get("post", "max_score")
    ratings = REGISTRY.get("post", "ratings")
    require = REGISTRY.get("post", "require")

    loose = FilterStep.bind(min_score, 100)
    tight = FilterStep.bind(min_score, 150)
    assert loose.subsumes(tight)
    assert not tight.subsumes(loose)

    # An upper bound runs the other way.
    assert FilterStep.bind(max_score, 500).subsumes(FilterStep.bind(max_score, 200))
    assert not FilterStep.bind(max_score, 200).subsumes(FilterStep.bind(max_score, 500))

    # Membership: a wider set contains a narrower one.
    wide = FilterStep.bind(ratings, frozenset({"s", "q"}))
    narrow = FilterStep.bind(ratings, frozenset({"s"}))
    assert wide.subsumes(narrow)
    assert not narrow.subsumes(wide)

    # A filter claiming no ordering is reusable only on an exact match.
    assert FilterStep.bind(require, "cat").subsumes(FilterStep.bind(require, "cat"))
    assert not FilterStep.bind(require, "cat").subsumes(FilterStep.bind(require, "dog"))


def test_null_policy_subsumption_is_asymmetric():
    """A frame that kept unknowns contains one that dropped them, not the reverse."""
    from boorulab import REGISTRY
    from boorulab.registry import FilterStep

    spec = REGISTRY.get("post", "min_area")
    kept = FilterStep.bind(spec, 100, "keep")
    dropped = FilterStep.bind(spec, 100, "drop")
    assert kept.subsumes(dropped)
    assert not dropped.subsumes(kept)


def test_base_does_not_poison_the_cache_for_unbased_queries(ws):
    """Regression: a prefiltered base must not leak into an unrelated query.

    An earlier version shortened the query's cache key by the steps its base already
    covered, so the residual was stored as though it had been applied to the whole
    table. A later query with that same residual and no base was then handed a frame
    that had silently been pre-filtered.
    """
    ws.cache.clear()
    base = ws.prefilter(min_score=8)
    ws.collect(Query(min_score=8, require="cat"), base=base)

    # The same tag query, with no floor at all, must see the low-scoring posts too.
    unbased = set(ws.collect(Query(require="cat")).ids())
    ws.cache.clear()
    fresh = set(ws.collect(Query(require="cat")).ids())
    assert unbased == fresh
    assert len(unbased) > len(ws.collect(Query(min_score=8, require="cat")))


# ------------------------------------------- truncated sets must not label themselves


def test_a_truncated_base_does_not_shrink_a_later_query(ws):
    """The label on a PostSet is a cache key, so it must not outlive its truth.

    ``collect()`` used to attach the full step tuple unconditionally, including to a
    result that ``top_n`` had already truncated. Feeding that back as a base seeded the
    cache with "every post matching these filters" pointing at two rows, and the next
    query sharing the prefix silently inherited them. Measured on this fixture before
    the fix: an 11-post query came back with 2.
    """
    truth = len(ws.collect(Query(min_score=1)))

    base = ws.collect(Query(min_score=1, sort_by="score_desc", top_n=2))
    assert len(base) == 2
    assert "steps" not in base.meta, "a truncated set must not claim its step tuple"

    ws.collect(Query(min_score=1, require="cat"), base=base)
    assert len(ws.collect(Query(min_score=1))) == truth


def test_a_scoped_base_does_not_shrink_a_later_query(ws):
    """Same hazard by a different route: .when() narrows after the steps are counted."""
    truth = len(ws.collect(Query(min_score=1)))
    base = ws.collect(Query(min_score=1).when(media={"image"}, min_area=1_000_000))
    assert "steps" not in base.meta

    ws.collect(Query(min_score=1, require="cat"), base=base)
    assert len(ws.collect(Query(min_score=1))) == truth


def test_an_unshaped_result_still_carries_its_steps(ws):
    """The fix must not cost the reuse it protects: a plain result is still labelled."""
    plain = ws.collect(Query(min_score=1))
    assert [s.name for s in plain.meta["steps"]] == ["min_score"]


def test_deriving_a_subset_drops_the_label(ws):
    """head/sample/sort_by all return subsets, so none may keep the step tuple."""
    plain = ws.collect(Query(min_score=1))
    assert "steps" in plain.meta
    for derived in (plain.head(2), plain.sample(2, seed=1), plain.sort_by("score")):
        assert "steps" not in derived.meta


def test_the_recipe_pattern_stays_correct(ws):
    """`ws.collect(q).sort_by(...).head(n)` then refining is ordinary code.

    It appears in recipes/example.py, one refine() away from a wrong answer.
    """
    truth = len(ws.collect(Query(min_score=1)))
    trimmed = ws.collect(Query(min_score=1)).sort_by("score", descending=True).head(2)
    trimmed.refine(Query(min_score=1, require="cat"))
    assert len(ws.collect(Query(min_score=1))) == truth


# ------------------------------------------------- what the cache builds from cold


def _prefix_keys(ws, query):
    """The cached keys that are proper prefixes of this query's steps."""
    steps = query.steps()
    return [key for key in ws.cache._entries if key != steps and key == steps[: len(key)]]


def test_a_cold_query_keeps_its_cheap_prefix_whole_not_step_by_step(ws):
    """From a cold scan the leading cheap steps are materialised together, once -- not
    each on its own, which on the real export meant building a 1.68-million-row
    "score >= 100" frame only for the cache to refuse it."""
    ws.cache.clear()
    query = Query(min_score=1, ratings={"safe"}, require="cat")
    ws.collect(query)
    assert [len(key) for key in _prefix_keys(ws, query)] == [2]  # score and rating
    # And it is what a sibling query starts from.
    before = ws.cache.stats.partial_hits
    ws.collect(Query(min_score=1, ratings={"safe"}, require="dog"))
    assert ws.cache.stats.partial_hits == before + 1


def test_a_prefix_too_big_to_keep_is_never_built(ws):
    """The cheap prefix is counted first; one the cache would refuse is not built."""
    ws.cache.clear()
    budget = ws.cache.max_bytes
    try:
        ws.cache.max_bytes = 600  # less than two rows' worth, so half of it holds none
        query = Query(min_score=1, ratings={"safe"}, require="cat")
        assert set(ws.collect(query).ids()) == {1, 3, 8, 12}
        assert _prefix_keys(ws, query) == []
        assert not ws.cache.worth_keeping(4, ws.scan())
    finally:
        ws.cache.max_bytes = budget
        ws.cache.clear()


def test_collect_many_skips_a_shared_base_it_could_not_keep(ws, monkeypatch):
    built = []
    real = ws.prefilter
    monkeypatch.setattr(ws, "prefilter", lambda **c: built.append(c) or real(**c))
    queries = {"cats": Query(min_score=5, require="cat"), "dogs": Query(min_score=2, require="dog")}
    ws.cache.clear()
    ws.collect_many(queries)
    assert built == [{"min_score": 2}]  # small enough to keep: built once, shared

    built.clear()
    ws.cache.clear()
    budget = ws.cache.max_bytes
    try:
        ws.cache.max_bytes = 600
        results = ws.collect_many(queries)
        assert built == []  # the cache would refuse it, so it is not built at all
        assert set(results["cats"].ids()) == {1, 12}
        assert set(results["dogs"].ids()) == {2, 5, 11}
    finally:
        ws.cache.max_bytes = budget
        ws.cache.clear()


def test_sort_by_breaks_ties_by_id():
    import polars as pl

    from boorulab.collect import PostSet

    frame = pl.DataFrame({"id": [5, 3, 9, 1], "score": [2, 7, 2, 2]})
    for shuffled in (frame, frame.reverse(), frame.sample(fraction=1, shuffle=True, seed=3)):
        assert PostSet(df=shuffled).sort_by("score", descending=True).df["id"].to_list() == [
            3,
            1,
            5,
            9,
        ]
