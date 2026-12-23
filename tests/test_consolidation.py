"""The shared registry base, the single tag explode, and vectorised naming.

These are refactors, so the tests are equivalence proofs rather than feature tests: the
new code is held to the output of the code it replaced, which is kept here verbatim as
an oracle rather than trusted from memory.
"""

from __future__ import annotations

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab._registry import FieldSpec, Registry, discriminated_union, field_info
from boorulab.errors import ConfigError, UnknownFilterError
from boorulab.paths import safe_name, safe_name_expr

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("consolidation_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


# ------------------------------------------------------------- the registry base


class _Spec:
    def __init__(self, name, entity=None, cost=0):
        self.name, self.entity, self.cost = name, entity, cost


def test_one_registry_class_serves_every_registry():
    from boorulab.registry import REGISTRY
    from boorulab.shaping import GROUPINGS, SHAPERS

    for registry in (REGISTRY, SHAPERS, GROUPINGS):
        assert isinstance(registry, Registry)


def test_duplicates_are_refused():
    registry: Registry = Registry("widget")
    registry.add(_Spec("a"))
    with pytest.raises(TypeError, match="already registered"):
        registry.add(_Spec("a"))


def test_unknown_names_carry_the_kind_as_field_path():
    registry: Registry = Registry("widget")
    registry.add(_Spec("a"))
    with pytest.raises(ConfigError) as caught:
        registry.get("b")
    assert caught.value.field_path == ("widget",)
    assert "available: a" in str(caught.value)


def test_filters_keep_their_own_error_and_order():
    """A filter's field *is* its keyword, so its error names the keyword."""
    from boorulab.registry import REGISTRY

    with pytest.raises(UnknownFilterError) as caught:
        REGISTRY.get("post", "min_sparkliness")
    assert caught.value.field_path == ("min_sparkliness",)
    costs = [spec.cost for spec in REGISTRY.for_entity("post")]
    assert costs == sorted(costs)


def test_entity_partitioning_is_opt_in():
    split: Registry = Registry("widget", by_entity=True)
    split.add(_Spec("a", entity="post"))
    split.add(_Spec("a", entity="pool"))  # same name, different entity: allowed
    assert split.entities() == ("pool", "post")
    assert len(split) == 2


def test_field_info_maps_container_annotations():
    annotation, info = field_info(FieldSpec(annotation=tuple, help="ids"), title="ids")
    assert annotation == (tuple[int | str, ...] | None)
    assert info.description == "ids"

    annotation, info = field_info(
        FieldSpec(annotation=int, ge=1, label="Count"), title="n", extra={"x-cost": 5}
    )
    assert info.title == "Count"
    assert info.json_schema_extra["x-cost"] == 5


def test_a_single_member_union_is_just_the_member():
    class Only:
        pass

    assert discriminated_union([Only]) is Only
    with pytest.raises(TypeError):
        discriminated_union([])


# ----------------------------------------------------------------- the tag explode


def test_pairs_drop_untagged_posts_and_number_positions():
    from boorulab import tagframe

    frame = pl.DataFrame(
        {
            "id": pl.Series([1, 2, 3], dtype=pl.UInt32),
            "tags": pl.Series([[10, 20, 30], [], [40]], dtype=pl.List(pl.UInt32)),
        }
    )
    rows = tagframe.pairs(frame, position=True).collect()
    assert rows["id"].to_list() == [1, 1, 1, 3]
    assert rows["tag"].to_list() == [10, 20, 30, 40]
    assert rows["position"].to_list() == [0, 1, 2, 0]
    assert rows["position"].dtype == pl.UInt16


def _rarity_oracle(posts, category=None):
    """The plain way to work it out: a Python loop over every post's tags."""
    counts = posts.tag_counts(category=category)
    lookup = dict(zip(counts["tag_id"].to_list(), counts["count"].to_list(), strict=True))
    if not lookup:
        return pl.Series("rarity", [None] * posts.df.height, dtype=pl.UInt32)
    values = [
        min((lookup[t] for t in tags if t in lookup), default=None) for tags in posts.df["tags"]
    ]
    return pl.Series("rarity", values, dtype=pl.UInt32)


@pytest.mark.parametrize("category", [None, "artist", "general", "copyright"])
def test_vectorised_rarity_equals_the_loop_it_replaced(ws, category):
    posts = ws.collect(Query())
    new = posts.rarity(category=category)
    old = _rarity_oracle(posts, category)
    assert new.dtype == old.dtype == pl.UInt32
    assert new.to_list() == old.to_list()


def test_rarity_keeps_row_order_after_sorting(ws):
    posts = ws.collect(Query()).sort_by("score", descending=True)
    assert posts.rarity().to_list() == _rarity_oracle(posts).to_list()


def test_tag_counts_resolve_names_by_position(ws):
    counts = ws.collect(Query()).tag_counts()
    for name, tag_id in zip(counts["name"], counts["tag_id"], strict=True):
        assert ws.vocab.name_of(tag_id) == name


@pytest.mark.parametrize("category", ["general", "species", "meta", "artist"])
def test_category_filtering_matches_the_old_membership_test(ws, category):
    """Positional category lookup must select exactly what set membership did."""
    from boorulab import tagframe

    posts = ws.collect(Query())
    new = posts.tag_counts(category=category)
    wanted = sorted(ws.vocab.ids_in_categories({ws.site.category_code(category)}))
    old = tagframe.counts(posts.df).filter(pl.col("tag_id").is_in(wanted))
    assert set(new["tag_id"].to_list()) == set(old["tag_id"].to_list())


# --------------------------------------------------------- vectorised sanitising


BATTERY = [
    "plain",
    "My_Pool_by_Tom/Fun_Circle",
    'a<b>c:d"e|f?g*h' + chr(92) + "i",
    "trailing dots...",
    "trailing space   ",
    "   leading space",
    "CON",
    "con.txt",
    "LPT1",
    "COM9.tar.gz",
    "NUL ",
    "....",
    "",
    " ",
    chr(12288) + "ideographic" + chr(12288),
    chr(28) + "file separator",
    "tab" + chr(9) + "inside",
    "nul" + chr(0) + "inside",
    "e" + chr(0x301),  # decomposed; NFC turns it into one character
    "x" * 150,
    "y" * 119 + ". z",
    "ゴジラ",
    "3d_(artwork)",
    "16:9",
    "a.b.c.",
]


@pytest.mark.parametrize("max_length", [120, 10])
def test_vectorised_sanitiser_equals_the_scalar_one(max_length):
    """A filename must not depend on which code path produced it."""
    frame = pl.DataFrame({"name": BATTERY})
    vectorised = frame.select(safe_name_expr(pl.col("name"), max_length=max_length))[
        "name"
    ].to_list()
    scalar = [safe_name(n, max_length=max_length) for n in BATTERY]
    mismatches = [
        (raw, v, s) for raw, v, s in zip(BATTERY, vectorised, scalar, strict=True) if v != s
    ]
    assert not mismatches, mismatches


def test_vectorised_sanitiser_turns_null_into_the_fallback():
    frame = pl.DataFrame({"name": pl.Series([None, "ok"], dtype=pl.String)})
    out = frame.select(safe_name_expr(pl.col("name"), fallback="unknown"))["name"]
    assert out.to_list() == ["unknown", "ok"]
