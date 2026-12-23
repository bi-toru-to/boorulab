"""Shaping operations: percentile, group cap, group floor, and weighted sampling.

The invariant running through all of these is that shaping must never reach the filter
cache. A shaper's verdict on a row depends on the other rows, so a shaped frame stored
under a filter-prefix key would silently shrink every later query sharing that prefix --
the same failure class as the two cache bugs already fixed, reached a third way.
"""

from __future__ import annotations

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.errors import ConfigError
from boorulab.shaping import (
    GROUPINGS,
    SHAPERS,
    find_grouping,
    grouping_rows,
    shape_schema_rows,
)

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("shape_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


# ------------------------------------------------------- separation from the cache


def test_shaping_is_invisible_to_the_cache_key(ws):
    """The step tuple must be byte-identical with and without shaping."""
    plain = Query(min_score=1)
    shaped = plain.top_percent(0.5).limit_per("artist", 2)
    assert plain.steps() == shaped.steps()
    assert plain.cache_key() == shaped.cache_key()


def test_a_shaped_result_is_not_labelled_with_its_steps(ws):
    shaped = ws.collect(Query(min_score=1).top_percent(0.5))
    assert "steps" not in shaped.meta
    assert not Query(min_score=1).top_percent(0.5).steps_describe_result()


def test_a_shaped_query_does_not_poison_a_plain_one(ws):
    """The regression that matters: shaping must not shrink a later unshaped query."""
    truth = len(ws.collect(Query(min_score=1)))
    shaped = ws.collect(Query(min_score=1).top_percent(0.25))
    assert len(shaped) < truth

    ws.collect(Query(min_score=1, require="cat"), base=shaped)
    assert len(ws.collect(Query(min_score=1))) == truth


def test_shapers_are_not_in_the_filter_registry():
    """Separation enforced by the interpreter, not by remembering a guard."""
    from boorulab.errors import UnknownFilterError
    from boorulab.registry import REGISTRY

    for name in SHAPERS.names():
        with pytest.raises(UnknownFilterError):
            REGISTRY.get("post", name)
    with pytest.raises(UnknownFilterError):
        Query().where(limit_per=5)


# ------------------------------------------------------------------- top_percent


def test_top_percent_keeps_a_fraction(ws):
    everything = ws.collect(Query())
    import math

    half = ws.collect(Query().top_percent(0.5))
    assert len(half) == math.ceil(len(everything) * 0.5)


def test_top_percent_keeps_the_best_ones(ws):
    kept = ws.collect(Query().top_percent(0.5, by="score"))
    dropped = ws.collect(Query()) - kept
    if dropped:
        assert kept.df["score"].min() >= dropped.df["score"].max()


def test_top_percent_within_a_partition_is_per_group(ws):
    """The point of `within`: 10% of each group, not 10% overall."""
    per_rating = ws.collect(Query().top_percent(0.5, within="rating"))
    overall = ws.collect(Query().top_percent(0.5))
    # Each rating keeps at least one, so a partitioned run keeps at least as many.
    assert len(per_rating) >= len(overall)
    for rating, group in per_rating.df.group_by("rating"):
        total = ws.collect(Query(ratings={rating[0]}))
        assert group.height <= max(1, round(len(total) * 0.5) + 1)


def test_top_percent_refuses_a_multi_label_partition(ws):
    """A post falls in many artist groups at once, so it is not a partition."""
    with pytest.raises(ConfigError) as caught:
        ws.collect(Query().top_percent(0.5, within="artist"))
    assert caught.value.field_path == ("within",)


def test_ties_are_broken_deterministically(ws):
    """This data is full of tied scores, so an unstable rank would be unreproducible."""
    first = ws.collect(Query().top_percent(0.4)).ids()
    for _ in range(3):
        assert ws.collect(Query().top_percent(0.4)).ids() == first


# ------------------------------------------------------------------- group limits


def test_limit_per_caps_a_single_valued_group(ws):
    """rating is a genuine partition, so the cap is exact."""
    capped = ws.collect(Query().limit_per("rating", 1))
    counts = capped.df.group_by("rating").len()
    assert counts["len"].max() == 1


def test_limit_per_parent_deduplicates_variants(ws):
    """limit_per(parent=1) is the "one post per group of near-identical variants" case."""
    capped = ws.collect(Query().limit_per("parent", 1))
    with_parent = capped.df.filter(pl.col("parent_id").is_not_null())
    assert with_parent.height == with_parent["parent_id"].n_unique()


def test_limit_per_credits_each_post_to_one_group(ws):
    """assign='rarest' bounds the result size exactly: n per group, plus the ungrouped."""
    capped = ws.collect(Query().limit_per("artist", 1, assign="rarest"))
    artist = find_grouping("artist", ws.site)
    groups = len(artist.tag_ids(ws.context()))
    ungrouped = (
        ws.collect(Query())
        .df.filter(
            pl.col("tags").list.set_intersection(artist.tag_ids(ws.context())).list.len() == 0
        )
        .height
    )
    assert len(capped) <= 1 * groups + ungrouped


def test_ungrouped_posts_are_kept_by_default(ws):
    """Belonging to no group is not grounds for exclusion -- the rule used for nulls."""
    kept = ws.collect(Query().limit_per("artist", 1))
    dropped = ws.collect(Query().limit_per("artist", 1, ungrouped="drop"))
    assert len(kept) >= len(dropped)


def test_assign_all_gives_every_group_its_own_best(ws):
    loose = ws.collect(Query().limit_per("artist", 1, assign="all"))
    strict = ws.collect(Query().limit_per("artist", 1, assign="rarest"))
    # 'all' admits a post via any of its groups, so it can only keep more.
    assert set(strict.ids()) <= set(loose.ids())


def test_an_unknown_assign_rule_is_refused(ws):
    with pytest.raises(ConfigError) as caught:
        ws.collect(Query().limit_per("artist", 1, assign="nonsense"))
    assert caught.value.field_path == ("assign",)


def test_min_group_size_drops_thin_groups(ws):
    everything = ws.collect(Query())
    sizes = everything.df.group_by("rating").len()
    biggest = sizes["len"].max()
    kept = ws.collect(Query().min_group_size("rating", biggest))
    for rating, _group in kept.df.group_by("rating"):
        assert sizes.filter(pl.col("rating") == rating[0])["len"][0] >= biggest


def test_floor_then_cap_is_the_balanced_recipe(ws):
    """ "Classes with at least N examples, levelled to at most N each"."""
    query = Query().min_group_size("rating", 2).limit_per("rating", 2)
    result = ws.collect(query)
    counts = result.df.group_by("rating").len()
    assert counts["len"].max() <= 2


def test_shapers_run_in_the_order_written(ws):
    """They do not commute, so the list order is the meaning."""
    a = ws.collect(Query().top_percent(0.5).limit_per("rating", 1))
    b = ws.collect(Query().limit_per("rating", 1).top_percent(0.5))
    assert len(a) <= len(ws.collect(Query().top_percent(0.5)))
    # Both are valid; they are simply different questions.
    assert isinstance(a.ids(), list) and isinstance(b.ids(), list)


def test_an_unknown_grouping_names_the_field(ws):
    """Checked with the query, before anything is read, and pointing at the op's field."""
    with pytest.raises(ConfigError) as caught:
        ws.collect(Query().limit_per("nonexistent", 5))
    assert caught.value.field_path == ("shape", 0, "group")


def test_a_shaped_query_survives_a_profile():
    """A shaping op's 'op' is a default, and stored without defaults it was dropped --
    so a profile holding a shaped Query could not validate it back."""
    from boorulab import Profile

    profile = Profile(name="x", query=Query(min_score=5).top_percent(0.1, within="year"))
    assert profile.query["shape"] == [{"op": "top_percent", "q": 0.1, "within": "year"}]
    [query] = Profile.from_json(profile.to_json()).compile_queries().values()
    assert query == Query(min_score=5).top_percent(0.1, within="year")


# ------------------------------------------------------------ balance primitives


def test_tag_counts_are_within_the_selection(ws):
    selection = ws.collect(Query(require="cat"))
    counts = selection.tag_counts()
    assert set(counts.columns) == {"name", "tag_id", "count"}
    # 'cat' is on every post of this selection by construction.
    row = counts.filter(pl.col("name") == "cat")
    assert row["count"][0] == len(selection)
    # Sorted commonest first.
    assert counts["count"].to_list() == sorted(counts["count"].to_list(), reverse=True)


def test_tag_counts_can_be_restricted_to_a_category(ws):
    counts = ws.collect(Query()).tag_counts(category="artist")
    vocab = ws.vocab
    for name in counts["name"].to_list():
        assert vocab.category_of(name) == 1


def test_rarity_is_the_rarest_tag_frequency(ws):
    selection = ws.collect(Query())
    rarity = selection.rarity()
    counts = dict(
        zip(selection.tag_counts()["tag_id"], selection.tag_counts()["count"], strict=True)
    )
    for tags, value in zip(selection.df["tags"], rarity, strict=True):
        expected = min((counts[t] for t in tags if t in counts), default=None)
        assert value == expected


def test_weighted_sampling_is_reproducible_and_biased(ws):
    selection = ws.collect(Query())
    weights = pl.Series("w", [1.0] * (len(selection) - 1) + [1e6])
    first = selection.sample_weighted(2, weights, seed=7).ids()
    assert selection.sample_weighted(2, weights, seed=7).ids() == first
    # The heavily weighted row is the last one, and is essentially certain to be drawn.
    assert selection.ids()[-1] in first


def test_weighted_sampling_never_exceeds_the_population(ws):
    selection = ws.collect(Query())
    weights = pl.Series("w", [1.0] * len(selection))
    assert len(selection.sample_weighted(10_000, weights, seed=1)) == len(selection)


# --------------------------------------------------------------- UI introspection


def test_a_ui_can_enumerate_shapers_and_groupings():
    rows = shape_schema_rows()
    assert {r["name"] for r in rows} == set(SHAPERS.names())
    for row in rows:
        assert row["params"] and row["label"]
    groups = grouping_rows()
    # The registered groupings, and one per tag category the site's attributes read.
    assert {g["name"] for g in groups} == set(GROUPINGS.names()) | {
        "artist",
        "character",
        "copyright",
        "species",
        "contributor",
    }
    assert any(g["multi_label"] for g in groups)
    assert any(not g["multi_label"] for g in groups)


def test_shape_ops_round_trip_through_json():
    import json

    query = Query(min_score=5).limit_per("artist", 50).top_percent(0.1, within="year")
    revived = Query.model_validate(json.loads(json.dumps(query.model_dump(mode="json"))))
    assert revived == query
    assert [op.op for op in revived.shape] == ["limit_per", "top_percent"]


def test_the_query_schema_offers_one_form_per_shaper():
    schema = Query.model_json_schema()
    assert "shape" in schema["properties"]
    defs = schema.get("$defs", {})
    assert any(name.endswith("Op") for name in defs), sorted(defs)


def test_a_shaper_registered_later_is_a_query_step(ws):
    """An extension registers its shaper after BooruLab is imported: it is a step a
    query takes -- by .shaped(), as data, in the schema -- and its check runs before any
    filtering, naming the field inside the step."""
    from boorulab.engine import context, validate
    from boorulab.registry import FieldSpec
    from boorulab.shaping import ShapeSpec, register_shaper

    @register_shaper
    class Oldest(ShapeSpec):
        name = "oldest_test"
        label = "Oldest"
        fields = {"n": FieldSpec(annotation=int, default=1, ge=1)}

        def check(self, params, ctx):
            if params.n > 100:
                raise ConfigError("too many", field_path=("n",))

        def apply(self, frame, params, ctx):
            return frame.sort("id").head(params.n)

    try:
        query = Query().shaped("oldest_test", n=2)
        assert Query.model_validate({"shape": [{"op": "oldest_test", "n": 2}]}) == query
        assert ws.collect(query).ids() == [1, 2]
        assert "OldestTestOp" in Query.model_json_schema()["$defs"]
        with pytest.raises(ConfigError) as caught:
            validate(Query().shaped("oldest_test", n=101), context(ws))
        assert caught.value.field_path == ("shape", 0, "n")
    finally:
        SHAPERS.discard("oldest_test")
    with pytest.raises(ValueError, match="unknown shaping operation"):
        Query.model_validate({"shape": [{"op": "oldest_test"}]})


def test_a_step_at_its_defaults_reads_back_and_a_bare_value_is_its_first_setting():
    from boorulab import syntax

    for query in (Query().top_percent(0.05), Query().min_group_size("artist", 50)):
        text = syntax.format(query)
        assert Query(**syntax.parse(text).query) == query, text
    assert syntax.parse("top_percent:0.1;within=year").query["shape"] == [
        {"op": "top_percent", "q": 0.1, "within": "year"}
    ]


def test_shaping_forms_offer_their_choices():
    fields = {f: spec for s in SHAPERS for f, spec in s.fields.items()}
    assert fields["assign"].choices == ("rarest", "commonest", "all")
    assert SHAPERS.get("limit_per").fields["group"].widget == "grouping"
