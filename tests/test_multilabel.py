"""Multi-label artist grouping, exercised for real.

An artist-grouping test on fixture posts that carry no artist tag passes while only ever
reaching the "ungrouped" branch. These run against `fixtures.write_artist_exports`, where
the multi-label code has work to do.

Expected results are worked out by hand from the fixture, not read back from the code.
Within the selection: posting_policy is on 6 posts, artist_alpha 5, artist_beta 3,
artist_gamma 3. Post 205 credits alpha *and* beta; beta's and gamma's own posts all also
carry posting_policy, a policy tag in the artist category.
"""

from __future__ import annotations

import pytest

from boorulab import Query, Workspace

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("artists_ws")
    fixtures.write_artist_exports(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def ids(posts) -> set[int]:
    return set(posts.ids())


def artists_present(ws, posts) -> set[str]:
    counts = posts.tag_counts(category="artist")
    return set(counts["name"].to_list()) - {"posting_policy"}


def test_the_fixture_really_is_multi_label(ws):
    """Guards against the vacuous case recurring: grouping must have work to do."""
    counts = ws.collect(Query()).tag_counts(category="artist")
    assert dict(zip(counts["name"], counts["count"], strict=True)) == {
        "posting_policy": 6,
        "artist_alpha": 5,
        "artist_beta": 3,
        "artist_gamma": 3,
    }
    assert counts["count"].to_list() == sorted(counts["count"].to_list(), reverse=True)


# ------------------------------------------------------------- crediting rules


def test_rarest_credits_posts_to_their_real_artist(ws):
    """The default. Every real artist survives a cap of one."""
    capped = ws.collect(Query().limit_per("artist", 1))
    # alpha's best solo, the collaboration (credited to beta, the rarer of the two),
    # gamma's best, the policy-only post, and both posts with no artist at all.
    assert ids(capped) == {201, 205, 208, 211, 212, 213}
    assert artists_present(ws, capped) == {"artist_alpha", "artist_beta", "artist_gamma"}


def test_commonest_loses_an_artist_to_the_policy_tag(ws):
    """The failure measured on the real export, reproduced in miniature.

    Every gamma post also carries posting_policy, the commonest "artist", so under
    commonest-wins all of them are credited to it and capped away. On the real export
    the same effect removed 239 of 7,167 artists.
    """
    capped = ws.collect(Query().limit_per("artist", 1, assign="commonest"))
    assert ids(capped) == {205, 211, 212, 213}
    assert "artist_gamma" not in artists_present(ws, capped)


def test_all_lets_every_group_keep_its_own_best(ws):
    capped = ws.collect(Query().limit_per("artist", 1, assign="all"))
    # alpha's and beta's best are the same post (the collaboration).
    assert ids(capped) == {205, 208, 211, 212, 213}


def test_rarest_result_size_is_exactly_bounded(ws):
    """n per group plus the ungrouped, never more: each post is credited once."""
    capped = ws.collect(Query().limit_per("artist", 2))
    groups, ungrouped = 4, 2
    assert len(capped) <= 2 * groups + ungrouped


def test_ungrouped_posts_can_be_dropped(ws):
    capped = ws.collect(Query().limit_per("artist", 1, ungrouped="drop"))
    assert ids(capped) == {201, 205, 208, 211}


# ------------------------------------------------------------------ group floor


def test_floor_keeps_posts_with_any_large_enough_group(ws):
    # Only posting_policy has 6 members, so only posts carrying it survive.
    floored = ws.collect(Query().min_group_size("artist", 6))
    assert ids(floored) == {206, 207, 208, 209, 210, 211, 212, 213}


def test_floor_at_four_keeps_everything_attached_to_alpha_or_the_policy(ws):
    floored = ws.collect(Query().min_group_size("artist", 4, ungrouped="drop"))
    assert ids(floored) == set(range(201, 212))


def test_floor_then_cap(ws):
    result = ws.collect(
        Query().min_group_size("artist", 4, ungrouped="drop").limit_per("artist", 1)
    )
    # Floor removes nothing grouped here; the cap then credits as in the rarest test,
    # re-measuring group sizes on the floored selection.
    assert ids(result) == {201, 205, 208, 211}


# -------------------------------------------------------------------- rarity


def test_rarity_reads_the_rarest_artist_in_the_selection(ws):
    posts = ws.collect(Query()).sort_by("id")
    rarity = dict(zip(posts.ids(), posts.rarity(category="artist").to_list(), strict=True))
    assert {rarity[i] for i in (201, 202, 203, 204)} == {5}
    assert rarity[205] == 3  # min(alpha 5, beta 3)
    assert rarity[206] == rarity[207] == 3  # min(beta 3, policy 6)
    assert rarity[208] == rarity[209] == rarity[210] == 3
    assert rarity[211] == 6
    assert rarity[212] is None and rarity[213] is None


def test_rarity_matches_the_phase_five_loop_on_multi_label_data(ws):
    from .test_consolidation import _rarity_oracle

    posts = ws.collect(Query())
    for category in (None, "artist", "general"):
        assert (
            posts.rarity(category=category).to_list() == _rarity_oracle(posts, category).to_list()
        )
