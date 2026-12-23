"""The service layer: operations by name, JSON in and out, on the fixture database.

What every front end -- the web app now, ComfyUI and MCP later -- relies on: inputs
validated with field paths, errors as plain data, plain JSON results, saved searches
and collections kept beside the database, jobs with progress and a cancel token, and
memory-bounded statistics.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from boorulab.db import build_database
from boorulab.service import OPERATIONS, Service, ServiceError

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("svc")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture()
def svc(root, tmp_path):
    service = Service({"main": root}, config_dir=tmp_path / "config")
    yield service
    service.close()


def test_every_operation_is_described_and_json_schemad():
    for op in OPERATIONS:
        assert op.help, f"{op.name} has no help"
        schema = op.input.model_json_schema()
        assert schema["type"] == "object"


def test_info_lists_databases_operations_and_extensions(svc):
    info = svc.call("info")
    assert info["default_db"] == "main"
    assert {"parse", "count", "page", "save"} <= {o["name"] for o in info["operations"]}
    json.dumps(info)


def test_catalog_comes_from_the_registries(svc):
    from boorulab.registry import POST, REGISTRY

    catalog = svc.call("catalog")
    names = {f["name"] for f in catalog["filters"]}
    assert names == set(REGISTRY.names(POST))
    assert all(f["help"] for f in catalog["filters"]), "a filter would have an empty tooltip"
    ratings = next(f for f in catalog["filters"] if f["name"] == "ratings")
    assert ratings["choices"] == ["safe", "questionable", "explicit"]
    assert {g["key"] for g in catalog["groups"]} >= {f["group"] for f in catalog["filters"]}
    assert catalog["site"]["name"] == "e621" and catalog["total"] > 0


def test_parse_count_page_post(svc):
    parsed = svc.call("parse", {"text": "cat -dog order:id"})
    assert parsed["ok"] and parsed["query"] == {
        "require": "cat",
        "exclude": "dog",
        "sort_by": "id_asc",
    }
    counted = svc.call("count", {"query": parsed["query"]})
    page = svc.call("page", {"query": parsed["query"], "limit": 2})
    assert counted["count"] == page["total"] >= 1
    ids = [p["id"] for p in page["posts"]]
    assert ids == sorted(ids)
    post = svc.call("post", {"id": ids[0]})
    assert post["id"] == ids[0]
    assert any("cat" in group["tags"] for group in post["tags"])
    assert isinstance(post["source"], list)  # a list column, not its text
    json.dumps(post)


def test_a_page_says_each_ratings_letter_and_meaning(svc):
    """The thumbnail labels colour a rating by what it means: the fixture site calls
    general safe, and its safe posts say so."""
    posts = svc.call("page", {"query": {}, "limit": 50})["posts"]
    by_rating = {p["rating"]: (p["rating_code"], p["rating_level"]) for p in posts}
    assert by_rating["safe"] == ("s", "general")
    assert set(by_rating) <= {"safe", "questionable", "explicit"}
    for name, (code, level) in by_rating.items():
        assert code == name[0] and level in {"general", "questionable", "explicit"}


def test_thumbnail_labels_are_settings(svc):
    settings = svc.call("settings")["settings"]
    assert settings["tile_labels"] == ["score", "media"]
    assert settings["tile_label_icons"] is settings["tile_label_colors"] is True
    svc.call(
        "settings_update", {"patch": {"tile_labels": ["id", "rating"], "tile_label_colors": False}}
    )
    settings = svc.call("settings")["settings"]
    assert settings["tile_labels"] == ["id", "rating"] and not settings["tile_label_colors"]


def test_explain_tags_related_stats_agree(svc):
    query = {"require": "solo"}
    count = svc.call("count", {"query": query})["count"]
    steps = svc.call("explain", {"query": query})["steps"]
    assert steps[-1]["rows"] == count
    tags = svc.call("tags", {"query": query, "limit": 5})
    solo = next(t for t in tags["tags"] if t["name"] == "solo")
    assert solo["share"] == 1.0 and solo["estimate"] == count
    stats = svc.call("stats", {"query": query})
    assert stats["posts"] == count == sum(r["count"] for r in stats["ratings"])
    assert sum(r["count"] for r in stats["score"]) == count
    assert svc.call("related", {"query": query})["tags"] is not None


def test_the_tags_of_a_first_n_count_its_posts_only(svc):
    best = {"sort_by": "score_desc", "top_n": 2}
    tags = svc.call("tags", {"query": best})
    assert tags["posts"] == tags["sampled"] == 2 < svc.call("count", {"query": {}})["count"]
    assert all(t["count"] <= 2 and t["share"] <= 1 for t in tags["tags"])


def test_suggest_names_categories(svc):
    found = svc.call("suggest", {"needle": "artist"})
    assert {f["name"] for f in found} >= {"artist_alpha", "artist_beta"}
    assert all(f["category"] == "artist" for f in found)
    # By site rather than database: a database of that site, or nothing.
    assert svc.call("suggest", {"needle": "artist", "site": "e621"}) == found
    assert svc.call("suggest", {"needle": "artist", "site": "danbooru"}) == []


def test_errors_are_plain_data_with_field_paths(svc):
    with pytest.raises(ServiceError) as bad_value:
        svc.call("count", {"query": {"min_score": "lots"}})
    assert bad_value.value.status == 400
    assert bad_value.value.payload["errors"][0]["field_path"] == ["min_score"]
    with pytest.raises(ServiceError) as unknown_tag:
        svc.call("count", {"query": {"require": "no_such_tag_here"}})
    assert unknown_tag.value.payload["field_path"] == ["require"]
    with pytest.raises(ServiceError) as missing:
        svc.call("no_such_operation")
    assert missing.value.status == 404
    with pytest.raises(ServiceError) as extra:
        svc.call("count", {"query": {}, "surprise": 1})
    assert extra.value.status == 400


def test_saved_searches_round_trip(svc, root):
    svc.call(
        "search_save",
        {"name": "cats", "text": "cat rating:s", "query": {"require": "cat", "ratings": ["s"]}},
    )
    saved = svc.call("searches")
    assert [s["name"] for s in saved] == ["cats"]
    assert saved[0]["query"] == {"require": "cat", "ratings": ["s"]}
    assert (root / "searches.json").read_text(encoding="utf-8").endswith("\n")
    assert svc.call("search_delete", {"name": "cats"}) == {"deleted": True}
    assert svc.call("searches") == []


def test_collections_from_a_template_with_a_batch_and_a_plan(svc, root):
    svc.call("profile_new", {"template": "starter", "name": "mine"})
    svc.call("profile_add_batch", {"profile": "mine", "batch": "cats", "query": {"require": "cat"}})
    listed = svc.call("profiles")
    entry = next(p for p in listed["profiles"] if p["name"] == "mine")
    assert "cats" in entry["batches"]
    shown = svc.call("profile", {"name": "mine"})
    assert "cat" in shown["texts"]["cats"]
    plan = svc.call("profile_plan", {"name": "mine", "only": ["cats"]})
    assert [b["name"] for b in plan["batches"]] == ["cats"]
    with pytest.raises(ServiceError):
        svc.call("profile_new", {"template": "starter", "name": "../escape"})


def test_save_plan_writes_nothing(svc, root, tmp_path):
    dest = tmp_path / "out"
    plan = svc.call(
        "save_plan",
        {"query": {"require": "cat"}, "dest": str(dest), "subdir": "{rating}", "tag_files": True},
    )
    assert plan["posts"] >= 1 and plan["output_dir"] == str(dest)
    assert [s["name"] for s in plan["stages"]] == ["download", "tag_files"]
    assert len(plan["examples"]) == min(plan["posts"], 5)
    assert not dest.exists()


def test_a_job_reports_progress_and_can_be_cancelled(svc, root, tmp_path):
    import polars as pl

    from boorulab import Query
    from boorulab.options import CdnLayout, DownloadOptions, Profile

    from .fake_cdn import CdnServer, FakeCdn

    ws = svc.workspace()
    cdn = FakeCdn()
    frame = ws.collect(Query()).df.filter(pl.col("file_size") < 1_000_000)
    for row in frame.select("md5", "file_ext", "file_size").iter_rows(named=True):
        cdn.add(f"{row['md5']}.{row['file_ext']}", b"x" * row["file_size"])
    messages = []
    svc.jobs.listen(messages.append)
    with CdnServer(cdn) as server:
        profile = Profile(
            name="p",
            output_dir=str(tmp_path / "saved"),
            query={"require": "cat"},
            download=DownloadOptions(verify_md5=False, cdn=CdnLayout(base_url=server.base_url)),
        )
        (root / "profiles").mkdir(exist_ok=True)
        (root / "profiles" / "p.json").write_text(profile.model_dump_json(), encoding="utf-8")
        job = svc.call("profile_run", {"name": "p"})
        assert job["state"] in ("queued", "running")
        for _ in range(200):
            state = svc.call("jobs")[0]["state"]
            if state not in ("queued", "running"):
                break
            time.sleep(0.05)
    assert state in ("done", "failed")
    kinds = {m["type"] for m in messages}
    assert {"job", "event"} <= kinds
    assert any(m["type"] == "event" and m["event"]["kind"] == "StageStarted" for m in messages)
    # The whole run's share, never going back, ending whole.
    shares = [
        m["progress"]["fraction"]
        for m in messages
        if m["type"] == "event" and m["progress"] and m["progress"]["overall"]
    ]
    assert shares == sorted(shares) and shares[-1] == 1.0
    assert svc.call("job", {"id": job["id"]})["progress"]["fraction"] == 1.0


def test_a_collection_stopped_and_run_again_finishes_what_had_landed(svc, root, tmp_path):
    """Stop in the Jobs panel, then Run again, with the collection leaving out what its
    folder holds: the files that had landed still get their tag files."""
    import polars as pl

    from boorulab import Query
    from boorulab.options import CdnLayout, DownloadOptions, HistoryOptions, Profile

    from .fake_cdn import CdnServer, FakeCdn

    ws = svc.workspace()
    cdn = FakeCdn()
    frame = ws.collect(Query(require="cat")).df.filter(pl.col("file_size") < 1_000_000)
    for row in frame.select("md5", "file_ext", "file_size").iter_rows(named=True):
        cdn.add(f"{row['md5']}.{row['file_ext']}", b"x" * row["file_size"])
    out = tmp_path / "saved"

    def stop_on_the_first_file(message):
        event = message.get("event") or {}
        if event.get("kind") == "Progress" and event.get("stage") == "download":
            for job in svc.jobs.list():
                svc.jobs.cancel(job.id)

    def run_to_its_end():
        svc.call("profile_run", {"name": "stopped"})
        for _ in range(400):
            state = svc.call("jobs")[0]["state"]
            if state not in ("queued", "running"):
                return state
            time.sleep(0.05)
        raise AssertionError("the run did not end")

    with CdnServer(cdn) as server:
        profile = Profile(
            name="stopped",
            output_dir=str(out),
            query={"require": "cat"},
            stages=("download", "tag_files"),
            history=HistoryOptions(skip_obtained=True),
            download=DownloadOptions(
                verify_md5=False, cdn=CdnLayout(base_url=server.base_url), concurrency=1
            ),
        )
        (root / "profiles").mkdir(exist_ok=True)
        (root / "profiles" / "stopped.json").write_text(profile.model_dump_json(), encoding="utf-8")
        stop = svc.jobs.listen(stop_on_the_first_file)
        assert run_to_its_end() == "cancelled"
        stop()
        folder = out / "stopped"  # one batch, named after the collection
        landed = [p for p in folder.iterdir() if p.suffix != ".txt"]
        assert 0 < len(landed) < frame.height and not list(folder.glob("*.txt"))
        before = sum(server.requests.values())
        assert run_to_its_end() == "done"
        assert sum(server.requests.values()) - before == frame.height - len(landed)
    pictures = [p for p in folder.iterdir() if p.suffix != ".txt"]
    assert len(pictures) == frame.height
    assert all(p.with_suffix(".txt").is_file() for p in pictures)


def test_a_collections_own_folder_is_in_the_database_folder(svc, root, tmp_path, monkeypatch):
    """A collection that names a folder in short (``downloads/<name>``, as a new one does)
    saves under the database's folder wherever the app was started; the plan, the run,
    the job's folder and "Open the folder" all say the same place."""
    import shutil

    import polars as pl

    from boorulab import Query
    from boorulab.options import CdnLayout, DownloadOptions, Profile
    from boorulab.service.ops import app as app_ops

    from .fake_cdn import CdnServer, FakeCdn

    elsewhere = tmp_path / "started_here"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    opened = []
    monkeypatch.setattr(app_ops, "reveal", lambda path: opened.append(Path(path)) or Path(path))

    ws = svc.workspace()
    cdn = FakeCdn()
    frame = ws.collect(Query(require="cat")).df.filter(pl.col("file_size") < 1_000_000)
    for row in frame.select("md5", "file_ext", "file_size").iter_rows(named=True):
        cdn.add(f"{row['md5']}.{row['file_ext']}", b"x" * row["file_size"])
    want = root / "downloads" / "anchored" / "anchored"  # one batch, named after it
    try:
        with CdnServer(cdn) as server:
            profile = Profile(
                name="anchored",
                output_dir="downloads/anchored",
                query={"require": "cat"},
                stages=("download",),
                download=DownloadOptions(verify_md5=False, cdn=CdnLayout(base_url=server.base_url)),
            )
            (root / "profiles").mkdir(exist_ok=True)
            (root / "profiles" / "anchored.json").write_text(
                profile.model_dump_json(), encoding="utf-8"
            )
            plan = svc.call("profile_plan", {"name": "anchored"})
            assert Path(plan["batches"][0]["dest"]) == want
            job = svc.call("profile_run", {"name": "anchored"})
            assert Path(job["folder"]) == want.parent
            for _ in range(400):
                if svc.call("job", {"id": job["id"]})["state"] not in ("queued", "running"):
                    break
                time.sleep(0.05)
        assert svc.call("job", {"id": job["id"]})["state"] == "done"
        assert len(list(want.iterdir())) == frame.height
        assert not list(elsewhere.iterdir())  # nothing where the app was started
        svc.call("reveal", {"profile": "anchored"})
        svc.call("reveal", {"profile": "anchored", "batch": "anchored"})
        svc.call("reveal", {"job": job["id"]})
        assert opened == [want.parent, want, want.parent]
    finally:
        shutil.rmtree(root / "downloads", ignore_errors=True)
        (root / "profiles" / "anchored.json").unlink(missing_ok=True)


