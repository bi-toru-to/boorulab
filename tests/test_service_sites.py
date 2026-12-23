"""The app's side of saving a several-site grid: the service's save, plan and collection
ops, and the model tools, on the three partly overlapping sites of
``tests.fixtures.OVERLAP_POSTS`` against a local CDN. The runner is tested in
``tests/test_runner_sites.py``; this is what the Save dialog, Add to collection and a
language model send it. Sample data is SFW.
"""

from __future__ import annotations

import json
import time

import pytest

from boorulab.db import build_database
from boorulab.service import Service, ServiceError

from . import fixtures
from .fake_cdn import CdnServer, FakeCdn
from .fixtures import overlap_body, overlap_md5

SITES = ("one", "two", "three")


@pytest.fixture(scope="module")
def roots(tmp_path_factory):
    """ "two" is e621's format under a site of its own, so it can have aliases of its own."""
    from boorulab.sites import E621, SITES as REGISTERED, register_site

    register_site(E621.replace(name="overlaptwo", title="Overlap two"), replace=True)
    out = {}
    for name in SITES:
        root = tmp_path_factory.mktemp(f"svc_sites_{name}")
        fixtures.write_overlap_exports(root / "samples", name)
        build_database(root, site="overlaptwo" if name == "two" else "e621")
        out[name] = root
    yield out
    REGISTERED.discard("overlaptwo")


@pytest.fixture(scope="module")
def live():
    cdn = FakeCdn()
    for letter in "ABCDEFGH":
        cdn.add(f"{overlap_md5(letter)}.png", overlap_body(letter))
    with CdnServer(cdn) as server:
        yield server


@pytest.fixture
def svc(roots, tmp_path):
    service = Service(dict(roots), config_dir=tmp_path / "config")
    yield service
    service.close()


def save_args(live, dest, **more):
    return {
        "db": "one",
        "query": {},
        "dest": str(dest),
        "filename": "{id}",
        "download": {"cdn": {"base_url": live.base_url}, "backoff_base": 0.01, "backoff_max": 0.05},
        **more,
    }


def finished(svc, job):
    for _ in range(500):
        state = svc.jobs.get(job["id"])
        if state.state not in ("queued", "running"):
            return state
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def test_the_plan_says_each_sites_share_and_previews_name_their_site(svc, live, tmp_path):
    plan = svc.call("save_plan", save_args(live, tmp_path / "out", dbs=["two", "three"]))
    batch = plan["batches"][0]
    assert (plan["posts"], batch["sites"]) == (8, {"one": 5, "two": 2, "three": 1})
    # The grid's first three: H (three, post 3), G (two, post 4), F (two, post 3).
    assert [(p["db"], p["id"]) for p in plan["previews"]] == [("three", 3), ("two", 4), ("two", 3)]
    assert not (tmp_path / "out").exists()
    one = svc.call("save_plan", save_args(live, tmp_path / "out"))
    assert one["posts"] == 5 and "sites" not in one["batches"][0]


def test_the_pictures_picked_are_saved_alone_each_from_the_site_the_grid_shows(svc, live, tmp_path):
    """Named by site and id: post 3 is another picture on each site. "two" reads 'wet'
    as forest and so has D, which "one" holds too but did not find."""
    aliases = {"e621": {"wet": "river"}, "overlaptwo": {"wet": "forest"}}
    svc.call("settings_update", {"patch": {"search_aliases": aliases}})
    search = {"query": {"require": "river", "top_n": 5}, "text": "wet limit:5", "dbs": ["two"]}
    picked = {"only_posts": ["one:3", "two:1"]}
    args = {**save_args(live, tmp_path / "out"), **search, **picked}
    plan = svc.call("save_plan", args)
    assert (plan["posts"], plan["batches"][0]["sites"]) == (2, {"one": 1, "two": 1})
    assert {(p["db"], p["id"]) for p in plan["previews"]} == {("one", 3), ("two", 1)}
    assert finished(svc, svc.call("save", args)).state == "done"
    saved = sorted(f.name for f in (tmp_path / "out").glob("*.png"))
    assert saved == ["1.png", "3.png"]


