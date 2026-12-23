"""Required versus excluded tags: require wins, per branch, and says so.

Every expectation is written out by hand against the fixture, and each semantic test
names the post that makes it non-vacuous -- the main fixture has no post carrying both
`cat` and `dog`, so a per-branch test written there would pass under global dropping
too. The distinguishing cases use `fixtures.write_artist_exports` instead.
"""

from __future__ import annotations

import json
import warnings

import pytest

from boorulab import Query, Workspace
from boorulab.diagnostics import Diagnostic, BooruLabWarning, TagConflictWarning
from boorulab.filters.tags import find_conflicts

from . import fixtures


def _workspace(tmp_path_factory, name, writer) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp(name)
    writer(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    return _workspace(tmp_path_factory, "conflict_ws", fixtures.write_all)


@pytest.fixture(scope="module")
def art(tmp_path_factory) -> Workspace:
    return _workspace(tmp_path_factory, "conflict_art", fixtures.write_artist_exports)


def ids(workspace, **criteria) -> set[int]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", BooruLabWarning)
        return set(workspace.collect(Query(**criteria)).ids())


# ---------------------------------------------------------------- the semantics


def test_a_single_branch_conflict_keeps_the_required_posts(ws):
    """Requiring `cat, solo` while excluding `cat` keeps the required post rather than
    nothing: post 1 is the only `cat, solo` post."""
    with pytest.warns(TagConflictWarning, match="require wins"):
        result = set(ws.collect(Query(require="cat, solo", exclude="cat")).ids())
    assert result == {1} == ids(ws, require="cat, solo")


def test_per_branch_differs_from_dropping_the_exclusion(art):
    """The case that decides between the two readings, made concrete.

    require `artist_beta, tree | posting_policy`, exclude `artist_beta`. The exclusion
    annihilates only the first branch. Post 206 carries artist_beta and posting_policy
    but no tree: only the *second* branch selects it, and that branch did not ask for
    artist_beta, so the exclusion still applies to it.
    """
    query = Query(require="artist_beta, tree | posting_policy", exclude="artist_beta")
    with pytest.warns(TagConflictWarning):
        per_branch = set(art.collect(query).ids())

    reference = ids(art, require="artist_beta, tree") | ids(
        art, require="posting_policy", exclude="artist_beta"
    )
    global_drop = ids(art, require="artist_beta, tree | posting_policy")

    assert per_branch == reference == {205, 207, 208, 209, 210, 211}
    assert global_drop - per_branch == {206}


def test_a_narrower_exclusion_is_not_a_conflict(ws):
    """exclude {cat, comic} does not empty require {cat}: post 3 is the only cat+comic.

    (Post 6 is tagged cat too, but is a deleted post and never reaches the database.)
    """
    with warnings.catch_warnings():
        warnings.simplefilter("error", TagConflictWarning)
        result = set(ws.collect(Query(require="cat", exclude="cat, comic")).ids())
    assert result == ids(ws, require="cat") - {3} == {1, 8, 12}


def test_wildcards_are_compared_through_resolved_tags(art):
    """`artist_*` covers `artist_alpha`, which comparing the strings would not see."""
    conflicts = find_conflicts("artist_alpha", "artist_*", art.vocab)
    assert len(conflicts) == 1
    assert conflicts[0].implied_by == (("artist_*", "artist_alpha"),)

    with pytest.warns(TagConflictWarning):
        kept = set(art.collect(Query(require="artist_alpha", exclude="artist_*")).ids())
    assert kept == {201, 202, 203, 204, 205}


def test_a_wildcard_requirement_is_not_annihilated_by_one_of_its_tags(art):
    """require `artist_*`, exclude `artist_alpha`: other artists remain, so no conflict."""
    assert find_conflicts("artist_*", "artist_alpha", art.vocab) == []
    assert ids(art, require="artist_*", exclude="artist_alpha") == {206, 207, 208, 209, 210}


def test_a_query_without_both_filters_has_no_conflict(ws):
    assert find_conflicts(None, "cat", ws.vocab) == []
    assert find_conflicts("cat", None, ws.vocab) == []
    assert ws.diagnose(Query(exclude="cat")) == []


# ----------------------------------------------------------------- cache identity


def test_the_exclude_step_carries_the_require_value(ws):
    """Asserted on the step itself, not inferred from cost order.

    Correctness used to rest on require (cost 200) always preceding exclude (210) in a
    prefix. The dependency is now part of the exclude step's own identity.
    """

    def exclude_step(**criteria):
        return next(s for s in Query(**criteria).steps() if s.name == "exclude")

    a = exclude_step(require="cat", exclude="dog")
    b = exclude_step(require="solo", exclude="dog")
    assert a != b
    assert hash(a) != hash(b)
    assert not a.subsumes(b)
    assert exclude_step(require="cat", exclude="dog") == a

    others = [
        s for s in Query(require="cat", exclude="dog", min_score=1).steps() if s.name != "exclude"
    ]
    assert all(step.dep_key == () for step in others)


def test_count_and_collect_agree_on_a_conflict(ws):
    query = Query(require="cat, solo | dog", exclude="cat")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", BooruLabWarning)
        assert ws.count(query) == len(ws.collect(query))


def test_a_conflicting_query_does_not_disturb_the_cache_for_others(ws):
    truth = ids(ws, require="cat, solo", exclude="dog")
    ids(ws, require="cat, solo", exclude="cat")  # warm the cache with the conflict
    assert ids(ws, require="cat, solo", exclude="dog") == truth


# -------------------------------------------------------------------- reporting


def test_diagnose_returns_structured_data_for_a_ui(ws):
    found = ws.diagnose(Query(require="cat, solo", exclude="cat"))
    assert len(found) == 1
    item = found[0]
    assert isinstance(item, Diagnostic)
    assert item.kind == "tag_conflict"
    assert item.field_path == ("exclude",)
    assert item.detail["exclude_group"] == ["cat"]
    assert item.detail["require_group"] == ["cat", "solo"]
    json.dumps(item.as_dict())  # a UI can ship it anywhere


def test_the_warning_points_at_the_callers_line(ws):
    with pytest.warns(TagConflictWarning) as record:
        ws.count(Query(require="cat, solo", exclude="cat"))
    assert record[0].filename == __file__


def test_warnings_can_be_silenced_by_kind(ws):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        warnings.simplefilter("ignore", TagConflictWarning)
        ws.count(Query(require="cat, solo", exclude="cat"))  # must not raise


def test_the_cli_prints_the_warning_once_and_ships_it_in_json(ws, capsys):
    from boorulab.__main__ import main

    root = str(ws.paths.root)
    assert (
        main(["query", "--root", root, "--require", "cat, solo", "--exclude", "cat", "--count"])
        == 0
    )
    err = capsys.readouterr().err
    assert err.count("require wins") == 1

    assert (
        main(
            [
                "query",
                "--root",
                root,
                "--require",
                "cat, solo",
                "--exclude",
                "cat",
                "--count",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["diagnostics"][0]["kind"] == "tag_conflict"