def test_a_runs_progress_is_of_the_whole_and_says_the_time_left():
    from boorulab.service.jobs import JobProgress

    tracker = JobProgress()
    assert (
        tracker.feed(
            {
                "kind": "RunStarted",
                "batches": ["a", "b"],
                "stages": ["select", "download", "tag_files"],
            }
        )
        is None
    )
    # Each batch weighs 1 + 6 + 1: half of a's download is 3 of 16.
    now = tracker.feed(
        {
            "kind": "Progress",
            "stage": "download",
            "batch": "a",
            "done": 50,
            "total": 100,
            "unit": "files",
        }
    )
    assert (now["overall"], now["fraction"], now["stage"], now["done"]) == (
        True,
        0.1875,
        "download",
        50,
    )
    assert now["eta"] is None  # too soon to say
    tracker.feed({"kind": "StageFinished", "stage": "select", "batch": "a", "elapsed": 1.0})
    tracker.started -= 10  # ten seconds in
    now = tracker.feed(
        {"kind": "Progress", "stage": "download", "batch": "a", "done": 10, "total": 100}
    )
    assert now["fraction"] == 0.25 and now["eta"] == 30  # a count going back does not
    # A job with no plan says its step's own share.
    alone = JobProgress()
    step = alone.feed(
        {"kind": "Progress", "stage": "fetch posts' tags and details", "done": 30, "total": 120}
    )
    assert (step["overall"], step["fraction"], step["eta"]) == (False, 0.25, None)


def test_settings_persist_and_reject_bad_values(svc):
    assert svc.call("settings")["settings"]["theme"] == "system"
    svc.call("settings_update", {"patch": {"theme": "dark", "layout": "save"}})
    assert svc.call("settings")["settings"]["layout"] == "save"
    with pytest.raises(ServiceError):
        svc.call("settings_update", {"patch": {"page_size": 0}})


def test_themes_include_the_built_in_ones_and_the_users(svc):
    (svc.themes_dir()).mkdir(parents=True)
    (svc.themes_dir() / "sunset.css").write_text("/* Theme: Sunset */\n:root{}", encoding="utf-8")
    themes = {t["name"]: t for t in svc.call("themes")}
    assert {"system", "light", "dark", "contrast"} <= set(themes)
    assert themes["user-sunset"]["label"] == "Sunset"


def test_a_themes_name_ends_with_its_comment(svc):
    """The CSS may follow the comment on one line; a comment may run over several."""
    svc.themes_dir().mkdir(parents=True)
    for name, css in {
        "one-line": "/* Theme: Dawn */ :root { --r-s: 0; } /* the end */",
        "longer": "/* Theme: Tide\n *\n * Blue. */\n:root{}",
        "nameless": "/* Theme: */ :root{}",
    }.items():
        (svc.themes_dir() / f"{name}.css").write_text(css, encoding="utf-8")
    labels = {t["name"]: t["label"] for t in svc.call("themes")}
    assert labels["user-one-line"] == "Dawn"
    assert labels["user-longer"] == "Tide"
    assert labels["user-nameless"] == "nameless"


def test_the_plain_themes_come_first_and_the_users_last(svc):
    svc.themes_dir().mkdir(parents=True)
    (svc.themes_dir() / "aaa.css").write_text("/* Theme: Aaa */\n:root{}", encoding="utf-8")
    themes = [t for t in svc.call("themes") if t["href"]]
    ranked = sorted(themes, key=lambda t: (t["order"], t["name"]))
    assert [t["name"] for t in ranked[:3]] == ["light", "dark", "contrast"]
    assert ranked[-1]["name"] == "user-aaa"


def test_a_users_theme_never_shares_a_name_in_the_list(svc):
    svc.themes_dir().mkdir(parents=True)
    (svc.themes_dir() / "light.css").write_text(":root{}", encoding="utf-8")
    (svc.themes_dir() / "dusk.css").write_text("/* Theme: Dusk */\n:root{}", encoding="utf-8")
    (svc.themes_dir() / "dusk-2.css").write_text("/* Theme: Dusk */\n:root{}", encoding="utf-8")
    labels = [t["label"] for t in svc.call("themes")]
    assert len(labels) == len({label.casefold() for label in labels}), labels
    assert "Light (light.css)" in labels and "Dusk" in labels


def test_light_operations_are_marked(svc):
    assert svc.is_light("parse") and svc.is_light("settings")
    assert not svc.is_light("count") and not svc.is_light("page")
    assert svc.is_light("save")  # a job only starts when called


def test_plan_bytes_do_not_wrap_at_four_gigabytes(tmp_path):
    """file_size is UInt32; summing it as UInt32 wrapped 14.5 GB to 1.65 GB."""
    from boorulab.options import Profile
    from boorulab.workspace import Workspace

    rows = [
        fixtures._post(
            id=i,
            created_at="2024-01-01 00:00:00",
            md5=f"{i:032x}",
            source="",
            rating="s",
            width="10",
            height="10",
            tags="cat",
            fav="1",
            ext="png",
            size="3000000000",
            description="",
        )
        for i in (1, 2)
    ]
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "posts.csv").write_text(
        fixtures.POSTS_HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8"
    )
    fixtures.write_tags_csv(samples / "tags.csv")
    build_database(tmp_path)
    plan = Workspace(tmp_path).load_db().plan(Profile(name="big", output_dir=str(tmp_path / "o")))
    assert plan.bytes == 6_000_000_000


def test_threads_flag_reaches_polars():
    """--threads used to be read after the package had imported polars, so it never
    took effect: every command ran a thread per core."""
    code = (
        "import sys; sys.argv = ['-m', 'query', '--threads', '3']; import boorulab, "
        "polars; print(polars.thread_pool_size())"
    )
    env = {k: v for k, v in os.environ.items() if k != "POLARS_MAX_THREADS"}
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env
    )
    assert out.stdout.strip() == "3"


def test_an_empty_collection_adds_nothing_to_its_batches(svc):
    svc.call("profile_new", {"template": "empty", "name": "plain"})
    svc.call(
        "profile_add_batch", {"profile": "plain", "batch": "cats", "query": {"require": "cat"}}
    )
    svc.call(
        "profile_add_batch", {"profile": "plain", "batch": "dogs", "query": {"require": "dog"}}
    )
    shown = svc.call("profile", {"name": "plain"})
    assert shown["shared"] == "" and shown["texts"] == {"cats": "cat", "dogs": "dog"}
    svc.call("profile_remove_batch", {"profile": "plain", "batch": "dogs"})
    assert list(svc.call("profile", {"name": "plain"})["profile"]["batches"]) == ["cats"]
    with pytest.raises(ServiceError):
        svc.call("profile_remove_batch", {"profile": "plain", "batch": "dogs"})


def test_a_batchs_search_is_changed_and_the_rest_of_it_stays(svc):
    """ "Change the search…" on a batch: its folder and everything else it says stay."""
    svc.call("profile_new", {"template": "empty", "name": "edited"})
    svc.call(
        "profile_add_batch",
        {"profile": "edited", "batch": "cats", "query": {"require": "cat"}, "dest": "pets"},
    )
    svc.call(
        "profile_add_batch", {"profile": "edited", "batch": "dogs", "query": {"require": "dog"}}
    )
    svc.call("profile_set_query", {"profile": "edited", "query": {"min_score": 5}})
    before = svc.call("profile", {"name": "edited"})
    # What the dialog edits is the batch's own search, without what every batch shares.
    assert before["own"] == {"cats": "cat", "dogs": "dog"}
    assert before["texts"]["cats"] != before["own"]["cats"]

    svc.call(
        "profile_set_batch_query",
        {"profile": "edited", "batch": "cats", "query": {"require": "cat", "exclude": "dog"}},
    )
    after = svc.call("profile", {"name": "edited"})
    assert after["own"] == {"cats": "cat -dog", "dogs": "dog"}
    was, now = before["profile"]["batches"]["cats"], after["profile"]["batches"]["cats"]
    assert now["query"] == {"require": "cat", "exclude": "dog"}
    assert {k: v for k, v in now.items() if k != "query"} == {
        k: v for k, v in was.items() if k != "query"
    }
    assert now["dest"] == "pets"
    assert after["profile"]["batches"]["dogs"] == before["profile"]["batches"]["dogs"]
    assert after["shared"] == before["shared"]

    with pytest.raises(ServiceError):
        svc.call("profile_set_batch_query", {"profile": "edited", "batch": "birds", "query": {}})
    with pytest.raises(ServiceError):  # a query that is not one is refused, nothing written
        svc.call(
            "profile_set_batch_query",
            {"profile": "edited", "batch": "cats", "query": {"no_such_field": 1}},
        )
    assert svc.call("profile", {"name": "edited"})["own"]["cats"] == "cat -dog"