@pytest.mark.parametrize(
    ("search", "picked", "sites"),
    [
        # Each site's own first two: D and E are posts 1 and 2 of "two", and further down
        # "one", which must not give them in its own words.
        (
            {"query": {"sort_by": "id_asc", "top_n": 2}, "shape_across": False},
            ["two:1", "two:2"],
            {"one": 0, "two": 2},
        ),
        # Ids are asked of the first site alone, so "only on it" is each of them: D too,
        # which "two" also holds.
        (
            {"query": {"only_ids": ["1", "2", "4"]}, "combine": "only"},
            ["one:4"],
            {"one": 1, "two": 0},
        ),
        # The preferred site's post of D would be the other one's.
        (
            {"query": {"only_ids": ["1", "2", "4"]}, "prefer": "score"},
            ["one:1", "one:4"],
            {"one": 2, "two": 0},
        ),
    ],
)
def test_a_picked_post_is_saved_from_the_site_it_is_shown_from(
    svc, live, tmp_path, search, picked, sites
):
    """Not from another that holds the picture and did not show it."""
    shown = svc.call("multi_page", {"db": "one", "dbs": ["two"], **search})["posts"]
    assert {f"{p['db']}:{p['id']}" for p in shown} > set(picked)
    args = {**save_args(live, tmp_path / "out"), **search, "dbs": ["two"], "only_posts": picked}
    plan = svc.call("save_plan", args)
    assert (plan["posts"], plan["batches"][0]["sites"]) == (len(picked), sites)
    assert sorted(f"{p['db']}:{p['id']}" for p in plan["previews"]) == picked
    assert finished(svc, svc.call("save", args)).state == "done"
    saved = sorted(f.name for f in (tmp_path / "out").glob("*.png"))
    assert saved == [f"{name.split(':')[1]}.png" for name in picked]


@pytest.mark.parametrize("entry", [overlap_md5("C"), "3", "three:3", "two:", "two:x"])
def test_a_picked_post_of_several_sites_must_name_one_of_them(svc, live, tmp_path, entry):
    args = save_args(live, tmp_path / "out", dbs=["two"], only_posts=["one:3", entry])
    with pytest.raises(ServiceError, match="not a post of the databases searched") as caught:
        svc.call("save_plan", args)
    assert caught.value.payload["field_path"] == ["only_posts", 1]


def test_the_grid_and_the_save_take_each_picture_from_the_post_preferred(svc, live, tmp_path):
    grid = svc.call(
        "multi_page", {"db": "one", "dbs": ["two", "three"], "query": {}, "prefer": "score"}
    )
    shown = sorted((p["db"], p["id"]) for p in grid["posts"])
    plan = svc.call(
        "save_plan", save_args(live, tmp_path / "out", dbs=["two", "three"], prefer="score")
    )
    assert plan["batches"][0]["sites"] == {"one": 3, "two": 3, "three": 2}
    assert sum(1 for db, _ in shown if db == "two") == 3
    # The collection batch keeps it.
    svc.call("profile_new", {"db": "one", "template": "empty", "name": "kept"})
    svc.call(
        "profile_add_batch",
        {
            "db": "one",
            "profile": "kept",
            "batch": "grid",
            "query": {},
            "dbs": ["two"],
            "prefer": "score",
        },
    )
    stored = svc.call("profile", {"db": "one", "name": "kept"})["profile"]
    assert stored["batches"]["grid"]["prefer"] == "score"
    # The app's menu lists the rules, "order" first.
    names = [r["name"] for r in svc.call("catalog", {"db": "one"})["prefer"]]
    assert names[:4] == ["order", "most_tags", "score", "favourites"]


