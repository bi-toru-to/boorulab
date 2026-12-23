"""Set operations on PostSet, and what they are for.

The question these answer: how much of the algebra of sets can the library express?
A single ``Query`` cannot express all of it, and that is not a defect in the parser --
it is a structural limit of the grammar, proved below without touching the database.
Composition is what closes the gap, which is why the operators exist.
"""

from __future__ import annotations

import itertools

import polars as pl
import pytest

from boorulab import PostSet, Query, Workspace
from boorulab.errors import ConfigError

from . import fixtures

TAGS = ["cat", "dog", "solo"]


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("algebra_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


# ------------------------------------------------- what one query can and cannot say


def _monotone_dnfs(n_vars: int = 3) -> set[int]:
    """Every positive DNF over n tags, as a bitmask over the 2**n regions.

    A positive DNF is what ``require`` accepts: comma-separated tags are ANDed into a
    clause and ``|`` ORs the clauses. No negation can appear inside one.
    """
    assignments = range(1 << n_vars)
    clauses = [
        frozenset(c) for k in range(1, n_vars + 1) for c in itertools.combinations(range(n_vars), k)
    ]

    def clause_mask(lits) -> int:
        return sum(1 << r for r in assignments if all((r >> i) & 1 for i in lits))

    formulas = set()
    for k in range(1, len(clauses) + 1):
        for combo in itertools.combinations(clauses, k):
            mask = 0
            for clause in combo:
                mask |= clause_mask(clause)
            formulas.add(mask)
    return formulas


def test_one_query_reaches_exactly_100_of_the_255_combinations():
    """The structural limit, enumerated rather than argued.

    A query is ``require AND NOT exclude`` where both sides are positive DNFs, so both
    are monotone. That reaches 100 of the 255 non-empty combinations of the eight Venn
    regions over three tags. If this number ever changes the tag grammar has changed,
    and the claim in PostSet's docstring needs revisiting.
    """
    full = (1 << 8) - 1
    dnfs = _monotone_dnfs(3)
    requires = {full} | dnfs  # omitting require means "no constraint"
    excludes = {0} | dnfs  # omitting exclude means "nothing removed"

    reachable = {req & ~exc & full for req in requires for exc in excludes if req & ~exc & full}
    assert len(dnfs) == 18
    assert len(reachable) == 100
    assert full - len(reachable) == 155


def test_the_unreachable_ones_include_ordinary_requests():
    """ "(A and B), or C on its own" is not an exotic query, and cannot be written."""
    full = (1 << 8) - 1
    dnfs = _monotone_dnfs(3)
    reachable = {req & ~exc & full for req in ({full} | dnfs) for exc in ({0} | dnfs)}

    def mask(predicate) -> int:
        return sum(1 << r for r in range(8) if predicate(r))

    a_and_b_or_c_alone = mask(lambda r: (r & 0b011) == 0b011 or r == 0b100)
    odd_number = mask(lambda r: bin(r).count("1") % 2 == 1)
    all_or_none = mask(lambda r: bin(r).count("1") in (0, 3))

    assert a_and_b_or_c_alone not in reachable
    assert odd_number not in reachable
    assert all_or_none not in reachable

    # And some that are, so the limit is not being overstated.
    assert mask(lambda r: bin(r).count("1") == 1) in reachable  # exactly one
    assert mask(lambda r: bin(r).count("1") >= 2) in reachable  # at least two


# ------------------------------------------------------------------ the operators


def test_union_deduplicates_and_keeps_left_order(ws):
    left = ws.collect(Query(require="cat"))
    right = ws.collect(Query(require="cat"))
    combined = left | right
    assert len(combined) == len(left)
    assert combined.ids() == left.ids()


def test_inclusion_exclusion_holds(ws):
    a = ws.collect(Query(require="cat"))
    b = ws.collect(Query(require="solo"))
    assert len(a | b) == len(a) + len(b) - len(a & b)
    assert len(a ^ b) == len(a - b) + len(b - a)
    assert set((a & b).ids()) == set(a.ids()) & set(b.ids())
    assert set((a - b).ids()) == set(a.ids()) - set(b.ids())


def test_operators_match_their_named_methods(ws):
    a = ws.collect(Query(require="cat"))
    b = ws.collect(Query(require="solo"))
    assert (a | b).ids() == a.union(b).ids()
    assert (a & b).ids() == a.intersect(b).ids()
    assert (a - b).ids() == a.difference(b).ids()
    assert (a ^ b).ids() == a.symmetric_difference(b).ids()


def test_a_sorted_set_still_combines_correctly(ws):
    """Matching is on id, so trimming or reordering one side cannot break the algebra."""
    a = ws.collect(Query(require="solo")).sort_by("score", descending=True)
    b = ws.collect(Query(require="cat"))
    assert set((a & b).ids()) == set(a.ids()) & set(b.ids())


def test_set_operations_record_their_provenance(ws):
    a = ws.collect(Query(require="cat"))
    b = ws.collect(Query(require="solo"))
    combined = a | b
    assert combined.meta["operation"] == "union"
    # No single query produced this, and claiming one would mislead refine().
    assert combined.query is None


def test_incompatible_sets_are_refused_with_a_field_path(ws):
    a = ws.collect(Query(require="cat"))
    trimmed = PostSet(df=a.df.select("id", "md5"))
    with pytest.raises(ConfigError) as caught:
        a | trimmed
    assert caught.value.field_path == ("union",)

    with pytest.raises(TypeError):
        a | "not a post set"


# --------------------------------------------- the whole algebra, by composition


def _regions(workspace: Workspace, tags: list[str], base: dict) -> dict:
    """Each Venn region as one query: require what is in, exclude what is out."""
    out = {}
    for bits in itertools.product([0, 1], repeat=len(tags)):
        criteria = dict(base)
        inside = [t for t, b in zip(tags, bits, strict=True) if b]
        outside = [t for t, b in zip(tags, bits, strict=True) if not b]
        if inside:
            criteria["require"] = ", ".join(inside)
        if outside:
            criteria["exclude"] = " | ".join(outside)
        out[bits] = workspace.collect(Query(**criteria))
    return out


def test_the_eight_regions_partition_the_universe(ws):
    universe = ws.collect(Query())
    regions = _regions(ws, TAGS, {})
    assert sum(len(r) for r in regions.values()) == len(universe)
    # And they really are disjoint, not merely the right size in total.
    seen: set[int] = set()
    for region in regions.values():
        ids = set(region.ids())
        assert not (ids & seen)
        seen |= ids
    assert seen == set(universe.ids())


def test_all_255_combinations_are_reachable_by_union(ws):
    """The claim in full: every non-empty subset of the eight regions is constructible.

    255 is not a number anyone needs to reach in practice. It is the check that the
    library can express *any* set expression over three tags rather than a convenient
    subset of them, which one query provably cannot.
    """
    regions = _regions(ws, TAGS, {})
    keys = list(regions)

    built = {}
    for size in range(1, len(keys) + 1):
        for combo in itertools.combinations(keys, size):
            accumulated = regions[combo[0]]
            for key in combo[1:]:
                accumulated = accumulated | regions[key]
            expected = sum(len(regions[k]) for k in combo)
            assert len(accumulated) == expected, combo
            built[frozenset(combo)] = set(accumulated.ids())

    assert len(built) == 255
    # Distinct region-sets give distinct post sets wherever the regions are non-empty.
    non_empty = {k for k, v in regions.items() if len(v)}
    distinct = {
        frozenset(sorted(built[frozenset(c)]))
        for size in range(1, len(non_empty) + 1)
        for c in itertools.combinations(non_empty, size)
    }
    assert len(distinct) == 2 ** len(non_empty) - 1


def test_the_query_grammar_cannot_do_what_composition_can(ws):
    """The concrete case: (cat AND solo) OR dog-on-its-own."""
    both = ws.collect(Query(require="cat, solo"))
    dog_alone = ws.collect(Query(require="dog", exclude="cat | solo"))
    combined = both | dog_alone

    expected = set(both.ids()) | set(dog_alone.ids())
    assert set(combined.ids()) == expected
    # No single query produces this set. The nearest attempts do not.
    assert set(ws.collect(Query(require="cat, solo | dog")).ids()) != expected or not expected


# ------------------------------------------------------------ posts by id or md5


def test_skip_ids_excludes_by_post_id(ws):
    """Leave out posts named by id."""
    everything = ws.collect(Query())
    drop = everything.ids()[:3]
    kept = ws.collect(Query(skip_ids=[str(i) for i in drop]))
    assert set(kept.ids()) == set(everything.ids()) - set(drop)


def test_only_ids_restricts_to_a_list(ws):
    """Only the posts a list names."""
    everything = ws.collect(Query())
    wanted = everything.ids()[:4]
    got = ws.collect(Query(only_ids=[str(i) for i in wanted]))
    assert set(got.ids()) == set(wanted)


def test_id_lists_accept_md5s_and_ids_together(ws):
    """Ids and md5s are told apart by shape, so a list pasted from anywhere works and a
    mixed list works too.
    """
    everything = ws.collect(Query())
    rows = everything.df.head(4)
    mixed = [str(rows["id"][0]), rows["md5"][1], str(rows["id"][2]), rows["md5"][3]]
    got = ws.collect(Query(only_ids=mixed))
    assert set(got.ids()) == set(rows["id"].to_list())


def test_only_ids_composes_with_other_filters(ws):
    """A list of posts is just another filter.

    Passing only_ids alone is the "do not filter these" case, and adding any other
    criterion is the "filter them too" case. No separate switch is needed.
    """
    everything = ws.collect(Query())
    wanted = [str(i) for i in everything.ids()]
    unfiltered = ws.collect(Query(only_ids=wanted))
    filtered = ws.collect(Query(only_ids=wanted, min_score=5))
    assert len(unfiltered) == len(everything)
    assert set(filtered.ids()) <= set(unfiltered.ids())
    assert filtered.df["score"].min() >= 5


def test_skip_ids_reads_a_file(tmp_path, ws):
    from boorulab.filters.ids import load_id_file

    everything = ws.collect(Query())
    drop = everything.ids()[:2]
    listing = tmp_path / "already_downloaded.txt"
    listing.write_text(
        "\n".join([str(drop[0]), "", str(drop[1]), str(drop[0])]) + "\n",
        encoding="utf-8",
    )
    values = load_id_file(listing)
    assert values == (str(drop[0]), str(drop[1]))  # blanks and repeats dropped
    kept = ws.collect(Query(skip_ids=values))
    assert set(kept.ids()) == set(everything.ids()) - set(drop)


def test_skip_and_only_are_distinct_cache_entries(ws):
    """They read the same column, so a shared cache key would be a wrong-answer bug."""
    wanted = [str(i) for i in ws.collect(Query()).ids()[:3]]
    only = Query(only_ids=wanted).steps()
    skip = Query(skip_ids=wanted).steps()
    assert only != skip


def test_a_download_report_feeds_straight_back_into_skip_ids(ws):
    """The "save what I got, skip it next time" loop, without a settings file.

    The report is already data; nothing has to be written and read back.
    """
    first = ws.collect(Query(min_score=5)).head(2)
    remaining = ws.collect(Query(min_score=5, skip_ids=[str(i) for i in first.ids()]))
    assert not (set(remaining.ids()) & set(first.ids()))
    assert len(remaining) == len(ws.collect(Query(min_score=5))) - len(first)


# ------------------------------------------------ the filters added for completeness


def test_area_does_not_bound_width_or_height():
    """The justification for min_width/min_height existing at all.

    Area is w*h and aspect is w/h, so bounding those does not bound either side alone.
    Measured on the real export: `min_area=1920*1080` matches 51,737 safe images at
    score>=100, but only 31,437 are genuinely at least 1920 wide AND 1080 tall -- 20,300
    carry the pixel count in a different shape. Reproduced here deterministically.
    """
    from boorulab.filters.scalar import MinHeight, MinWidth
    from boorulab.registry import FilterContext

    frame = pl.DataFrame(
        {
            "id": pl.Series([1, 2, 3], dtype=pl.UInt32),
            # 1920*1080 = 2,073,600. The other two clear that area in a shape that
            # is too narrow or too short to be 1080p.
            "image_width": pl.Series([1920, 1000, 2100], dtype=pl.UInt32),
            "image_height": pl.Series([1080, 2100, 1000], dtype=pl.UInt32),
        }
    )
    threshold = 1920 * 1080
    area = frame.filter(
        (pl.col("image_width").cast(pl.Int64) * pl.col("image_height").cast(pl.Int64)) >= threshold
    )
    ctx = FilterContext(vocab=None, pools=None, store=None, on_missing="keep")
    both = frame.filter(MinWidth().expr(1920, ctx) & MinHeight().expr(1080, ctx))
    # All three clear the area bar; only one is actually 1920x1080 or better.
    assert area.height == 3
    assert both["id"].to_list() == [1]


def test_max_variants_mirror_their_minima(ws):
    for lo, hi, _column in (
        ("min_fav_count", "max_fav_count", "fav_count"),
        ("min_width", "max_width", "image_width"),
        ("min_height", "max_height", "image_height"),
        ("min_tags", "max_tags", None),
    ):
        # on_missing="drop" on both ends, because a post whose value is unknown is
        # legitimately kept by *both* bounds under the default "keep" policy -- that
        # is the null policy working, not the filters overlapping.
        policy = {lo: "drop", hi: "drop"}
        low = ws.collect(Query(**{lo: 1}, on_missing=policy))
        high = ws.collect(Query(**{hi: 0}, on_missing=policy))
        assert not (set(low.ids()) & set(high.ids())), f"{lo}/{hi} overlap at the split"


def test_tag_count_filters_read_the_list_length(ws):
    everything = ws.collect(Query())
    lengths = [len(t) for t in everything.df["tags"]]
    cutoff = sorted(lengths)[len(lengths) // 2]
    assert len(ws.collect(Query(min_tags=cutoff))) == sum(1 for n in lengths if n >= cutoff)
    assert len(ws.collect(Query(max_tags=cutoff))) == sum(1 for n in lengths if n <= cutoff)


def test_exclude_extensions_is_not_the_mirror_of_extensions(ws):
    """The semantic difference: what happens to a format neither query mentions.

    Naming what you want drops a newly-added format; naming what you do not want keeps
    it. That is why both exist rather than one being sugar for the other.
    """
    everything = ws.collect(Query())
    present = set(everything.df["file_ext"].to_list())
    assert len(present) >= 2, "fixture needs at least two extensions"

    one = sorted(present)[0]
    keep_one = ws.collect(Query(extensions={one}))
    drop_one = ws.collect(Query(exclude_extensions={one}))

    assert set(keep_one.ids()) | set(drop_one.ids()) == set(everything.ids())
    assert not (set(keep_one.ids()) & set(drop_one.ids()))
    # The distinguishing case: a third extension is kept by exclude, dropped by include.
    others = present - {one}
    if others:
        assert set(drop_one.df["file_ext"].to_list()) == others


def test_exclusion_sets_nest_the_other_way_for_the_cache(ws):
    """Excluding less is the looser frame, so `subset` is the containment direction."""
    from boorulab.registry import REGISTRY, FilterStep

    spec = REGISTRY.get("post", "exclude_extensions")
    loose = FilterStep.bind(spec, frozenset({"png"}), "keep")
    tight = FilterStep.bind(spec, frozenset({"png", "jpg"}), "keep")
    assert loose.subsumes(tight)
    assert not tight.subsumes(loose)


def test_has_source_partitions_the_table(ws):
    everything = ws.collect(Query())
    with_src = ws.collect(Query(has_source=True))
    without = ws.collect(Query(has_source=False))
    assert len(with_src) + len(without) == len(everything)


def test_dates_can_condition_a_scoped_block(ws):
    """The step-function form of a dynamic threshold: older posts must score higher."""
    query = Query().when(max_date="2010", min_score=8).when(min_date="2011", min_score=1)
    result = ws.collect(query)
    for row in result.df.iter_rows(named=True):
        if row["created_at"].year <= 2010:
            assert row["score"] >= 8