def test_a_new_collection_can_be_given_its_folder(svc, root, tmp_path):
    """The folder a new collection saves into: its template's, in the database's folder,
    unless one is given -- and the app says where that is in full."""
    listed = {t["name"]: t["folder"] for t in svc.call("profiles")["templates"]}
    assert Path(listed["empty"]) == root / "downloads" / "{name}"
    svc.call("profile_new", {"template": "empty", "name": "default-folder"})
    assert Path(svc.call("profile", {"name": "default-folder"})["folder"]) == (
        root / "downloads" / "default-folder"
    )
    # The file keeps it short, so the database's folder can be moved.
    assert svc.call("profile", {"name": "default-folder"})["profile"]["output_dir"] == (
        "downloads/default-folder"
    )

    elsewhere = tmp_path / "pictures" / "walks"
    svc.call(
        "profile_new", {"template": "empty", "name": "own-folder", "output_dir": str(elsewhere)}
    )
    shown = svc.call("profile", {"name": "own-folder"})
    assert Path(shown["folder"]) == elsewhere
    assert Path(shown["profile"]["output_dir"]) == elsewhere
    svc.call("profile_new", {"template": "empty", "name": "blank-folder", "output_dir": "  "})
    assert Path(svc.call("profile", {"name": "blank-folder"})["folder"]) == (
        root / "downloads" / "blank-folder"
    )


def test_a_shared_query_can_be_cleared(svc):
    svc.call("profile_new", {"template": "starter", "name": "example"})
    assert "score:>=100" in svc.call("profile", {"name": "example"})["shared"]
    svc.call("profile_set_query", {"profile": "example", "query": {}})
    assert svc.call("profile", {"name": "example"})["shared"] == ""


def test_a_filter_nobody_provides_is_explained(svc):
    with pytest.raises(ServiceError) as caught:
        svc.call("count", {"query": {"from_a_missing_extension": True}})
    message = caught.value.payload["errors"][0]["message"]
    assert "extension" in message and "Extra inputs" not in message


def test_a_post_offers_a_larger_picture_where_the_site_allows(svc):
    post = svc.call("post", {"id": svc.call("page", {"query": {}, "limit": 1})["posts"][0]["id"]})
    assert post["sample"] is None or post["sample"].startswith("http")


def test_a_collection_can_be_deleted_and_restored(svc, root):
    svc.call("profile_new", {"template": "empty", "name": "gone"})
    svc.call("profile_delete", {"name": "gone"})
    assert "gone" not in {p["name"] for p in svc.call("profiles")["profiles"]}
    assert (root / "profiles" / ".trash" / "gone.json").exists()
    svc.call("profile_restore", {"name": "gone"})
    assert "gone" in {p["name"] for p in svc.call("profiles")["profiles"]}
    with pytest.raises(ServiceError):
        svc.call("profile_restore", {"name": "gone"})


def test_batches_sharing_a_folder_are_planned_without_overlap(svc):
    svc.call("profile_new", {"template": "empty", "name": "shared"})
    svc.call(
        "profile_add_batch", {"profile": "shared", "batch": "solo", "query": {"require": "solo"}}
    )
    alone = svc.call("profile_plan", {"name": "shared"})["batches"][0]["posts"]
    svc.call(
        "profile_add_batch",
        {"profile": "shared", "batch": "cats", "query": {"require": "cat"}, "dest": "solo"},
    )
    both = svc.call("count", {"query": {"require": "cat, solo"}})["count"]
    cats = svc.call("count", {"query": {"require": "cat"}})["count"]
    plan = {b["name"]: b for b in svc.call("profile_plan", {"name": "shared"})["batches"]}
    assert plan["solo"]["posts"] == alone and plan["solo"]["shared"] == 0
    assert plan["cats"]["shared"] == both and plan["cats"]["posts"] == cats - both
    assert plan["cats"]["dest"] == plan["solo"]["dest"]
    svc.call("profile_set_batch_dest", {"profile": "shared", "batch": "cats", "dest": None})
    plan = {b["name"]: b for b in svc.call("profile_plan", {"name": "shared"})["batches"]}
    assert plan["cats"]["shared"] == 0 and plan["cats"]["posts"] == cats


@pytest.mark.parametrize(
    "case, dest",
    [
        ("up", "../escape"),
        ("deep", "a/../../escape"),
        ("drive", "C:/Windows/Temp/x"),
        ("root", "/tmp/x"),
    ],
)
def test_a_batch_cannot_be_given_a_folder_outside_its_collection(svc, case, dest):
    name = f"inside-{case}"
    path = Path(svc.call("profile_new", {"template": "empty", "name": name})["path"])
    svc.call("profile_add_batch", {"profile": name, "batch": "a", "query": {"require": "cat"}})
    before = path.read_bytes()
    with pytest.raises(ServiceError) as refused:
        svc.call("profile_set_batch_dest", {"profile": name, "batch": "a", "dest": dest})
    assert refused.value.payload["errors"][0]["field_path"] == ["dest"]
    assert "inside the collection's folder" in refused.value.payload["message"]
    # Nothing written: the collection still opens, plans and takes a folder inside.
    assert path.read_bytes() == before
    assert svc.call("profile_plan", {"name": name})["batches"][0]["name"] == "a"
    svc.call("profile_set_batch_dest", {"profile": name, "batch": "a", "dest": "pictures/a"})
    assert _batches(svc, name)["a"]["dest"] == "pictures/a"


def test_a_collection_is_written_only_as_it_can_be_read_back(svc):
    from pydantic import ValidationError

    from boorulab.options import Profile
    from boorulab.service.ops.collections import _write_profile

    # Any change made without the checks -- model_copy runs none -- by an operation to come.
    path = Path(svc.call("profile_new", {"template": "empty", "name": "guarded"})["path"])
    svc.call("profile_add_batch", {"profile": "guarded", "batch": "a", "query": {"require": "cat"}})
    before = path.read_bytes()
    profile = Profile.load(path)
    unchecked = profile.model_copy(
        update={"batches": {"a": profile.batches["a"].model_copy(update={"dest": "../out"})}}
    )
    with pytest.raises(ValidationError):
        _write_profile(svc, None, "guarded", unchecked)
    assert path.read_bytes() == before


def test_a_collection_that_cannot_be_read_says_why_plainly(svc):
    path = Path(svc.call("profile_new", {"template": "empty", "name": "hand-edited"})["path"])
    # Edited by hand, outside BooruLab.
    data = json.loads(path.read_text(encoding="utf-8"))
    data["batches"] = {"a": {"query": {"require": "cat"}, "dest": "../escape"}}
    path.write_text(json.dumps(data), encoding="utf-8")
    listed = {p["name"]: p for p in svc.call("profiles", {})["profiles"]}
    error = listed["hand-edited"]["error"]
    assert error.startswith("batches.a.dest: dest is a folder inside the collection's folder")
    assert "pydantic" not in error and "Value error" not in error


def test_a_batch_cannot_take_a_name_the_reports_use(svc):
    svc.call("profile_new", {"template": "empty", "name": "reports-named"})
    svc.call(
        "profile_add_batch",
        {"profile": "reports-named", "batch": "cats", "query": {"require": "cat"}},
    )
    for name in ("_reports", "_Reports", "run.json"):
        with pytest.raises(ServiceError) as refused:
            svc.call(
                "profile_add_batch",
                {"profile": "reports-named", "batch": name, "query": {"require": "dog"}},
            )
        assert refused.value.payload["field_path"] == ["batch"]
        assert "is a name the collection's reports use" in refused.value.payload["message"]
    # Renamed to one, either way: refused before its folder moves.
    folder = Path(svc.call("profile", {"name": "reports-named"})["folder"])
    (folder / "cats").mkdir(parents=True)
    (folder / "cats" / "1.jpg").write_bytes(b"picture")
    for name in ("_reports", "run.json"):
        for how in ("rename", "leave"):
            args = {"profile": "reports-named", "batch": "cats", "to": name, "folder": how}
            with pytest.raises(ServiceError) as refused:
                svc.call("profile_rename_batch", args)
            assert refused.value.payload["field_path"] == ["to"]
    assert (folder / "cats" / "1.jpg").exists() and not (folder / "_reports").exists()
    assert list(_batches(svc, "reports-named")) == ["cats"]


def test_a_batch_is_never_moved_among_the_reports(svc):
    path = Path(svc.call("profile_new", {"template": "empty", "name": "among"})["path"])
    svc.call(
        "profile_add_batch", {"profile": "among", "batch": "cats", "query": {"require": "cat"}}
    )
    before = path.read_bytes()
    with pytest.raises(ServiceError) as refused:
        svc.call(
            "profile_set_batch_dest", {"profile": "among", "batch": "cats", "dest": "_reports/cats"}
        )
    # A check of the whole collection: its message stands alone, naming the batch.
    assert refused.value.payload["message"].startswith(
        "batch 'cats' would save into the reports' folder '_reports'"
    )
    # Nor the reports moved onto a batch's folder.
    options = svc.call("profile_options", {"name": "among"})
    with pytest.raises(ServiceError, match="would save into the reports' folder"):
        svc.call(
            "profile_set_options",
            {"name": "among", "options": {**options, "reports": {"folder": "Cats"}}},
        )
    assert path.read_bytes() == before


def test_a_batch_folder_is_refused_a_name_no_folder_can_have(svc):
    path = Path(svc.call("profile_new", {"template": "empty", "name": "devices"})["path"])
    svc.call("profile_add_batch", {"profile": "devices", "batch": "a", "query": {"require": "cat"}})
    before = path.read_bytes()
    for dest in ("CON", "nul/x", ".. /odd"):
        with pytest.raises(ServiceError) as refused:
            svc.call("profile_set_batch_dest", {"profile": "devices", "batch": "a", "dest": dest})
        assert refused.value.payload["errors"][0]["field_path"] == ["dest"]
        assert "in dest cannot be a folder name" in refused.value.payload["message"]
    assert path.read_bytes() == before


def _batches(svc, name):
    return svc.call("profile", {"name": name})["profile"]["batches"]


def test_a_batch_is_renamed_in_its_place_with_its_search(svc):
    svc.call("profile_new", {"template": "empty", "name": "ordered"})
    for batch, tag in (("first", "solo"), ("second", "cat"), ("third", "forest")):
        svc.call(
            "profile_add_batch", {"profile": "ordered", "batch": batch, "query": {"require": tag}}
        )
    svc.call("profile_set_batch_dest", {"profile": "ordered", "batch": "third", "dest": "second"})
    done = svc.call(
        "profile_rename_batch", {"profile": "ordered", "batch": "second", "to": " cats "}
    )
    assert done["batch"] == "cats" and done["folder"] == "cats" and not done["folder_kept"]
    batches = _batches(svc, "ordered")
    assert list(batches) == ["first", "cats", "third"]
    assert batches["cats"]["query"]["require"] == "cat" and batches["cats"]["dest"] is None
    # The batch sharing its folder goes with it: nothing was saved there yet.
    assert batches["third"]["dest"] == "cats"