def test_the_grid_counts_and_saves_by_a_combine_rule(svc, live, tmp_path):
    args = {"db": "one", "dbs": ["two", "three"], "query": {}, "combine": "at_least:2"}
    assert svc.call("multi_counts", args)["combined"] == 3
    assert len(svc.call("multi_page", args)["posts"]) == 3
    plan = svc.call(
        "save_plan", save_args(live, tmp_path / "out", dbs=["two", "three"], combine="at_least:2")
    )
    assert plan["posts"] == 3
    rules = svc.call("catalog", {"db": "one"})["combine"]
    assert [r["name"] for r in rules][:4] == ["any", "every", "only", "at_least"]
    assert next(r for r in rules if r["name"] == "at_least")["takes"] == "count"


def test_a_save_takes_one_sites_own_tag_options(svc, live, tmp_path):
    dest = tmp_path / "out"
    args = save_args(
        live,
        dest,
        dbs=["two", "three"],
        tag_files=True,
        tag_options={"other_sites": True, "write_tag_counts": False},
        tag_options_by_site={"two": {"remove_tags": ["lake"]}, "elsewhere": {"x": 1}},
    )
    # The preview shows each site's own.
    only_two = {**args, "dbs": ["two"], "prefer": "order", "query": {}, "tag_options": {}}
    shown = svc.call("save_plan", {**only_two, "tag_options_by_site": {}})["previews"]
    assert "one" in {p["db"] for p in shown if "lake" in p["tags"]}
    without = svc.call(
        "save_plan", {**only_two, "tag_options_by_site": {"one": {"remove_tags": ["lake"]}}}
    )["previews"]
    assert not [p for p in without if p["db"] == "one" and "lake" in p["tags"]]
    off = {**only_two, "tag_options_by_site": {"one": {"enabled": False}}}
    assert {p["tags"] for p in svc.call("save_plan", off)["previews"] if p["db"] == "one"} == {None}
    done = finished(svc, svc.call("save", args))
    assert done.state == "done", done.error
    assert "lake" in (dest / "5.txt").read_text(encoding="utf-8")
    assert "lake" not in (dest / "5.two.txt").read_text(encoding="utf-8")
    # A mistake in one site's options is named for the form.
    wrong = save_args(
        live,
        dest,
        dbs=["two"],
        tag_files=True,
        tag_options_by_site={"two": {"categories": ["nope"]}},
    )
    with pytest.raises(ServiceError) as found:
        svc.call("save_plan", wrong)
    assert tuple(found.value.payload["field_path"])[:2] == ("tag_options_by_site", "two")
    wrong["tag_options_by_site"] = {"two": {"escape": "sideways"}}
    with pytest.raises(ServiceError) as found:
        svc.call("save_plan", wrong)
    assert tuple(found.value.payload["field_path"]) == ("tag_options_by_site",)


def test_several_sites_are_shaped_together_unless_told_otherwise(svc, live, tmp_path):
    """One a year, of three sites: one in all, as the words say. Each site's own (three
    in all) is what ``shape_across=False`` asks for -- in the grid, the count, a save
    and a batch added to a collection. A collection file's own default stays per site,
    so the app writes the choice into each batch it adds."""
    shape = {"shape": [{"op": "limit_per", "group": "year", "n": 1}]}
    args = {"db": "one", "dbs": ["two", "three"], "query": shape}
    assert svc.call("multi_counts", args)["combined"] == 1
    assert len(svc.call("multi_page", args)["posts"]) == 1
    apart = {**args, "shape_across": False}
    assert svc.call("multi_counts", apart)["combined"] == 3
    assert len(svc.call("multi_page", apart)["posts"]) == 3
    saving = {**save_args(live, tmp_path / "out", dbs=["two", "three"]), "query": shape}
    assert svc.call("save_plan", saving)["posts"] == 1
    assert svc.call("save_plan", {**saving, "shape_across": False})["posts"] == 3

    from boorulab.options.profile import Batch

    assert Batch().shape_across is False  # a file written before means what it meant
    svc.call("profile_new", {"db": "one", "name": "yearly", "template": "empty"})
    for batch, extra in (("together", {}), ("apart", {"shape_across": False})):
        svc.call(
            "profile_add_batch",
            {"db": "one", "profile": "yearly", "batch": batch, **args, **extra},
        )
    written = svc.call("profile", {"db": "one", "name": "yearly"})["profile"]["batches"]
    assert written["together"]["shape_across"] is True
    assert not written["apart"].get("shape_across")