@pytest.mark.parametrize(
    ("to", "said"),
    [
        ("first", "already has a batch named 'first'"),
        ("FIRST", "already has a batch named 'first'"),
        ("second", "is its name already"),
        ("   ", "give the batch a name"),
        ("", "give the batch a name"),
        ("a/b", "cannot be a folder name"),
        ("..", "cannot be a folder name"),
        ("con", "cannot be a folder name"),
        ("what?", "cannot be a folder name"),
        ("elsewhere", "is the folder 'first' saves into"),
    ],
)
def test_a_batch_name_that_cannot_be_used_is_refused_and_nothing_changes(svc, to, said):
    if "refused" in {p["name"] for p in svc.call("profiles")["profiles"]}:
        svc.call("profile_delete", {"name": "refused"})  # the service is shared by the cases
    svc.call("profile_new", {"template": "empty", "name": "refused"})
    for batch, dest in (("first", "elsewhere"), ("second", None)):
        svc.call(
            "profile_add_batch",
            {"profile": "refused", "batch": batch, "query": {"require": "cat"}, "dest": dest},
        )
    before = _batches(svc, "refused")
    with pytest.raises(ServiceError) as refused:
        svc.call("profile_rename_batch", {"profile": "refused", "batch": "second", "to": to})
    assert said in refused.value.payload["message"]
    assert refused.value.payload["field_path"] == ["to"]
    assert _batches(svc, "refused") == before
    with pytest.raises(ServiceError, match="has no batch"):
        svc.call("profile_rename_batch", {"profile": "refused", "batch": "nope", "to": "x"})


def _collection_with_a_saved_batch(svc, name):
    """A collection whose batch ``old`` has a file in its folder and a record of it."""
    import polars as pl

    svc.call("profile_new", {"template": "empty", "name": name})
    svc.call("profile_add_batch", {"profile": name, "batch": "old", "query": {"require": "cat"}})
    svc.call("profile_add_batch", {"profile": name, "batch": "too", "query": {"require": "solo"}})
    svc.call("profile_set_batch_dest", {"profile": name, "batch": "too", "dest": "old"})
    folder = Path(svc.call("profile", {"name": name})["folder"])
    (folder / "old").mkdir(parents=True)
    (folder / "old" / "1.jpg").write_bytes(b"picture")
    ledger = svc.workspace(None).history(name)
    ledger.record(
        pl.DataFrame({"id": [1], "status": ["ok"]}), run=(folder / "old").as_posix(), status="ok"
    )
    return folder, ledger


def test_a_renamed_batchs_folder_goes_with_it_and_so_does_its_record(svc):
    folder, ledger = _collection_with_a_saved_batch(svc, "moved")
    done = svc.call("profile_rename_batch", {"profile": "moved", "batch": "old", "to": "new"})
    assert done["folder_moved"] and not done["folder_kept"] and done["folder"] == "new"
    assert (folder / "new" / "1.jpg").read_bytes() == b"picture" and not (folder / "old").exists()
    batches = _batches(svc, "moved")
    # Its own folder still, under the new name; the batch sharing it follows.
    assert batches["new"]["dest"] is None and batches["too"]["dest"] == "new"
    assert ledger.runs() == [(folder / "new").as_posix()]
    plan = svc.call("profile_plan", {"name": "moved"})["batches"][0]
    assert plan["name"] == "new" and Path(plan["dest"]) == folder / "new"
    # Renamed back, as Undo does: everything is where it was.
    back = svc.call("profile_rename_batch", {"profile": "moved", "batch": "new", "to": "old"})
    assert back["folder_moved"] and (folder / "old" / "1.jpg").exists()
    assert not (folder / "new").exists() and ledger.runs() == [(folder / "old").as_posix()]
    assert _batches(svc, "moved")["too"]["dest"] == "old"


def test_a_rename_whose_folder_cannot_take_the_name_is_refused_whole(svc, monkeypatch):
    """A batch renamed without its folder would keep saving under the old name, and no
    later rename would bring the two together."""
    folder, ledger = _collection_with_a_saved_batch(svc, "refusing")
    before = _batches(svc, "refusing")
    (folder / "new").mkdir()  # another folder has the name
    with pytest.raises(ServiceError) as refused:
        svc.call("profile_rename_batch", {"profile": "refusing", "batch": "old", "to": "new"})
    assert "there is a folder named 'new' already" in refused.value.payload["message"]
    assert refused.value.payload["field_path"] == ["to"]

    # The system refusing (a program has the folder open).
    def in_use(self, target):
        raise PermissionError("in use")

    args = {"profile": "refusing", "batch": "old", "to": "newer"}
    with monkeypatch.context() as patched:
        patched.setattr(Path, "rename", in_use)
        with pytest.raises(ServiceError) as refused:
            svc.call("profile_rename_batch", args)
    assert "could not be renamed" in refused.value.payload["message"]
    assert _batches(svc, "refusing") == before
    assert (folder / "old" / "1.jpg").exists() and ledger.runs() == [(folder / "old").as_posix()]
    # Free again, it goes through, folder and all.
    done = svc.call("profile_rename_batch", args)
    assert done["folder_moved"] and (folder / "newer" / "1.jpg").exists()


@contextmanager
def _saving(svc, *folders):
    """Jobs saving into ``folders`` meanwhile: the first runs, any more wait their turn."""
    hold = threading.Event()
    started = [
        svc.jobs.start("profile_run", "a run", lambda r, c: hold.wait(10), folder=str(folder))
        for folder in folders
    ]
    try:
        yield started
    finally:
        hold.set()
        until = time.monotonic() + 10
        while any(job.state in ("queued", "running") for job in started):
            assert time.monotonic() < until
            time.sleep(0.01)


@pytest.mark.parametrize("how", ["rename", "leave"])
@pytest.mark.parametrize("saving_into", ["", "old", "old/deeper"])
def test_a_batch_is_not_renamed_while_its_collection_is_saving(svc, how, saving_into):
    name = f"busy-{how}-{saving_into.replace('/', '-')}"
    folder, ledger = _collection_with_a_saved_batch(svc, name)
    # Not reached by the run yet: it has no folder to look at.
    svc.call("profile_add_batch", {"profile": name, "batch": "later", "query": {"require": "dog"}})
    before = _batches(svc, name)
    with _saving(svc, folder / saving_into):
        for batch in ("old",) if saving_into else ("old", "too", "later"):
            args = {"profile": name, "batch": batch, "to": "new", "folder": how}
            with pytest.raises(ServiceError) as refused:
                svc.call("profile_rename_batch", args)
            assert "Rename the batch once it has finished" in refused.value.payload["message"]
        assert _batches(svc, name) == before and (folder / "old" / "1.jpg").exists()
    args = {"profile": name, "batch": "old", "to": "new", "folder": how}
    done = svc.call("profile_rename_batch", args)
    assert done["folder"] == "new" and _batches(svc, name)["new"]["dest"] is None
    assert ledger.runs() == [(folder / ("new" if how == "rename" else "old")).as_posix()]


def test_a_run_waiting_its_turn_keeps_a_batch_from_being_renamed_too(svc):
    folder, _ = _collection_with_a_saved_batch(svc, "queued")
    args = {"profile": "queued", "batch": "old", "to": "new"}
    with _saving(svc, folder.parent / "other", folder) as jobs:
        assert jobs[1].state == "queued"
        with pytest.raises(ServiceError, match="once it has finished"):
            svc.call("profile_rename_batch", args)


def test_a_job_elsewhere_does_not_keep_a_batch_from_its_name(svc):
    folder, _ = _collection_with_a_saved_batch(svc, "idle")
    with _saving(svc, folder.parent / "other"):
        done = svc.call("profile_rename_batch", {"profile": "idle", "batch": "old", "to": "new"})
    assert done["folder_moved"]


def test_a_batch_in_a_folder_of_another_name_takes_it_along_again(svc):
    """What a rename during a run once left: the batch renamed, its folder not."""
    folder, ledger = _collection_with_a_saved_batch(svc, "parted")
    svc.call("profile_remove_batch", {"profile": "parted", "batch": "too"})

    def part():
        _with_batches(svc, "parted", old={"query": {"require": "cat"}, "dest": "earlier"})
        (folder / "old").rename(folder / "earlier")
        ledger.relabel((folder / "old").as_posix(), (folder / "earlier").as_posix())

    # Given its own name again, it brings the folder to it. Another name takes the folder
    # along, and so does the folder's own.
    for to in ("old", "new", "earlier"):
        part()
        assert svc.call("profile", {"name": "parted"})["folder_follows"] == ["old"]
        done = svc.call("profile_rename_batch", {"profile": "parted", "batch": "old", "to": to})
        assert done["folder_moved"] and done["folder"] == to
        assert _batches(svc, "parted")[to]["dest"] is None
        assert [p.name for p in folder.iterdir()] == [to] and (folder / to / "1.jpg").exists()
        assert ledger.runs() == [(folder / to).as_posix()]
        if to != "old":
            svc.call("profile_rename_batch", {"profile": "parted", "batch": to, "to": "old"})
    # With nothing to bring together, its own name is refused.
    with pytest.raises(ServiceError, match="is its name already"):
        svc.call("profile_rename_batch", {"profile": "parted", "batch": "old", "to": "old"})


def test_a_folder_shared_or_deeper_stays_when_its_batch_is_renamed(svc):
    folder, _ = _collection_with_a_saved_batch(svc, "shared-or-deeper")
    _with_batches(
        svc,
        "shared-or-deeper",
        deep={"query": {"require": "dog"}, "dest": "sets/inner"},
        flat={"query": {"require": "dog"}, "dest": "."},
    )
    assert svc.call("profile", {"name": "shared-or-deeper"})["folder_follows"] == ["old"]
    for batch, dest in (("too", "old"), ("deep", "sets/inner"), ("flat", ".")):
        args = {"profile": "shared-or-deeper", "batch": batch, "to": f"{batch}-new"}
        done = svc.call("profile_rename_batch", args)
        assert (
            not done["folder_moved"]
            and _batches(svc, "shared-or-deeper")[f"{batch}-new"]["dest"] == dest
        )
        with pytest.raises(ServiceError, match="is its name already"):
            svc.call("profile_rename_batch", {**args, "batch": f"{batch}-new"})
    assert (folder / "old" / "1.jpg").exists()


def test_a_renamed_batch_can_leave_its_folder_and_start_a_new_one(svc):
    folder, ledger = _collection_with_a_saved_batch(svc, "left")
    (folder / "_reports" / "old").mkdir(parents=True)
    done = svc.call(
        "profile_rename_batch", {"profile": "left", "batch": "old", "to": "new", "folder": "leave"}
    )
    assert done["folder_left"] and not done["folder_moved"] and not done["folder_kept"]
    assert done["folder"] == "new"
    # The folder, its record and its reports stay as they are; nothing is made yet.
    assert (folder / "old" / "1.jpg").read_bytes() == b"picture" and not (folder / "new").exists()
    assert ledger.runs() == [(folder / "old").as_posix()]
    assert (folder / "_reports" / "old").is_dir() and not (folder / "_reports" / "new").exists()
    batches = _batches(svc, "left")
    # The batch sharing the old folder keeps it.
    assert batches["new"]["dest"] is None and batches["too"]["dest"] == "old"
    plan = {b["name"]: b for b in svc.call("profile_plan", {"name": "left"})["batches"]}
    assert Path(plan["new"]["dest"]) == folder / "new"
    # A batch given a folder with Change the folder, asked to leave it, gets its own.
    done = svc.call(
        "profile_rename_batch", {"profile": "left", "batch": "too", "to": "own", "folder": "leave"}
    )
    assert done["folder_left"] and done["folder"] == "own"
    assert _batches(svc, "left")["own"]["dest"] is None and (folder / "old").is_dir()


def test_leaving_a_folder_for_one_another_batch_saves_into_is_refused(svc):
    svc.call("profile_new", {"template": "empty", "name": "crowded"})
    for name, dest in (("first", None), ("second", "elsewhere")):
        svc.call(
            "profile_add_batch", {"profile": "crowded", "batch": name, "query": {"require": "cat"}}
        )
        svc.call("profile_set_batch_dest", {"profile": "crowded", "batch": name, "dest": dest})
    before = _batches(svc, "crowded")
    args = {"profile": "crowded", "batch": "first", "to": "elsewhere", "folder": "leave"}
    with pytest.raises(ServiceError) as refused:
        svc.call("profile_rename_batch", args)
    assert "is the folder 'second' saves into" in refused.value.payload["message"]
    assert refused.value.payload["field_path"] == ["to"]
    assert _batches(svc, "crowded") == before


def test_a_batch_renamed_in_letter_case_only_and_left_has_no_folder_left_behind(svc):
    folder, _ = _collection_with_a_saved_batch(svc, "cased-left")
    # Alone in its folder: with ``too`` sharing it, OLD would be refused as too's folder.
    svc.call("profile_remove_batch", {"profile": "cased-left", "batch": "too"})
    ignored = (folder / "OLD").is_dir()  # case is ignored here: OLD is old's folder
    done = svc.call(
        "profile_rename_batch",
        {"profile": "cased-left", "batch": "old", "to": "OLD", "folder": "leave"},
    )
    # Where case is ignored, OLD saves into the very folder it was asked to leave.
    assert done["folder_left"] is not ignored and (folder / "old" / "1.jpg").exists()