def test_the_grid_and_the_save_can_shape_every_site_together(svc, live, tmp_path):
    shape = {"shape": [{"op": "limit_per", "group": "year", "n": 1}]}
    args = {"db": "one", "dbs": ["two", "three"], "query": shape, "shape_across": True}
    assert svc.call("multi_counts", args)["combined"] == 1
    assert [p["id"] for p in svc.call("multi_page", args)["posts"]] == [3]
    plan = svc.call(
        "save_plan",
        {
            **save_args(live, tmp_path / "out", dbs=["two", "three"], shape_across=True),
            "query": shape,
        },
    )
    assert plan["posts"] == 1 and plan["batches"][0]["sites"] == {"one": 0, "two": 0, "three": 1}


def test_the_save_holds_what_the_grid_shows(svc, live, tmp_path):
    dest = tmp_path / "out"
    job = svc.call("save", save_args(live, dest, dbs=["two", "three"], tag_files=True))
    done = finished(svc, job)
    assert done.state == "done", done.error
    parts = done.result["batches"][0]["parts"]
    assert {db: p["selected"] for db, p in parts.items()} == {"one": 5, "two": 2, "three": 1}
    assert len(list(dest.glob("*.png"))) == 8 and len(list(dest.glob("*.txt"))) == 8
    again = svc.call("save_plan", save_args(live, dest, dbs=["three", "two"]))
    assert (again["posts"], again["batches"][0]["already_obtained"]) == (0, 8)


def test_each_site_reads_the_search_text_its_own_way(svc, live, tmp_path):
    """'wet' is river on "one" and forest on "two": the grid asks each its own meaning,
    and so does the save. Read "one"'s way, "two" would give only F."""
    svc.call(
        "settings_update",
        {"patch": {"search_aliases": {"e621": {"wet": "river"}, "overlaptwo": {"wet": "forest"}}}},
    )
    query = svc.call("parse", {"db": "one", "text": "wet"})["query"]
    assert query == {"require": "river"}
    base = {**save_args(live, tmp_path / "o"), "query": query, "dbs": ["two"]}
    # "one" has A, C and E by river; "two" has D, E and G by forest: D and G are its own.
    assert svc.call("save_plan", {**base, "text": "wet"})["batches"][0]["sites"] == {
        "one": 3,
        "two": 2,
    }
    assert svc.call("save_plan", base)["batches"][0]["sites"] == {"one": 3, "two": 1}


def test_add_to_collection_keeps_the_sites_and_runs_them(svc, live, tmp_path):
    svc.call("profile_new", {"db": "one", "template": "empty", "name": "grid"})
    svc.call(
        "profile_add_batch",
        {
            "db": "one",
            "profile": "grid",
            "batch": "all",
            "query": {},
            "dbs": ["three", "two"],
            "combine": "any",
        },
    )
    stored = svc.call("profile", {"db": "one", "name": "grid"})["profile"]
    assert stored["batches"]["all"]["sites"] == ["three", "two"]
    path = svc.root("one") / "profiles" / "grid.json"
    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == 1
    plan = svc.call("profile_plan", {"db": "one", "name": "grid"})
    assert plan["batches"][0]["sites"] == {"one": 5, "three": 2, "two": 1}


def test_the_model_tools_save_from_several_sites(svc, live, tmp_path):
    from boorulab.service.agent import ToolContext, run_tool

    ctx = ToolContext(save_roots=(str(tmp_path),))
    args = {"db": "one", "search": "", "folder": str(tmp_path / "m"), "also": ["two", "three"]}
    plan = run_tool(svc, "plan_save", args, ctx)
    assert plan["posts"] == 8 and plan["from_each_site"] == {"one": 5, "two": 2, "three": 1}
    changed = run_tool(svc, "plan_save", {**args, "also": ["three", "two"]}, ctx)
    assert changed["confirmation"] != plan["confirmation"]