def test_a_rename_that_cannot_be_written_puts_the_folder_back(svc, monkeypatch):
    from boorulab.service.ops import collections

    folder, ledger = _collection_with_a_saved_batch(svc, "undone")
    (folder / "_reports" / "old").mkdir(parents=True)

    def fails(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(collections, "_write_profile", fails)
    with pytest.raises(Exception, match="disk full"):
        svc.call("profile_rename_batch", {"profile": "undone", "batch": "old", "to": "new"})
    assert (folder / "old" / "1.jpg").exists() and not (folder / "new").exists()
    assert ledger.runs() == [(folder / "old").as_posix()]
    assert (folder / "_reports" / "old").is_dir() and not (folder / "_reports" / "new").exists()


def test_a_renamed_batchs_reports_take_its_name(svc):
    folder, _ = _collection_with_a_saved_batch(svc, "reported")
    reports = folder / "_reports"
    (reports / "old").mkdir(parents=True)
    (reports / "old" / "download.parquet").write_bytes(b"table")
    (reports / "too").mkdir()  # another batch's, by its own name: left alone
    svc.call("profile_rename_batch", {"profile": "reported", "batch": "old", "to": "new"})
    assert (reports / "new" / "download.parquet").read_bytes() == b"table"
    assert not (reports / "old").exists() and (reports / "too").is_dir()
    # A batch whose files stay where they are (given a folder) has its reports renamed too.
    svc.call("profile_rename_batch", {"profile": "reported", "batch": "too", "to": "also"})
    assert (reports / "also").is_dir() and not (reports / "too").exists()


def _everything(svc, name, folder, ledger):
    """A collection's file, folders and files, and record."""
    path = Path(svc.call("profile_save", {"name": name, "profile": _profile(svc, name)})["path"])
    files = {
        p.relative_to(folder).as_posix(): p.read_bytes() if p.is_file() else None
        for p in folder.rglob("*")
    }
    return path.read_bytes(), files, ledger.frame().sort("run", "id").to_dicts()


def _profile(svc, name):
    return svc.call("profile", {"name": name})["profile"]


#: Collections a batch is renamed in, by what is there: the batches beyond old, and too
#: sharing old's folder; the folders left on the disk; the rename.
UNDONE = {
    "its own folder, shared, and reports": ({}, ["_reports/old"], "old", "new"),
    "a shared folder": ({}, ["_reports/too"], "too", "new"),
    "one another batch saves inside": (
        {"deep": "old/sub"},
        ["_reports/old", "old/sub"],
        "old",
        "new",
    ),
    "never saved, beside a folder of the new name": ({"cats": None}, ["new"], "cats", "new"),
    "apart from its folder": ({"cats": "earlier"}, ["earlier", "_reports/cats"], "cats", "new"),
    "apart, given its own name": ({"cats": "earlier"}, ["earlier"], "cats", "cats"),
    "apart, a folder of its name there too": (
        {"cats": "earlier"},
        ["earlier", "cats"],
        "cats",
        "new",
    ),
    "apart, its folder gone": ({"cats": "earlier", "x": "cats"}, ["cats"], "cats", "new"),
    "apart, its folder gone, the new name's there": ({"cats": "gone"}, ["new"], "cats", "new"),
    "in other letter case": ({"OLD": None}, [], "OLD", "new"),
    "in letter case only": ({}, [], "old", "Old"),
    "recorded in a deleted folder of the new name": ({}, ["-new"], "old", "new"),
    "reports of the new name there": ({}, ["_reports/old", "_reports/new"], "old", "new"),
}


@pytest.mark.parametrize("how", ["rename", "leave"])
@pytest.mark.parametrize("case", UNDONE)
def test_undoing_a_rename_puts_back_exactly_what_was_there(svc, case, how):
    import polars as pl

    others, folders, batch, to = UNDONE[case]
    name = f"undo-{list(UNDONE).index(case)}-{how}"
    folder, ledger = _collection_with_a_saved_batch(svc, name)
    _with_batches(
        svc, name, **{n: {"query": {"require": "dog"}, "dest": d} for n, d in others.items()}
    )
    for left in folders:
        gone, left = left.startswith("-"), left.removeprefix("-")
        if not gone:
            (folder / left).mkdir(parents=True, exist_ok=True)
            (folder / left / "9.jpg").write_bytes(left.encode())
        run = (folder / left).as_posix()
        ledger.record(pl.DataFrame({"id": [9], "status": ["ok"]}), run=run, status="ok")
    before = _everything(svc, name, folder, ledger)
    args = {"profile": name, "batch": batch, "to": to, "folder": how}
    ignored = (folder / "OLD").is_dir()  # letter case is ignored here: Old is old's folder
    if how == "leave" and (batch == to or batch.casefold() == to.casefold() and ignored):
        with pytest.raises(ServiceError):  # nothing to leave it for, or too's folder
            svc.call("profile_rename_batch", args)
        return
    undo = {"name": name, "rename": svc.call("profile_rename_batch", args)["rename"]}
    svc.call("profile_rename_undo", undo)
    assert _everything(svc, name, folder, ledger) == before
    with pytest.raises(ServiceError, match="can't be undone any more"):  # once
        svc.call("profile_rename_undo", undo)


def test_an_undo_that_cannot_be_exact_changes_nothing(svc, monkeypatch):
    import polars as pl

    from boorulab.service.ops import collections

    folder, ledger = _collection_with_a_saved_batch(svc, "unsure")
    (folder / "_reports" / "old").mkdir(parents=True)
    # A folder deleted since is in the record under the name to come.
    gone = pl.DataFrame({"id": [9], "status": ["ok"]})
    ledger.record(gone, run=(folder / "new").as_posix(), status="ok")

    def rename():
        done = svc.call("profile_rename_batch", {"profile": "unsure", "batch": "old", "to": "new"})
        return "profile_rename_undo", {"name": "unsure", "rename": done["rename"]}

    with pytest.raises(ServiceError, match="can't be undone any more"):  # none yet
        svc.call("profile_rename_undo", {"name": "unsure", "rename": "1"})
    undo = rename()
    path = collections._profile_path(svc, None, "unsure")

    def state():
        return path.read_bytes(), sorted(folder.rglob("*")), ledger.frame().rows()

    renamed = state()
    with _saving(svc, folder), pytest.raises(ServiceError, match="Undo the rename once") as now:
        svc.call(*undo)
    assert now.value.payload["field_path"] != ["rename"]
    # Another folder took the old name since: the reports, put back first, go on again.
    (folder / "old").mkdir()
    with pytest.raises(ServiceError, match="there is a folder named 'old' already"):
        svc.call(*undo)
    (folder / "old").rmdir()
    assert state() == renamed
    # The collection's file can't be written: folders and record stay as they are.
    with monkeypatch.context() as patched:
        patched.setattr("boorulab.paths.atomic_write", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            collections._profile_rename_undo(svc, collections.RenameUndoArgs(**undo[1]))
    assert state() == renamed
    # What a run saved since goes back along with the folder and its record.
    (folder / "new" / "2.jpg").write_bytes(b"picture")
    ledger.record(
        pl.DataFrame({"id": [2], "status": ["ok"]}), run=(folder / "new").as_posix(), status="ok"
    )
    svc.call(*undo)
    assert (folder / "old" / "2.jpg").exists()
    recorded = {(i, Path(run).name) for i, run in ledger.frame().select("id", "run").rows()}
    assert recorded == {(1, "old"), (2, "old"), (9, "new")}
    # Changed after a rename, the collection is not written over.
    undo = rename()
    svc.call("profile_remove_batch", {"profile": "unsure", "batch": "too"})
    # The app tells by the field a rename it's too late for from one refused for now.
    with pytest.raises(ServiceError, match="can't be undone any more") as late:
        svc.call(*undo)
    assert late.value.payload["field_path"] == ["rename"]
    assert list(_batches(svc, "unsure")) == ["new"] and (folder / "new" / "1.jpg").exists()


def test_undo_puts_back_the_rename_it_was_offered_for(svc):
    """Two renames, one after the other, each with its own Undo on the screen."""
    folder, _ledger = _collection_with_a_saved_batch(svc, "twice")
    _with_batches(svc, "twice", cats={"query": {"require": "cat"}})

    def rename(batch, to):
        done = svc.call("profile_rename_batch", {"profile": "twice", "batch": batch, "to": to})
        return "profile_rename_undo", {"name": "twice", "rename": done["rename"]}

    first, second = rename("old", "new"), rename("cats", "dogs")
    with pytest.raises(ServiceError, match="undone first") as later:  # it stands on it
        svc.call(*first)
    assert later.value.payload["field_path"] != ["rename"]  # not too late: see below
    assert list(_batches(svc, "twice")) == ["new", "too", "dogs"]
    svc.call(*second)
    svc.call(*first)
    assert list(_batches(svc, "twice")) == ["old", "too", "cats"]
    assert (folder / "old" / "1.jpg").exists()


def test_a_rename_that_fails_leaves_the_record_of_a_deleted_folder(svc, monkeypatch):
    import polars as pl

    from boorulab.service.ops import collections

    folder, ledger = _collection_with_a_saved_batch(svc, "fails")
    gone = pl.DataFrame({"id": [9], "status": ["ok"]})
    ledger.record(gone, run=(folder / "new").as_posix(), status="ok")
    before = ledger.frame().rows()
    monkeypatch.setattr(collections, "_write_profile", lambda *a: 1 / 0)
    args = collections.BatchRenameArgs(profile="fails", batch="old", to="new")
    with pytest.raises(ZeroDivisionError):
        collections._profile_rename_batch(svc, args)
    assert ledger.frame().rows() == before and (folder / "old" / "1.jpg").exists()


@pytest.mark.parametrize("reports", [".", "./", "x/.."])
def test_reports_kept_beside_the_files_never_move_them_without_their_batch(svc, reports):
    """With its reports in the collection's own folder, a batch's reports are in the folder
    of its name, where pictures are too: its own, another batch's or an earlier save's."""
    name = f"beside-{len(reports)}"
    folder, ledger = _collection_with_a_saved_batch(svc, name)
    _with_batches(svc, name, deeper={"query": {"require": "dog"}, "dest": "old/sub"})
    (folder / "old" / "sub").mkdir()
    profile = svc.call("profile", {"name": name})["profile"]
    profile["reports"] = {**profile.get("reports", {}), "folder": reports}
    svc.call("profile_save", {"name": name, "profile": profile})
    # Another batch saves inside its folder: the folder stays, reports and all.
    done = svc.call("profile_rename_batch", {"profile": name, "batch": "old", "to": "new"})
    assert done["folder_kept"] and done["folder"] == "old"
    assert (folder / "old" / "1.jpg").exists() and not (folder / "new").exists()
    # A batch that saves elsewhere has a folder of its name left from before.
    (folder / "too").mkdir()
    (folder / "too" / "2.jpg").write_bytes(b"picture")
    svc.call("profile_rename_batch", {"profile": name, "batch": "too", "to": "also"})
    assert (folder / "too" / "2.jpg").exists() and not (folder / "also").exists()
    assert ledger.runs() == [(folder / "old").as_posix()]
    # A folder of its own goes along whole.
    for other in ("also", "deeper"):
        svc.call("profile_remove_batch", {"profile": name, "batch": other})
    done = svc.call("profile_rename_batch", {"profile": name, "batch": "new", "to": "last"})
    assert done["folder_moved"] and (folder / "last" / "1.jpg").exists()
    assert ledger.runs() == [(folder / "last").as_posix()]


def test_a_batch_says_the_folder_it_saves_into(svc):
    _collection_with_a_saved_batch(svc, "said")
    _with_batches(svc, "said", old={"query": {"require": "cat"}, "dest": "earlier", "repeats": 3})
    assert svc.call("profile", {"name": "said"})["batch_folders"] == {
        "old": "3_earlier",
        "too": "old",
    }


def test_a_batch_named_as_another_in_other_case_is_refused_when_added(svc):
    svc.call("profile_new", {"template": "empty", "name": "cased"})
    svc.call(
        "profile_add_batch", {"profile": "cased", "batch": "peaks", "query": {"require": "cat"}}
    )
    before = _batches(svc, "cased")
    # Where case is ignored, PEAKS would save into peaks' folder.
    with pytest.raises(ServiceError) as refused:
        svc.call(
            "profile_add_batch", {"profile": "cased", "batch": "PEAKS", "query": {"require": "dog"}}
        )
    assert "already has a batch named 'peaks'" in refused.value.payload["message"]
    assert refused.value.payload["field_path"] == ["batch"]
    assert _batches(svc, "cased") == before
    # The same name, in the same case, still replaces the batch.
    svc.call(
        "profile_add_batch", {"profile": "cased", "batch": "peaks", "query": {"require": "dog"}}
    )
    assert _batches(svc, "cased")["peaks"]["query"]["require"] == "dog"


def _with_batches(svc, name, **batches):
    """Write a collection's batches as a hand-written profile file may hold them."""
    profile = svc.call("profile", {"name": name})["profile"]
    profile["batches"] = {**profile["batches"], **batches}
    svc.call("profile_save", {"name": name, "profile": profile})


def test_renaming_a_batch_named_as_another_in_other_case_leaves_the_others_folder(svc):
    folder, ledger = _collection_with_a_saved_batch(svc, "cases")
    _with_batches(svc, "cases", OLD={"query": {"require": "dog"}})  # as an older profile may
    (folder / "_reports" / "old").mkdir(parents=True)
    ignored = (folder / "OLD").is_dir()  # case is ignored here: OLD is old's folder
    done = svc.call("profile_rename_batch", {"profile": "cases", "batch": "OLD", "to": "new"})
    assert not done["folder_moved"] and not (folder / "new").exists()
    assert (folder / "_reports" / "old").is_dir() and not (folder / "_reports" / "new").exists()
    assert (folder / "old" / "1.jpg").read_bytes() == b"picture"
    assert ledger.runs() == [(folder / "old").as_posix()]
    batches = _batches(svc, "cases")
    assert batches["old"]["dest"] is None and batches["too"]["dest"] == "old"
    # Where case is ignored, the folder was the renamed batch's too: it keeps saving there.
    assert batches["new"]["dest"] == ("OLD" if ignored else None)
    # old, renamed in turn, leaves the folder to the batch saving there by another name.
    done = svc.call("profile_rename_batch", {"profile": "cases", "batch": "old", "to": "kept"})
    assert done["folder_moved"] is not ignored
    assert (folder / ("old" if ignored else "kept") / "1.jpg").exists()


def test_a_folder_another_batch_saves_inside_stays(svc):
    folder, ledger = _collection_with_a_saved_batch(svc, "nested")
    _with_batches(svc, "nested", deeper={"query": {"require": "dog"}, "dest": "old/sub"})
    (folder / "old" / "sub").mkdir()
    done = svc.call("profile_rename_batch", {"profile": "nested", "batch": "old", "to": "new"})
    assert done["folder_kept"] and not done["folder_moved"] and not (folder / "new").exists()
    assert (folder / "old" / "1.jpg").exists() and ledger.runs() == [(folder / "old").as_posix()]
    batches = _batches(svc, "nested")
    assert batches["new"]["dest"] == "old" and batches["too"]["dest"] == "old"
    assert batches["deeper"]["dest"] == "old/sub"


def test_a_batch_given_the_name_but_another_folder_does_not_follow_the_rename(svc):
    folder, ledger = _collection_with_a_saved_batch(svc, "repeated")
    # ``too`` saves into 2_old, not into old: it is not old's folder that it shares.
    _with_batches(svc, "repeated", too={"query": {"require": "solo"}, "dest": "old", "repeats": 2})
    done = svc.call("profile_rename_batch", {"profile": "repeated", "batch": "old", "to": "new"})
    assert done["folder_moved"] and (folder / "new" / "1.jpg").exists()
    assert _batches(svc, "repeated")["too"]["dest"] == "old"
    plan = {b["name"]: b for b in svc.call("profile_plan", {"name": "repeated"})["batches"]}
    assert Path(plan["too"]["dest"]) == folder / "2_old"


def test_a_job_knows_its_folder_and_only_known_folders_open(svc, monkeypatch, tmp_path):
    from boorulab.service.ops import app as ops

    opened = []
    monkeypatch.setattr(ops, "reveal", lambda path: opened.append(path) or path)
    job = svc.jobs.start("demo", "Demo", lambda reporter, cancel: None, folder=str(tmp_path))
    svc.call("reveal", {"job": job.id})
    assert opened == [tmp_path]
    with pytest.raises(ServiceError):
        svc.call("reveal", {})
    with pytest.raises(ServiceError):
        svc.call("reveal", {"path": "C:/Windows"})


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_reveal_opens_a_folder_never_a_file(monkeypatch, tmp_path, platform):
    """A collection's folder may be written by anyone: a program named as one is never
    started, its folder is shown."""
    import os
    import subprocess
    import sys

    from boorulab.service.ops import app as ops

    program = tmp_path / "not-a-folder.bat"
    program.write_text("echo run", encoding="utf-8")
    bundle = tmp_path / "Thing.app"
    bundle.mkdir()
    opened = []
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(
        os, "startfile", lambda path, op=None: opened.append((path, op)), raising=False
    )
    monkeypatch.setattr(subprocess, "Popen", lambda command: opened.append(command))

    assert ops.reveal(program) == tmp_path.resolve()
    assert ops.reveal(tmp_path / "gone" / "deeper") == tmp_path.resolve()
    ops.reveal(bundle)

    if platform == "win32":
        assert opened == [(tmp_path.resolve(), "explore")] * 2 + [(bundle.resolve(), "explore")]
    elif platform == "darwin":
        assert opened[:2] == [["open", str(tmp_path.resolve())]] * 2
        assert opened[2] == ["open", "-R", str(bundle.resolve())]  # shown, not launched
    else:
        assert opened[0] == ["xdg-open", str(tmp_path.resolve())]


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_list_file_opens_as_text_never_runs(monkeypatch, tmp_path, platform):
    import subprocess
    import sys

    from boorulab.service.ops import app as ops

    script = tmp_path / "ids.bat"
    script.write_text("1", encoding="utf-8")
    opened = []
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(subprocess, "Popen", lambda command: opened.append(command))
    monkeypatch.setattr(ops, "reveal", lambda path: opened.append(("folder", path)) or path)

    ops.open_text(script)

    expected = {
        "win32": ["notepad.exe", str(script.resolve())],
        "darwin": ["open", "-t", str(script.resolve())],
        "linux": ("folder", tmp_path.resolve()),
    }[platform]
    assert opened == [expected]


def test_the_thumbnail_cache_is_measured_and_cleared(svc):
    folder = svc.workspace().thumbnail_dir() / "ab"
    folder.mkdir(parents=True)
    (folder / "ab12.webp").write_bytes(b"x" * 10)
    assert svc.call("thumbnail_cache")["files"] == 1
    assert svc.call("thumbnail_cache_clear") == {"removed": 1}
    assert svc.call("thumbnail_cache")["files"] == 0


def test_long_id_lists_make_short_chips():
    from boorulab import syntax

    parsed = syntax.parse("-id:" + ",".join(str(i) for i in range(1, 501)))
    assert parsed.terms[0].label == "not id: 500 values"
    assert len(parsed.query["skip_ids"]) == 500


def test_the_app_keeps_to_a_few_threads_unless_told():
    env = {k: v for k, v in os.environ.items() if k != "POLARS_MAX_THREADS"}
    code = (
        "import sys; sys.argv = ['-m', 'app']; import boorulab, polars; "
        "print(polars.thread_pool_size())"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env
    )
    assert int(out.stdout.strip()) == min(4, os.cpu_count() or 4)


def _purge_delay(command: str, *before: str, **env: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if not k.startswith("MIMALLOC_")}
    code = (
        f"import os, sys; sys.argv = ['-m', *{list(before)!r}, '{command}']; "
        "import boorulab, polars; polars.DataFrame({'a': [1]}).sum(); "
        "print(os.environ.get('MIMALLOC_PURGE_DELAY'))"
    )
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=base | env
    )


def test_the_app_gives_freed_memory_back_at_once_unless_told():
    # Why the app gives it back at once: _threads.APP_ALLOCATOR, and docs/measured.md.
    assert _purge_delay("app").stdout.split()[-1] == "0"
    assert _purge_delay("app", MIMALLOC_PURGE_DELAY="25").stdout.split()[-1] == "25"
    assert _purge_delay("query").stdout.split()[-1] == "None"


def test_the_app_keeps_to_its_threads_and_allocator_after_the_logging_switches(tmp_path):
    # The docs' `boorulab -v app`: a switch before the command must not hide it, or the
    # app runs a thread per core with the allocator's default: 3.6 GB over the ten
    # searches of docs/measured.md's "The app over many searches".
    env = {k: v for k, v in os.environ.items() if k != "POLARS_MAX_THREADS"}
    for before in (["-v"], ["--debug", "--log", str(tmp_path / "log.txt")], ["--no-extensions"]):
        code = (
            f"import os, sys; sys.argv = ['-m', *{before!r}, 'app']; import boorulab, polars; "
            "print(polars.thread_pool_size(), os.environ.get('MIMALLOC_PURGE_DELAY'))"
        )
        out = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={k: v for k, v in env.items() if not k.startswith("MIMALLOC_")},
        )
        assert out.stdout.split() == [str(min(4, os.cpu_count() or 4)), "0"], before


def test_the_mcp_server_keeps_to_the_apps_threads_and_allocator():
    """A chat app's MCP server lives as long as the app, and ran a thread per core with
    the allocator's default: 2.5 GB a process on e621's 6 million posts (2026-12-15)."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "POLARS_MAX_THREADS" and not k.startswith("MIMALLOC_")
    }
    for argv, threads in ((["mcp"], min(4, os.cpu_count() or 4)), (["mcp", "--threads", "2"], 2)):
        code = (
            f"import os, sys; sys.argv = ['-m', '-v', *{argv!r}]; import boorulab, polars; "
            "print(polars.thread_pool_size(), os.environ.get('MIMALLOC_PURGE_DELAY'))"
        )
        out = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env
        )
        assert out.stdout.split() == [str(threads), "0"], argv
    from boorulab.__main__ import build_parser

    assert build_parser().parse_args(["mcp", "--threads", "2"]).threads == 2


@pytest.mark.skipif(sys.platform != "win32", reason="polars' allocator is mimalloc on Windows")
def test_polars_allocator_reads_the_apps_setting():
    # Python's own mimalloc starts with the interpreter and says "mimalloc: " first;
    # polars' loads with polars, after the app's setting, and says no name.
    def polars_says(out: subprocess.CompletedProcess) -> list[str]:
        return [
            line.split(":")[-1].strip()
            for line in out.stderr.splitlines()
            if line.startswith("option 'purge_delay'")
        ]

    assert polars_says(_purge_delay("app", MIMALLOC_VERBOSE="1")) == ["0"]
    assert polars_says(_purge_delay("query", MIMALLOC_VERBOSE="1")) == ["1000"]


def test_a_stopped_job_resumes_as_a_new_job(svc):
    from boorulab.service.ops import operation, OPERATIONS
    from pydantic import BaseModel

    class NoInput(BaseModel):
        pass

    runs = []

    @operation("count_runs", NoInput, job=True, title=lambda a: "Counting runs")
    def _count_runs(service, args, reporter, cancel):
        """Record a run."""
        runs.append(1)
        return len(runs)

    try:
        first = svc.call("count_runs")
        for _ in range(100):
            if svc.jobs.get(first["id"]).state == "done":
                break
            time.sleep(0.02)
        assert first["can_rerun"] is True
        again = svc.call("job_resume", {"id": first["id"]})
        assert again["id"] != first["id"] and again["title"] == "Counting runs"
        assert again["key"] == first["key"] and (first["run"], again["run"]) == (1, 2)
        for _ in range(100):
            if svc.jobs.get(again["id"]).state == "done":
                break
            time.sleep(0.02)
        assert runs == [1, 1]
    finally:
        OPERATIONS.discard("count_runs")


def test_the_save_plan_previews_tag_files_and_images(svc, tmp_path):
    plan = svc.call(
        "save_plan",
        {
            "query": {"require": "cat", "media": ["image"]},
            "dest": str(tmp_path / "out"),
            "filename": "{id}",
            "tag_files": True,
            "tag_options": {"replace_underscores": False, "prepend_tags": ["subject"]},
            "images": {"max_short_side": 64, "ext": ".png", "delete_original": True},
        },
    )
    assert [s["name"] for s in plan["stages"]] == ["download", "tag_files", "resize"]
    first = plan["previews"][0]
    assert first["path"].endswith(f"{first['id']}.{first['ext']}")
    assert first["tags"].startswith("subject, ") and "cat" in first["tags"]
    assert (
        first["image"]["ext"] == "png"
        and min(first["image"]["width"], first["image"]["height"]) == 64
    )
    assert not [d for d in plan["diagnostics"] if d["kind"] == "space"], "it fits"
    assert not (tmp_path / "out").exists(), "a plan writes nothing"


def test_always_leave_out_holds_for_every_search_until_switched_off(svc):
    """A blacklist: the app's searches and the agents' leave it out, the search's own
    text never takes it in, and only exclusions belong in it."""
    from boorulab.service.agent import run_tool

    everything = svc.call("count", {"query": {}})["count"]
    cats = svc.call("count", {"query": {"require": "cat"}})["count"]
    assert cats
    svc.call("settings_update", {"patch": {"leave_out": {"*": "-cat"}}})
    assert svc.call("count", {"query": {}})["count"] == everything - cats
    # Searched for by name, as any exclusion: require wins, and the search says so.
    from boorulab.diagnostics import TagConflictWarning

    with pytest.warns(TagConflictWarning):
        asked = svc.call("count", {"query": {"require": "cat"}})
    assert asked["count"] == cats and "cat" in asked["diagnostics"][0]["message"]
    assert run_tool(svc, "count_posts", {"search": ""})["count"] == everything - cats
    assert "cat" not in (svc.call("format", {"query": {"min_score": 1}})["text"] or "")
    svc.call("settings_update", {"patch": {"leave_out_on": False}})
    assert svc.call("count", {"query": {}})["count"] == everything
    with pytest.raises(ServiceError, match="more than leaving posts out"):
        svc.call("settings_update", {"patch": {"leave_out": {"*": "score:>5"}}})


def test_a_folders_files_become_a_post_list(svc, tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    folder = tmp_path / "mine"
    folder.mkdir()
    (folder / "a.png").write_bytes(b"pixels")
    with pytest.raises(ServiceError, match="whole path"):
        svc.call("list_from_files", {"name": "mine", "folder": "relative"})
    job = svc.call("list_from_files", {"name": "mine", "folder": str(folder)})
    for _ in range(200):
        job = svc.call("job", {"id": job["id"]})
        if job["state"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert job["state"] == "done"
    assert job["result"] == {"name": "mine", "files": 1, "unreadable": 0, "count": 1, "found": 0}
    assert svc.call("lists", {})[0]["count"] == 1


def test_a_save_of_the_posts_picked_takes_them_and_no_others(svc, tmp_path):
    query = {"top_n": 4, "sort_by": "score_desc"}
    shown = [p["id"] for p in svc.call("page", {"query": query})["posts"]]
    assert len(shown) == 4
    asked = {"dest": str(tmp_path / "out"), "only_posts": [str(i) for i in shown[2:]]}
    plan = svc.call("save_plan", {"query": query, **asked})
    assert plan["posts"] == 2
    assert [p["id"] for p in plan["previews"]] == shown[2:]
    # A shaping step that would choose among them again is not run on them alone.
    shaped = {**query, "shape": [{"op": "limit_per", "group": "rating", "n": 1}]}
    assert svc.call("save_plan", {"query": shaped, **asked})["posts"] == 2
    # None at all is a mistake, never the whole search.
    with pytest.raises(ServiceError):
        svc.call("save_plan", {"query": query, **asked, "only_posts": []})


def test_bad_save_options_name_their_field(svc, tmp_path):
    with pytest.raises(ServiceError) as caught:
        svc.call(
            "save_plan",
            {
                "query": {},
                "dest": str(tmp_path),
                "tag_files": True,
                "tag_options": {"escape": "nonsense"},
            },
        )
    assert caught.value.payload["field_path"] == ["tag_options", "escape"]
    assert "escape" in caught.value.payload["message"]
    with pytest.raises(ServiceError) as caught:
        svc.call(
            "save_plan",
            {
                "query": {},
                "dest": str(tmp_path),
                "tag_files": True,
                "tag_options": {"categories": ["no_such_category"]},
            },
        )
    assert "no_such_category" in caught.value.payload["message"]
    with pytest.raises(ServiceError) as caught:
        svc.call(
            "save_plan",
            {
                "query": {},
                "dest": str(tmp_path),
                "download": {"cdn": {"variant": "no_such_variant"}},
            },
        )
    assert caught.value.payload["field_path"][:2] == ["download", "cdn"]
    with pytest.raises(ServiceError) as caught:
        svc.call("save_plan", {"query": {}, "dest": str(tmp_path), "download": {"concurrency": 0}})
    assert caught.value.payload["field_path"] == ["download", "concurrency"]
    with pytest.raises(ServiceError) as caught:
        svc.call(
            "save_plan",
            {
                "query": {},
                "dest": str(tmp_path),
                "tag_files": True,
                "tag_options": {"steps": [{"op": "dedupe"}, {"op": "limit", "n": -1}]},
            },
        )
    assert caught.value.payload["field_path"] == ["tag_options", "steps", 1]


def test_a_new_step_says_what_to_fill_in_by_the_forms_own_names(svc, tmp_path):
    """The Save dialog asks for its plan as soon as a step is added, before its text is
    typed."""
    from boorulab import i18n

    steps = [{"op": "dedupe"}, {"op": "replace", "old": "", "new": ""}]
    args = {"query": {}, "dest": str(tmp_path), "tag_files": True, "tag_options": {"steps": steps}}
    for lang, said in (
        ("en", 'Replace in tags: fill in "Text to replace"'),
        ("ja", "「置き換える文字」を入力してください"),
    ):
        with i18n.using(lang), pytest.raises(ServiceError) as caught:
            svc.call("save_plan", args)
        assert caught.value.payload["message"].endswith(said)
        assert caught.value.payload["field_path"] == ["tag_options", "steps", 1]


def test_a_save_into_a_folder_that_cant_be_written_is_refused_at_once(svc, tmp_path):
    """Before a job is made, so the form is still open and can point at its Folder
    field; and a collection's run the same, for the collection's folder."""
    (tmp_path / "taken").write_text("a file", encoding="utf-8")
    before = len(svc.jobs.list())
    with pytest.raises(ServiceError) as caught:
        svc.call("save", {"query": {}, "dest": str(tmp_path / "taken" / "out")})
    assert caught.value.status == 400
    assert caught.value.payload["field_path"] == ["dest"]
    assert str(tmp_path / "taken") in caught.value.payload["message"]
    assert "is a file, not a folder" in caught.value.payload["message"]
    assert len(svc.jobs.list()) == before
    # A plan never tries the folder: it writes nothing.
    assert svc.call("save_plan", {"query": {}, "dest": str(tmp_path / "taken" / "out")})["posts"]
    svc.call("profile_new", {"name": "blocked", "template": "empty"})
    with pytest.raises(ServiceError) as caught:
        svc.call("profile_run", {"name": "blocked", "output_dir": str(tmp_path / "taken" / "c")})
    assert caught.value.payload["field_path"] == ["output_dir"]


def test_a_saves_tag_steps_show_in_its_preview_and_its_collection(svc, tmp_path):
    """A step reaches the preview, and a collection keeps it as it was saved."""
    steps = [{"op": "prepend", "templates": ["subject"]}, {"op": "join", "sep": " | "}]
    plan = svc.call(
        "save_plan",
        {
            "query": {"require": "cat"},
            "dest": str(tmp_path),
            "tag_files": True,
            "tag_options": {"steps": steps},
        },
    )
    assert plan["previews"][0]["tags"].startswith("subject | ")
    catalog = svc.call("catalog", {})
    assert {"prefix", "strip_parentheses"} <= {op["name"] for op in catalog["tag_ops"]}


def test_a_save_fetches_the_way_its_download_choices_say(svc, tmp_path):
    """The variant, alternative sources and transfers at once reach the profile a save
    runs; the catalog offers the site's variants and their help."""
    from boorulab.service.ops.args import SaveArgs
    from boorulab.service.ops.saving import _save_profile

    catalog = svc.call("catalog", {})
    assert "sample" in catalog["site"]["variants"]
    assert catalog["save_options"]["download"]["properties"]["try_alt_sources"]["description"]
    args = SaveArgs.model_validate(
        {
            "query": {},
            "dest": str(tmp_path),
            "filename": "{md5}",
            "download": {"cdn": {"variant": "sample"}, "try_alt_sources": False, "concurrency": 4},
        }
    )
    download = _save_profile(svc, args).download
    assert (download.cdn.variant, download.try_alt_sources, download.concurrency) == (
        "sample",
        False,
        4,
    )
    assert download.filename == "{md5}"  # the dialog's own choice, not download's


def test_planning_an_image_matches_the_resize_rule():
    from boorulab.images import plan_image
    from boorulab.options import ImagePolicy

    policy = ImagePolicy(max_short_side=1024, ext=".webp")
    assert plan_image(3000, 1500, "jpg", policy) == {
        "action": "resize",
        "width": 2048,
        "height": 1024,
        "ext": "webp",
    }
    assert plan_image(800, 600, "png", policy)["action"] == "convert"
    assert plan_image(800, 600, "png", ImagePolicy())["action"] == "keep"
    assert plan_image(1920, 1080, "webm", policy)["action"] == "skip"


def test_search_aliases_are_words_and_stand_for_something(svc):
    with pytest.raises(ServiceError, match="cannot be an alias"):
        svc.call("settings_update", {"patch": {"search_aliases": {"*": {"-pet": "cat"}}}})
    with pytest.raises(ServiceError, match="stands for nothing"):
        svc.call("settings_update", {"patch": {"search_aliases": {"*": {"pet": " "}}}})
    saved = svc.call("settings_update", {"patch": {"search_aliases": {"*": {" Pet ": "cat"}}}})
    assert saved["settings"]["search_aliases"] == {"*": {"pet": "cat"}}


def test_a_sites_aliases_can_be_switched_off_one_by_one_or_all(svc):
    """The fixture site calls general safe: its ratings give rating:general for it,
    unless that alias, or all the site's, are switched off."""
    assert svc.call("parse", {"text": "rating:general"})["query"]["ratings"] == ["safe"]
    e621 = next(s for s in svc.call("sites") if s["name"] == "e621")
    assert {"key": "rating:general", "text": "rating:safe", "from": "ratings"} in e621["aliases"]
    svc.call("settings_update", {"patch": {"site_aliases_off": {"e621": ["rating:general"]}}})
    strict = svc.call("parse", {"text": "rating:general"})
    assert not strict["ok"] and "unknown rating 'general'" in strict["problems"][0]["message"]
    svc.call("settings_update", {"patch": {"site_aliases_off": {}, "site_aliases_on": False}})
    assert not svc.call("parse", {"text": "rating:general"})["ok"]
    # Yours still read, and a metatag value may be one of yours too.
    svc.call(
        "settings_update", {"patch": {"search_aliases": {"*": {"rating:clean": "rating:safe"}}}}
    )
    assert set(svc.call("parse", {"text": "-rating:clean"})["query"]["ratings"]) == {
        "questionable",
        "explicit",
    }


def test_suggestions_come_written_as_a_prompt_when_asked(svc):
    plain = svc.call("suggest", {"needle": "3d_("})
    assert plain[0]["name"] == "3d_(artwork)" and "prompt" not in plain[0]
    written = svc.call("suggest", {"needle": "3d_(", "syntax": "comfyui"})
    assert written[0]["prompt"] == r"3d \(artwork\)"


def test_a_collection_takes_the_save_dialogs_choices(svc, root):
    """Tag files, images, the record, reports and downloading, as Save posts edits them;
    its batches and searches stay."""
    svc.call("profile_new", {"template": "starter", "name": "chosen"})
    svc.call(
        "profile_add_batch", {"profile": "chosen", "batch": "cats", "query": {"require": "cat"}}
    )
    before = svc.call("profile_options", {"name": "chosen"})
    assert set(before) == {
        "dest",
        "subdir",
        "filename",
        "tag_files",
        "tag_options",
        "images",
        "skip_obtained",
        "reports",
        "download",
        "stages",
    }
    after = svc.call(
        "profile_set_options",
        {
            "name": "chosen",
            "options": {
                **before,
                "subdir": "{rating}",
                "filename": "{artist}_{id}",
                "tag_files": True,
                "tag_options": {"escape": "comfyui"},
                "images": {"max_short_side": 512},
                "skip_obtained": True,
                "reports": {"tables": "csv", "post_ids": ["saved"]},
                "download": {"cdn": {"variant": "sample"}, "concurrency": 8},
            },
        },
    )
    assert after["tag_files"] and after["images"] == {"max_short_side": 512}
    assert after["download"] == {"cdn": {"variant": "sample"}, "concurrency": 8}
    assert after["reports"] == {"tables": "csv", "post_ids": ["saved"]}
    profile = svc.call("profile", {"name": "chosen"})["profile"]
    assert profile["stages"][:3] == ["download", "tag_files", "resize"]
    assert profile["download"]["subdir"] == "{rating}" and "cats" in profile["batches"]
    assert profile["download"]["concurrency"] == 8
    with pytest.raises(ServiceError, match="reports") as caught:
        svc.call(
            "profile_set_options",
            {"name": "chosen", "options": {**before, "reports": {"tables": "xml"}}},
        )
    assert caught.value.payload["field_path"] == ["reports", "tables"]


def test_the_catalog_offers_pools_only_where_there_are_some(svc, tmp_path):
    """A database with pools gets the pool filters, the pool: metatag, pool order and
    the pool search guide, every filter with an example; one without gets none of them."""
    catalog = svc.call("catalog", {})
    assert catalog["has_pools"]
    assert {"pools", "not_in_pools", "in_pool"} <= {f["name"] for f in catalog["filters"]}
    assert "pool" in {m["name"] for m in catalog["metatags"]}
    guide = {row["name"]: row for row in catalog["pool_filters"]}
    assert guide["min_post_count"]["example"] == "10" and guide["categories"]["example"] == "series"
    assert all(row["help"] for row in guide.values())
    # Fixed values come apart from the help, from the database where they live there.
    assert guide["categories"]["values"] == ["collection", "series"]
    assert guide["is_active"]["values"] == ["true", "false"]
    assert guide["min_post_count"]["values"] is None
    # Shaping steps' fixed values are lists: a grouping is one of the site's.
    limit_per = {
        f["name"]: f
        for f in next(s for s in catalog["shapers"] if s["name"] == "limit_per")["fields"]
    }
    assert limit_per["assign"]["choices"] == ["rarest", "commonest", "all"]
    assert {"year", "artist", "species"} <= set(limit_per["group"]["choices"])
    assert limit_per["n"]["choices"] is None

    bare = tmp_path / "bare"
    samples = bare / "samples"
    samples.mkdir(parents=True)
    fixtures.write_posts_csv(samples / "posts-2026-01-01.csv")
    fixtures.write_tags_csv(samples / "tags-2026-01-01.csv")
    build_database(bare)
    other = Service({"bare": bare}, config_dir=tmp_path / "config2")
    try:
        without = other.call("catalog", {})
    finally:
        other.close()
    assert not without["has_pools"] and without["pool_filters"] == []
    assert not [f for f in without["filters"] if f["group"] == "pools"]
    assert "pool" not in {m["name"] for m in without["metatags"]}
    assert "pool_order" not in {s["value"] for s in without["sorts"]}


def test_a_removed_batch_and_a_deleted_search_can_be_put_back(svc):
    """What the app's Undo does after one click removed them."""
    svc.call("profile_new", {"template": "empty", "name": "to-undo"})
    for batch, tag in (("cats", "cat"), ("dogs", "dog")):
        svc.call(
            "profile_add_batch", {"profile": "to-undo", "batch": batch, "query": {"require": tag}}
        )
    before = svc.call("profile", {"name": "to-undo"})["profile"]
    svc.call("profile_remove_batch", {"profile": "to-undo", "batch": "cats"})
    assert list(svc.call("profile", {"name": "to-undo"})["profile"]["batches"]) == ["dogs"]

    svc.call("profile_save", {"name": "to-undo", "profile": before})
    assert svc.call("profile", {"name": "to-undo"})["profile"] == before

    svc.call("search_save", {"name": "to-undo", "query": {"require": "cat"}, "text": "cat"})
    saved = next(s for s in svc.call("searches", {}) if s["name"] == "to-undo")
    svc.call("search_delete", {"name": "to-undo"})
    svc.call("search_save", {"name": saved["name"], "query": saved["query"], "text": saved["text"]})
    back = next(s for s in svc.call("searches", {}) if s["name"] == "to-undo")
    # `saved_at` is when it was last saved, which putting it back is: a second may have turned.
    assert back.pop("saved_at") >= saved.pop("saved_at")
    assert back == saved


@pytest.mark.parametrize(
    "exc, said",
    [
        (
            FileNotFoundError(2, "No such file or directory", "C:/Users/name/a.txt"),
            "No such file or directory",
        ),
        (
            RuntimeError("cannot read C:/Users/name/a.txt; try again"),
            "cannot read <path>; try again",
        ),
        (RuntimeError("cannot read /home/name/data/x.parquet"), "cannot read <path>"),
        (
            RuntimeError("see https://example.com/a/b, page 3/4"),
            "see https://example.com/a/b, page 3/4",
        ),
        (ValueError(""), "ValueError"),
    ],
)
def test_an_unexpected_failure_is_told_without_a_path_or_traceback(exc, said):
    """A fault reaches the page as its type and a message with no path on this computer;
    the whole of it goes to the log."""
    from boorulab.service import FAULT, error_payload

    body, status = error_payload(exc)
    assert status == FAULT
    assert body == {"type": type(exc).__name__, "message": said}
