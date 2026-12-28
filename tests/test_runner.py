"""A whole profile run -- batches through stages -- against a real local CDN.

The stages were each tested on their own in earlier phases. What is tested here is the
wiring, which is where a job runner goes wrong: a later batch's typo discovered after an
earlier batch has downloaded, a sidecar named after the planned file instead of the one
that landed, a ledger that records the selection as if it were the outcome, a cancel
that leaves half a batch with no record of what was skipped.
"""

from __future__ import annotations

import json
import shutil
import os
import threading

import polars as pl
import pytest
from pydantic import BaseModel, ConfigDict, Field

from boorulab import (
    Batch,
    Cancellation,
    CollectingReporter,
    HistoryOptions,
    ImagePolicy,
    Profile,
    Progress,
    Query,
    RunFailed,
    StageFinished,
    TagFileOptions,
    Workspace,
    stage,
)
from boorulab.errors import ConfigError, UnknownTagError
from boorulab.options import CdnLayout, DownloadOptions
from boorulab.runner import profile_diagnostics
from boorulab.runner.stages import STAGES, describe_stages

from . import fixtures
from .fake_cdn import CdnServer, FakeCdn

#: What the shared criteria below select from the fixture, per batch.
CATS = {1, 3, 8, 12}
DOGS = {5, 11}


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("runner_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def _serve_every_post(cdn: FakeCdn, ws: Workspace) -> FakeCdn:
    """A body of exactly the recorded size for every small post, so sizes verify."""
    frame = ws.collect(Query()).df.filter(pl.col("file_size") < 1_000_000)
    for row in frame.select("md5", "file_ext", "file_size").iter_rows(named=True):
        cdn.add(f"{row['md5']}.{row['file_ext']}", b"x" * row["file_size"])
    return cdn


@pytest.fixture(scope="module")
def live(ws):
    with CdnServer(_serve_every_post(FakeCdn(), ws)) as server:
        yield server


def profile_for(live, out, **overrides) -> Profile:
    """Two batches -- cats and dogs -- sharing "safe, score at most 40"."""
    settings = dict(
        name="pets",
        output_dir=str(out),
        query=Query(ratings={"safe"}, max_score=40),
        batches={"cats": Query(require="cat"), "dogs": "require=dog"},
        download=DownloadOptions(
            verify_md5=False,
            cdn=CdnLayout(base_url=live.base_url),
            concurrency=4,
            backoff_base=0.01,
            backoff_max=0.05,
        ),
    )
    settings.update(overrides)
    return Profile(**settings)


def files_in(directory) -> set[str]:
    return {p.name for p in directory.iterdir()} if directory.exists() else set()


# ------------------------------------------------------------------- the whole job


def test_every_batch_goes_through_every_stage(ws, live, tmp_path):
    report = ws.run(profile_for(live, tmp_path, name="whole_job"))

    assert report.ok and [b.name for b in report.batches] == ["cats", "dogs"]
    cats = report["cats"]
    assert cats.selected == 4 and set(cats["download"].ids("ok")) == CATS
    assert files_in(tmp_path / "cats") == {
        "1.jpg",
        "1.txt",
        "3.webp",
        "3.txt",
        "8.png",
        "8.txt",
        "12.png",
        "12.txt",
    }
    assert files_in(tmp_path / "dogs") == {"5.jpg", "5.txt", "11.jpg", "11.txt"}
    # A sidecar holds the post's tags, written by the default pipeline.
    assert (tmp_path / "dogs" / "11.txt").read_text(encoding="utf-8") == "dog, solo"


def test_reports_and_tag_counts_land_beside_the_batches(ws, live, tmp_path):
    ws.run(profile_for(live, tmp_path, name="reports"))
    reports = tmp_path / "_reports"
    summary = json.loads((reports / "run.json").read_text(encoding="utf-8"))
    assert summary["ok"] and [b["name"] for b in summary["batches"]] == ["cats", "dogs"]
    assert summary["batches"][0]["stages"]["download"]["counts"] == {"ok": 4}
    assert files_in(reports / "cats") >= {"download.parquet", "tag_files.parquet", "tag_counts"}
    counts = pl.read_csv(reports / "dogs" / "tag_counts" / "tags.csv")
    assert dict(counts.iter_rows()) == {"dog": 2, "solo": 1}


def test_no_reports_dir_writes_no_reports(ws, live, tmp_path):
    ws.run(profile_for(live, tmp_path, name="quiet", reports_dir=None))
    assert files_in(tmp_path) == {"cats", "dogs"}


def test_reports_as_asked_csv_tables_and_post_id_files(ws, live, tmp_path):
    """Spreadsheet tables, no summary, and post lists of what was saved: ids beside the
    reports, md5s in each batch's own folder."""
    ws.run(
        profile_for(
            live,
            tmp_path / "a",
            name="lists",
            reports={
                "folder": "logs",
                "summary": False,
                "tables": "csv",
                "post_ids": ["saved", "selected"],
            },
        )
    )
    logs = tmp_path / "a" / "logs"
    assert not (logs / "run.json").exists()
    assert {"download.csv", "saved_ids.txt", "selected_ids.txt"} <= files_in(logs / "cats")
    saved = (logs / "cats" / "saved_ids.txt").read_text(encoding="utf-8").split()
    assert len(saved) == 4 and pl.read_csv(logs / "cats" / "download.csv").height == 4
    ws.run(
        profile_for(
            live,
            tmp_path / "b",
            name="md5s",
            reports={
                "folder": "",
                "post_ids": ["saved"],
                "post_ids_as": "md5",
                "post_ids_in": "batch",
            },
        )
    )
    md5s = (tmp_path / "b" / "cats" / "saved_md5s.txt").read_text(encoding="utf-8").split()
    assert len(md5s) == 4 and all(len(m) == 32 for m in md5s)
    assert not (tmp_path / "b" / "_reports").exists()  # no reports: only the lists


def test_a_profile_without_batches_is_one_batch_named_after_it(ws, live, tmp_path):
    profile = profile_for(
        live, tmp_path, name="kittens", batches={}, query="ratings=safe; require=cat; max_score=40"
    )
    assert profile.batch_names() == ["kittens"]
    report = ws.run(profile)
    assert set(report["kittens"]["download"].ids("ok")) == CATS
    assert files_in(tmp_path / "kittens") >= {"1.jpg", "1.txt"}


def test_only_runs_the_named_batches(ws, live, tmp_path):
    report = ws.run(profile_for(live, tmp_path, name="only"), only=["dogs"])
    assert [b.name for b in report.batches] == ["dogs"]
    assert not (tmp_path / "cats").exists()


def test_a_batch_that_selects_nothing_does_nothing(ws, live, tmp_path):
    profile = profile_for(
        live, tmp_path, name="empty", batches={"none": {"require": "cat", "min_score": 1000}}
    )
    report = ws.run(profile)
    assert report.ok and report["none"].selected == 0 and report["none"].stages == {}
    assert not (tmp_path / "none").exists()


def test_a_batch_can_name_its_own_folder(ws, live, tmp_path):
    profile = profile_for(
        live,
        tmp_path,
        name="dests",
        batches={"cats": Batch(query={"require": "cat"}, dest="felines")},
    )
    ws.run(profile)
    assert files_in(tmp_path / "felines") >= {"8.png", "8.txt"}


@pytest.mark.parametrize(
    "dest", ["../elsewhere", "a/../../b", "/tmp/x", "C:/tmp/x", "C:x", "\\\\pc\\share"]
)
def test_a_batch_folder_that_leaves_the_collections_folder_is_refused(dest):
    """Whatever names the collection's folder -- a plan, the ComfyUI node's input
    folder -- then says where every file goes."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="inside the collection's folder"):
        Batch(dest=dest)
    assert Batch(dest="sets/cats").dest == "sets/cats" and Batch(dest=".").dest == "."


@pytest.mark.parametrize(
    "dest, part",
    [
        ("CON", "CON"),  # a device on Windows: a folder by that name is one few programs open
        ("nul/x", "nul"),
        ("sets/com1.txt", "com1.txt"),
        (".. /odd", ".. "),  # two dots and a space: Windows trims it to another name
        ("Lakes./x", "Lakes."),
        ("sets/a:b", "a:b"),
        ("sets/cats ", "cats "),
    ],
)
def test_a_batch_folder_is_named_as_a_batch_is(dest, part):
    """The folder is the same on every system, as a batch's name is."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=f"{part!r} in dest cannot be a folder name"):
        Batch(dest=dest)
    for fine in ("console", "sets\\cats", "湖/ß", "2_cats", "a b/c-d"):
        assert Batch(dest=fine).dest == fine


@pytest.mark.parametrize(
    "batches, reports",
    [
        ({"_reports": "require=cat"}, "_reports"),
        ({"_REPORTS": "require=cat"}, "_reports"),  # one folder, where case is ignored
        ({"cats": Batch(query={"require": "cat"}, dest="_reports/cats")}, "_reports"),
        ({"cats": Batch(query={"require": "cat"}, dest="Logs/Runs/cats")}, "logs/runs"),
    ],
)
def test_a_batch_never_saves_among_the_reports(batches, reports):
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="would save into the reports' folder"):
        Profile(name="p", batches=batches, reports={"folder": reports})
    # Fine beside them: the reports elsewhere, off, or in the collection's folder itself.
    for folder in ("elsewhere", None, "."):
        Profile(name="p", batches=batches, reports={"folder": folder})
    Profile(name="p", batches={"_reports2": "require=cat"})
    # Repeats name the folder 2__reports: not the reports'.
    Profile(name="p", batches={"_reports": "require=cat"}, repeats=2)
    # Reports inside a batch's folder are its business, as in the collection's own.
    Profile(name="p", batches={"cats": "require=cat"}, reports={"folder": "cats/_reports"})


def test_a_batch_named_run_json_would_keep_its_reports_where_the_runs_report_is():
    from pydantic import ValidationError

    for folder in ("_reports", "elsewhere", "."):
        with pytest.raises(ValidationError, match="where run.json is"):
            Profile(name="p", batches={"Run.JSON": "require=cat"}, reports={"folder": folder})
    Profile(name="p", batches={"run.json": "require=cat"}, reports={"folder": None})


# ------------------------------------------------------ checked before anything runs


def test_a_typo_in_a_later_batch_fails_before_the_first_downloads(ws, live, tmp_path):
    before = sum(live.requests.values())
    profile = profile_for(
        live, tmp_path, name="typo", batches={"cats": "require=cat", "dogs": "require=dgo"}
    )
    with pytest.raises(UnknownTagError) as caught:
        ws.run(profile)
    assert caught.value.field_path == ("batches", "dogs", "query", "require")
    assert "dgo" in str(caught.value) and "dogs" in str(caught.value)
    assert sum(live.requests.values()) == before
    assert not tmp_path.joinpath("cats").exists()
    assert not ws.history("typo").exists


@pytest.mark.parametrize(
    "settings, path",
    [
        ({"query": {"min_score": "lots"}}, ("query", "min_score")),
        ({"batches": {"cats": {"min_score": "lots"}}}, ("batches", "cats", "query", "min_score")),
        ({"batches": {"cats": {"nonsense": 1}}}, ("batches", "cats", "query", "nonsense")),
        ({"stages": ("download", "caption")}, ("stages", 1)),
        (
            {
                "stage_options": {"test_manifest": {"filename": "a/b"}},
                "stages": ("download", "test_manifest"),
            },
            ("stage_options", "test_manifest", "filename"),
        ),
        ({"download": DownloadOptions(filename="{artst}_{id}")}, ("download", "filename")),
        (
            {"tag_files": TagFileOptions(prepend_tags=("by {artst}",))},
            ("tag_files", "prepend_tags", 0),
        ),
        (
            {"images": ImagePolicy(max_short_side=64), "stages": ("download", "resize")},
            ("images", "output_dir"),
        ),
    ],
)
def test_every_problem_names_the_field_to_fix(ws, live, tmp_path, settings, path):
    """Contract R4 for a whole profile: the path leads to the widget, wherever it is."""
    profile = profile_for(live, tmp_path, name="fields", **settings)
    with pytest.raises(ConfigError) as caught:
        ws.plan(profile)
    assert tuple(caught.value.field_path) == path
    with pytest.raises(ConfigError):
        ws.run(profile)
    assert not any(tmp_path.iterdir())


def test_a_dry_run_counts_what_a_run_fetches_and_writes_nothing(ws, live, tmp_path):
    profile = profile_for(live, tmp_path / "out", name="dry")
    before = set(os.listdir(tmp_path)), set(os.listdir(ws.paths.root / "db"))
    plan = ws.plan(profile)
    assert (set(os.listdir(tmp_path)), set(os.listdir(ws.paths.root / "db"))) == before

    sizes = dict(ws.collect(Query()).df.select("id", "file_size").iter_rows())
    assert [(b.name, b.posts, b.bytes) for b in plan.batches] == [
        ("cats", 4, sum(sizes[i] for i in CATS)),
        ("dogs", 2, sum(sizes[i] for i in DOGS)),
    ]
    assert [name for name, _ in plan.stages] == ["download", "tag_files"]
    assert "cats" in plan.describe() and json.dumps(plan.as_dict())

    report = ws.run(profile)
    assert [b.selected for b in report.batches] == [b.posts for b in plan.batches]


def test_a_plan_says_which_sizes_it_does_not_know(live, tmp_path):
    """Some sites give no file sizes. A plan of their posts said "0.0 MB at most"."""
    from boorulab.db import build_database

    def plan(name, only=None):
        paths = fixtures.write_all(tmp_path / name / "samples")
        fixtures.blank_sizes(paths["posts"], only)
        build_database(tmp_path / name)
        workspace = Workspace(tmp_path / name).load_db()
        return workspace.plan(profile_for(live, tmp_path / "out", name="unsized"))

    none = plan("none")
    assert (none.bytes, none.posts, none.unsized) == (0, 6, 6)
    assert "6 posts, unknown size, in" in none.describe() and " MB" not in none.describe()
    assert [b["unsized"] for b in none.as_dict()["batches"]] == [4, 2]
    assert none.as_dict()["unsized"] == 6

    one = plan("one", {min(CATS)})
    assert [b.unsized for b in one.batches] == [1, 0] and one.bytes > 0
    assert " MB at most and 1 of unknown size, in 2 batches" in one.describe()


def test_a_disk_too_small_says_which_files_its_figure_is_for(monkeypatch, tmp_path):
    from boorulab import paths
    from boorulab.runner.plan import BatchPlan, space_diagnostics

    monkeypatch.setattr(paths, "free_space", lambda path: 1_000_000_000)
    profile = Profile(name="p", output_dir=str(tmp_path))

    def said(unsized):
        batch = BatchPlan("b", str(tmp_path), {}, 100, 2_000_000_000, unsized=unsized)
        [found] = space_diagnostics(profile, [batch])
        assert found.detail["unsized"] == unsized
        return str(found.message)

    assert "need up to 2.0 GB" in said(0) and "with a known size need up to 2.0 GB" in said(60)
    # A batch whose site gives no size at all counts too, on the same disk.
    batches = [
        BatchPlan("b", str(tmp_path / "b"), {}, 500, 0, unsized=500),
        BatchPlan("a", str(tmp_path / "a"), {}, 100, 2_000_000_000),
    ]
    [found] = space_diagnostics(profile, batches)
    assert "with a known size" in str(found.message) and found.detail["folders"] == [
        str(tmp_path / "a")
    ]
    assert f"on the disk of {tmp_path / 'a'}:" in str(found.message)


def test_a_plans_batches_line_up_whatever_their_sizes():
    from boorulab.runner.plan import BatchPlan, RunPlan

    big = BatchPlan("big", "x", {}, 9, 159_942_100_000, unsized=1)
    text = RunPlan("p", [big, BatchPlan("a", "x", {}, 9, 10)], []).describe().splitlines()
    assert text[1].index("->") == text[2].index("->")


def test_a_dry_run_honours_top_n(ws, live, tmp_path):
    profile = profile_for(
        live,
        tmp_path,
        name="topn",
        batches={"best": {"require": "cat", "sort_by": "score_desc", "top_n": 2}},
    )
    plan = ws.plan(profile)
    sizes = dict(ws.collect(Query()).df.select("id", "file_size").iter_rows())
    assert plan.batches[0].posts == 2
    assert plan.batches[0].bytes == sizes[1] + sizes[12]  # scores 30 and 6


# --------------------------------------------------------- stages and their order


def test_stages_run_in_registered_order_whatever_the_listing(ws, live, tmp_path):
    reporter = CollectingReporter()
    profile = profile_for(
        live,
        tmp_path,
        name="order",
        stages=("tag_files", "download"),
        batches={"dogs": "require=dog"},
    )
    report = ws.run(profile, reporter=reporter)
    assert list(report["dogs"].stages) == ["download", "tag_files"]
    finished = [e.stage for e in reporter.of_type(StageFinished)]
    assert finished == ["select", "download", "tag_files"]


def test_tag_files_without_a_download_follow_the_naming_options(ws, live, tmp_path):
    profile = profile_for(
        live,
        tmp_path,
        name="sidecars_only",
        stages=("tag_files",),
        batches={"dogs": "require=dog"},
        download=DownloadOptions(filename="dog_{id}"),
    )
    report = ws.run(profile)
    assert files_in(tmp_path / "dogs") == {"dog_5.txt", "dog_11.txt"}
    assert "download" not in report["dogs"].stages


def test_switching_tag_files_off_in_its_options_skips_the_stage(ws, live, tmp_path):
    profile = profile_for(live, tmp_path, name="no_tags", tag_files=TagFileOptions(enabled=False))
    report = ws.run(profile)
    assert list(report["cats"].stages) == ["download"]
    assert not any(p.suffix == ".txt" for p in (tmp_path / "cats").iterdir())


def test_a_tag_pipeline_replaces_the_switches(ws, live, tmp_path):
    from boorulab.tagfiles import TagPipeline, prefix, prepend

    pipeline = TagPipeline.default().then(prefix("#", category="species"), prepend("{rating}"))
    profile = profile_for(
        live, tmp_path, name="piped", tag_pipeline=pipeline, batches={"dogs": "require=dog"}
    )
    ws.run(profile)
    assert (tmp_path / "dogs" / "11.txt").read_text(encoding="utf-8") == "safe, #dog, solo"


# --------------------------------------------------------------- events, cancelling


def test_every_event_says_which_batch_it_belongs_to(ws, live, tmp_path):
    reporter = CollectingReporter()
    ws.run(profile_for(live, tmp_path, name="events"), reporter=reporter)
    # All but the run's own first word, which names them all.
    first, *rest = reporter.events
    assert (type(first).__name__, first.batches, first.stages) == (
        "RunStarted",
        ("cats", "dogs"),
        ("select", "download", "tag_files"),
    )
    assert {e.batch for e in rest} == {"cats", "dogs"}
    started = [(e.batch, e.stage) for e in reporter.events if type(e).__name__ == "StageStarted"]
    assert started == [
        ("cats", "select"),
        ("cats", "download"),
        ("cats", "tag_files"),
        ("dogs", "select"),
        ("dogs", "download"),
        ("dogs", "tag_files"),
    ]


def test_the_terminal_reporters_show_the_batch(ws, live, tmp_path):
    import io

    from boorulab.reporters import PlainReporter

    stream = io.StringIO()
    ws.run(profile_for(live, tmp_path, name="plain"), reporter=PlainReporter(stream))
    text = stream.getvalue()
    assert "-> cats / download" in text and "ok dogs / tag_files" in text


class _CancelAfter:
    """Presses stop as soon as the cats batch has downloaded."""

    def __init__(self, token: Cancellation) -> None:
        self.token = token

    def emit(self, event) -> None:
        if isinstance(event, StageFinished) and event.stage == "download" and event.batch == "cats":
            self.token.cancel()


def test_cancelling_stops_cleanly_and_says_what_was_not_done(ws, live, tmp_path):
    token = Cancellation()
    report = ws.run(
        profile_for(live, tmp_path, name="cancel"), reporter=_CancelAfter(token), cancel=token
    )
    assert report.cancelled and not report.ok
    assert report.not_run == ["dogs"]
    assert report["cats"].not_run == ("tag_files",)
    assert set(report["cats"]["download"].ids("ok")) == CATS
    assert not (tmp_path / "dogs").exists()
    # Run again: what was done is skipped, the rest is finished.
    again = ws.run(profile_for(live, tmp_path, name="cancel"))
    assert again.ok and again["cats"]["download"].counts() == {"skipped": 4}


# --------------------------------------------------------------- the ledger


def test_the_ledger_records_the_selection_and_the_outcome(ws, tmp_path):
    cdn = _serve_every_post(FakeCdn(), ws)
    cdn.gone.add(next(n for n in cdn.files if n.startswith("0" * 30 + "11")))
    with CdnServer(cdn) as server:
        report = ws.run(profile_for(server, tmp_path, name="ledger"))
    assert report["dogs"]["download"].counts() == {"missing": 1, "ok": 1}
    ledger = ws.history("ledger")
    assert ledger.summary() == {"missing": 1, "ok": 5, "selected": 6}
    assert ledger.unobtained() == [11]
    assert set(ledger.runs()) == {(tmp_path / "cats").as_posix(), (tmp_path / "dogs").as_posix()}


def test_skip_obtained_leaves_out_what_an_earlier_run_got(ws, live, tmp_path):
    ws.run(profile_for(live, tmp_path, name="incremental"))
    before = sum(live.requests.values())
    skipping = HistoryOptions(skip_obtained=True)
    again = ws.run(profile_for(live, tmp_path, name="incremental", history=skipping))
    assert [(b.selected, b.already_obtained) for b in again.batches] == [(0, 4), (0, 2)]
    assert sum(live.requests.values()) == before
    plan = ws.plan(profile_for(live, tmp_path, name="incremental", history=skipping))
    assert [(b.posts, b.already_obtained) for b in plan.batches] == [(0, 4), (0, 2)]
    # "Obtained" means obtained into that folder: a new folder starts afresh.
    elsewhere = ws.run(profile_for(live, tmp_path / "copy", name="incremental", history=skipping))
    assert [b.selected for b in elsewhere.batches] == [4, 2]
    # A folder deleted starts afresh too: its record is for files moved, not for it.
    shutil.rmtree(tmp_path / "cats")
    plan = ws.plan(profile_for(live, tmp_path, name="incremental", history=skipping))
    assert [(b.posts, b.already_obtained) for b in plan.batches] == [(4, 0), (0, 2)]


def test_a_stopped_save_is_finished_by_the_next_one(ws, live, tmp_path):
    """Stop, pressed once the files had landed, left them with no tag file; the next
    save, leaving out what the folder holds, left those posts out and never wrote one.
    A post is saved before only once every step has run for it."""
    skipping = HistoryOptions(skip_obtained=True)
    token = Cancellation()
    stopped = ws.run(
        profile_for(live, tmp_path, name="stopped", history=skipping),
        reporter=_CancelAfter(token),
        cancel=token,
    )
    assert stopped.cancelled and len(files_in(tmp_path / "cats")) == 4  # no tag file yet
    assert ws.history("stopped").summary() == {"selected": 4, "unfinished": 4}
    plan = ws.plan(profile_for(live, tmp_path, name="stopped", history=skipping))
    assert [(b.posts, b.already_obtained) for b in plan.batches] == [(4, 0), (2, 0)]

    before = sum(live.requests.values())
    again = ws.run(profile_for(live, tmp_path, name="stopped", history=skipping))
    assert again.ok, again.describe()
    cats = again["cats"]
    assert (cats.selected, cats.already_obtained) == (4, 0)
    assert cats["download"].counts() == {"skipped": 4}
    assert {f"{i}.txt" for i in CATS} <= files_in(tmp_path / "cats")
    assert sum(live.requests.values()) - before == len(DOGS)  # no cat is fetched twice

    third = ws.run(profile_for(live, tmp_path, name="stopped", history=skipping))
    assert [(b.selected, b.already_obtained) for b in third.batches] == [(0, 4), (0, 2)]


def test_a_save_whose_later_step_failed_is_finished_by_the_next_one(ws, live, tmp_path):
    skipping = HistoryOptions(skip_obtained=True)
    failing = profile_for(
        live,
        tmp_path,
        name="half_done",
        history=skipping,
        stages=("download", "test_explode", "tag_files"),
    )
    with pytest.raises(RunFailed):
        ws.run(failing)
    assert files_in(tmp_path / "dogs") == {"5.jpg", "11.jpg"}  # landed; no tag files

    again = ws.run(profile_for(live, tmp_path, name="half_done", history=skipping))
    assert again.ok, again.describe()
    # The cats were finished the first time and are left out; the dogs are finished now.
    assert [(b.selected, b.already_obtained) for b in again.batches] == [(0, 4), (2, 0)]
    assert again["dogs"]["download"].counts() == {"skipped": 2}
    assert {"5.txt", "11.txt"} <= files_in(tmp_path / "dogs")


class _CancelDuring:
    """Presses stop as soon as the first file of a download has landed."""

    def __init__(self, token: Cancellation) -> None:
        self.token = token

    def emit(self, event) -> None:
        if isinstance(event, Progress) and event.stage == "download":
            self.token.cancel()


def test_a_save_stopped_mid_download_gets_its_tag_files_and_resizing(ws, tmp_path):
    """Stop at about half, then Save again with "Leave out posts saved here before" on:
    the files of the first half still get their tag file and their resizing."""
    pyvips = pytest.importorskip("pyvips")

    cdn = FakeCdn()
    frame = ws.collect(Query(ratings={"safe"}, require="cat", max_score=40)).df
    for row in frame.select(
        "md5", "file_ext", "image_width", "image_height", "file_size"
    ).iter_rows(named=True):
        image = pyvips.Image.black(row["image_width"], row["image_height"], bands=3)
        body = (image + [30, 140, 90]).cast("uchar").write_to_buffer(f".{row['file_ext']}")
        cdn.add(f"{row['md5']}.{row['file_ext']}", body + b"\0" * (row["file_size"] - len(body)))

    def saving(server):
        return profile_for(
            server,
            tmp_path,
            name="half",
            batches={"cats": "require=cat"},
            stages=("download", "tag_files", "resize"),
            history=HistoryOptions(skip_obtained=True),
            download=DownloadOptions(
                verify_md5=False, cdn=CdnLayout(base_url=server.base_url), concurrency=1
            ),
            images=ImagePolicy(max_short_side=450, delete_original=True),
        )

    with CdnServer(cdn) as server:
        token = Cancellation()
        first = ws.run(saving(server), reporter=_CancelDuring(token), cancel=token)
        landed = first["cats"]["download"].counts().get("ok", 0)
        assert first.cancelled and 0 < landed < 4
        assert not [n for n in files_in(tmp_path / "cats") if n.endswith(".txt")]

        before = sum(server.requests.values())
        again = ws.run(saving(server))
        assert again.ok, again.describe()
        cats = again["cats"]
        assert (cats.selected, cats.already_obtained) == (4, 0)
        assert cats["download"].counts() == {"ok": 4 - landed, "skipped": landed}
        assert sum(server.requests.values()) - before == 4 - landed  # nothing fetched twice
        assert {f"{i}.txt" for i in CATS} <= files_in(tmp_path / "cats")
        # 1920x1080 is resized whether it landed before the stop or after.
        assert pyvips.Image.new_from_file(str(tmp_path / "cats" / "1.jpg")).height == 450

        third = ws.run(saving(server))
        assert (third["cats"].selected, third["cats"].already_obtained) == (0, 4)


def test_no_ledger_when_switched_off(ws, live, tmp_path):
    ws.run(profile_for(live, tmp_path, name="unrecorded", history=HistoryOptions(enabled=False)))
    assert not ws.history("unrecorded").exists


def test_a_redownload_trap_is_pointed_out(ws, live, tmp_path):
    # Resized originals are recognised by their resized files; a resized sample is not,
    # since the database records no sample's size.
    deleting = ImagePolicy(max_short_side=64, ext="webp", delete_original=True)
    profile = profile_for(
        live, tmp_path, name="trap", images=deleting, stages=("download", "tag_files", "resize")
    )
    assert profile_diagnostics(profile) == []
    samples = profile.model_copy(
        update={
            "download": profile.download.model_copy(
                update={"cdn": CdnLayout(base_url=live.base_url, variant="sample")}
            )
        }
    )
    assert [d.kind for d in profile_diagnostics(samples)] == ["redownload"]
    safe = samples.model_copy(update={"history": HistoryOptions(skip_obtained=True)})
    assert profile_diagnostics(safe) == []


# ------------------------------------------------------------------ extension


class ManifestOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(default="manifest.csv", pattern=r"^[\w.-]+$")


@stage("test_manifest", options=ManifestOptions)
def _manifest(ctx):
    """A CSV of the files that landed -- a stage nobody built in."""
    landed = ctx.results["download"].ok.select("id", "path").sort("id")
    landed.write_csv(ctx.dest / ctx.options.filename)
    return {"rows": landed.height}


@stage("test_explode", order=15)
def _explode(ctx):
    """Fails on the second batch, after the first has finished."""
    if ctx.batch == "dogs":
        raise RuntimeError("the disk is full")
    return {"fine": True}


@stage("test_refused", order=16)
def _refused(ctx):
    """The system refuses a file, as it does one another program holds open."""
    raise PermissionError(13, "Access is denied", str(ctx.dest / "held.png"))


def test_a_new_stage_is_one_registration(ws, live, tmp_path):
    profile = profile_for(
        live,
        tmp_path,
        name="manifest",
        stages=("download", "test_manifest", "tag_files"),
        stage_options={"test_manifest": {"filename": "list.csv"}},
    )
    report = ws.run(profile)
    # Registered with the default order, so it runs after the built-in stages.
    assert list(report["cats"].stages) == ["download", "tag_files", "test_manifest"]
    assert report["cats"]["test_manifest"] == {"rows": 4}
    listed = pl.read_csv(tmp_path / "cats" / "list.csv")
    assert set(listed["id"]) == CATS
    # A profile carrying it still saves, and a UI can render its options form.
    assert Profile.from_json(profile.to_json()) == profile
    row = next(r for r in describe_stages() if r["name"] == "test_manifest")
    assert row["options_schema"]["properties"]["filename"]["default"] == "manifest.csv"
    names = [s.name for s in STAGES]
    assert names.index("download") < names.index("tag_files") < names.index("resize")


def test_a_failure_mid_run_carries_what_was_done(ws, live, tmp_path):
    profile = profile_for(
        live, tmp_path, name="explode", stages=("download", "test_explode", "tag_files")
    )
    with pytest.raises(RunFailed) as caught:
        ws.run(profile)
    failure = caught.value
    assert (failure.batch, failure.stage) == ("dogs", "test_explode")
    assert isinstance(failure.__cause__, RuntimeError)
    finished = failure.report["cats"]
    assert list(finished.stages) == ["download", "test_explode", "tag_files"]
    assert failure.report["dogs"].stages.keys() == {"download"}
    assert json.dumps(failure.as_dict(), default=str)
    # The partial report is on disk too, for whoever looks afterwards.
    saved = json.loads((tmp_path / "_reports" / "run.json").read_text(encoding="utf-8"))
    assert [b["name"] for b in saved["batches"]] == ["cats", "dogs"]


# ------------------------------------------------- a folder that can't be written


def test_a_folder_that_cant_be_made_stops_the_run_before_its_first_step(ws, live, tmp_path):
    """A file is where the folder should be. Nothing is selected, fetched or recorded:
    the run is refused as a typo in the profile is, naming the folder's field."""
    (tmp_path / "taken").write_text("a file, not a folder", encoding="utf-8")
    profile = profile_for(live, tmp_path / "taken" / "pets")
    before = len(live.paths)
    with pytest.raises(ConfigError) as caught:
        ws.run(profile)
    assert caught.value.field_path == ("output_dir",)
    text = str(caught.value)
    assert str(tmp_path / "taken") in text and "choose another folder" in text
    assert len(live.paths) == before
    assert not ws.history("pets").exists
    assert not (tmp_path / "taken").is_dir()


def test_a_folder_the_system_refuses_is_said_in_plain_words(ws, live, tmp_path, monkeypatch):
    """What Windows answers for a folder under C:\\Windows, and Linux for one of root's:
    the message names the folder and what to do, not the exception."""
    from boorulab import paths

    def refuse(folder):
        raise PermissionError(13, "Access is denied", str(folder))

    monkeypatch.setattr(paths, "_try_writing", refuse)
    profile = profile_for(live, tmp_path / "protected")
    with pytest.raises(ConfigError) as caught:
        ws.run(profile)
    text = str(caught.value)
    assert caught.value.field_path == ("output_dir",)
    assert str(tmp_path / "protected" / "cats") in text
    assert "refused" in text and "choose a folder" in text.lower()
    assert "PermissionError" not in text and "Errno" not in text and "WinError" not in text


def test_checking_a_folder_leaves_everything_as_it_was(tmp_path):
    """The check makes the folder and writes a file to know; a run that then saves
    nothing must leave no folder, and a folder that was there keeps only its own."""
    from boorulab.paths import check_writable

    check_writable(tmp_path / "new" / "deeper")
    assert not (tmp_path / "new").exists()
    (tmp_path / "there").mkdir()
    (tmp_path / "there" / "mine.txt").write_text("kept", encoding="utf-8")
    check_writable(tmp_path / "there" / "inside")
    assert [p.name for p in (tmp_path / "there").iterdir()] == ["mine.txt"]
    check_writable(tmp_path / "there")
    assert [p.name for p in (tmp_path / "there").iterdir()] == ["mine.txt"]


def test_a_file_refused_during_a_run_is_said_in_plain_words(ws, live, tmp_path):
    profile = profile_for(live, tmp_path, name="refused", stages=("download", "test_refused"))
    with pytest.raises(RunFailed) as caught:
        ws.run(profile)
    failure = caught.value
    assert (failure.batch, failure.stage) == ("cats", "test_refused")
    assert isinstance(failure.__cause__, PermissionError)
    text = str(failure)
    assert str(tmp_path / "cats" / "held.png") in text
    assert "refused" in text and "another program" in text.lower()
    assert "PermissionError" not in text and "Errno" not in text


# ---------------------------------------------------------------------- images


def test_the_resize_stage_takes_exactly_what_landed(ws, tmp_path):
    pyvips = pytest.importorskip("pyvips")

    cdn = FakeCdn()
    frame = ws.collect(Query(ratings={"safe"}, require="cat", max_score=40)).df
    for row in frame.select("md5", "file_ext").iter_rows(named=True):
        image = pyvips.Image.black(40, 30, bands=3) + [30, 140, 90]
        cdn.add(
            f"{row['md5']}.{row['file_ext']}",
            image.cast("uchar").write_to_buffer(f".{row['file_ext']}"),
        )
    with CdnServer(cdn) as server:
        profile = profile_for(
            server,
            tmp_path,
            name="resized",
            batches={"cats": "require=cat"},
            stages=("resize", "download", "tag_files"),
            download=DownloadOptions(
                verify_md5=False, cdn=CdnLayout(base_url=server.base_url), verify_size=False
            ),
            images=ImagePolicy(max_short_side=15, ext="webp", output_dir="small"),
        )
        report = ws.run(profile)
    assert report.ok, report.describe()
    small = tmp_path / "small" / "cats"
    assert files_in(small) == {
        "1.webp",
        "1.txt",
        "3.webp",
        "3.txt",
        "8.webp",
        "8.txt",
        "12.webp",
        "12.txt",
    }
    assert pyvips.Image.new_from_file(str(small / "8.webp")).height == 15
    # The sidecar came along with its image.
    assert (small / "8.txt").read_text(encoding="utf-8") == (tmp_path / "cats" / "8.txt").read_text(
        encoding="utf-8"
    )


def test_a_resized_file_counts_as_already_there(ws, tmp_path):
    """Resized in place, an original no longer matches the database's size; its resized
    file, at the size the policy gives it, is what shows it was saved."""
    pyvips = pytest.importorskip("pyvips")

    cdn = FakeCdn()
    frame = ws.collect(Query(ratings={"safe"}, require="cat", max_score=40)).df
    for row in frame.select(
        "md5", "file_ext", "image_width", "image_height", "file_size"
    ).iter_rows(named=True):
        image = pyvips.Image.black(row["image_width"], row["image_height"], bands=3)
        body = (image + [30, 140, 90]).cast("uchar").write_to_buffer(f".{row['file_ext']}")
        # Padded to the recorded size, so the downloader verifies it as the original.
        cdn.add(f"{row['md5']}.{row['file_ext']}", body + b"\0" * (row["file_size"] - len(body)))

    def run(short):
        profile = profile_for(
            server,
            tmp_path,
            name="kept",
            batches={"cats": "require=cat"},
            stages=("download", "resize"),
            history=HistoryOptions(skip_obtained=False),
            images=ImagePolicy(max_short_side=short, delete_original=True),
        )
        report = ws.run(profile)
        assert report.ok, report.describe()
        return report["cats"].stages["download"].counts()

    with CdnServer(cdn) as server:
        # 1920x1080, 1000x1000 and 500x500 are resized; 400x400 is left as it came.
        assert run(450) == {"ok": 4}
        assert pyvips.Image.new_from_file(str(tmp_path / "cats" / "1.jpg")).height == 450
        assert run(450) == {"skipped": 4}
        (tmp_path / "cats" / "8.png").unlink()
        assert run(450) == {"ok": 1, "skipped": 3}
        # A new size makes them again: 1920x1080 and 1000x1000 to 900, and 500x500 is
        # now kept as it came, so its original is fetched again.
        assert run(900) == {"ok": 3, "skipped": 1}
    assert pyvips.Image.new_from_file(str(tmp_path / "cats" / "8.png")).width == 500
    assert pyvips.Image.new_from_file(str(tmp_path / "cats" / "1.jpg")).height == 900


# --------------------------------------------------------------- the profile


def test_shared_criteria_lie_under_each_batch():
    profile = Profile(
        name="nature",
        query=Query(min_score=100, ratings={"safe"}),
        batches={"forest": Query(require="forest"), "sky": {"require": "sky", "min_score": 200}},
    )
    queries = profile.compile_queries()
    assert queries["forest"].min_score == 100 and queries["sky"].min_score == 200
    assert queries["sky"].ratings == frozenset({"safe"})
    assert profile.batch_dest("sky") == "sky"


def test_pool_criteria_apply_to_every_batch():
    from boorulab import PoolQuery

    profile = Profile(
        name="series", pool_query=PoolQuery(categories={"series"}), batches={"cats": "require=cat"}
    )
    query = profile.compile_queries()["cats"]
    assert PoolQuery.model_validate(query.in_pool) == PoolQuery(categories={"series"})
    assert query.require == "cat"


def test_batch_names_must_be_folder_names():
    with pytest.raises(ValueError, match="folder name"):
        Profile(name="bad", batches={"a/b": "require=cat"})


def test_a_pipeline_saves_unless_it_holds_code(tmp_path):
    from boorulab.tagfiles import TagPipeline, map_tag, prefix

    declared = Profile(
        name="tagged", tag_pipeline=TagPipeline.default().then(prefix("@", category="artist"))
    )
    assert Profile.from_json(declared.to_json()) == declared

    coded = Profile(
        name="coded", tag_pipeline=TagPipeline.default().then(map_tag(lambda tag: tag.name))
    )
    with pytest.raises(ConfigError) as caught:
        coded.to_json()
    assert caught.value.field_path == ("tag_pipeline", "ops", 4)
    assert caught.value.input_value == "map_tag"
    with pytest.raises(ConfigError):
        coded.save(tmp_path / "profiles" / "coded.json")
    assert not (tmp_path / "profiles").exists()


def test_a_saved_profile_runs_from_its_path(ws, live, tmp_path):
    path = profile_for(live, tmp_path / "out", name="from_disk").save(tmp_path / "p.json")
    assert ws.plan(path).posts == 6
    assert ws.run(str(path)).ok


# --------------------------------------------------------------- R7: threads


def test_a_run_on_a_worker_thread_leaves_the_workspace_usable(ws, live, tmp_path):
    """A GUI runs the job on a worker while the person keeps browsing."""
    outcome: dict = {}

    def work():
        try:
            outcome["report"] = ws.run(profile_for(live, tmp_path, name="threaded"))
        except Exception as exc:  # pragma: no cover - reported below
            outcome["error"] = exc

    worker = threading.Thread(target=work)
    worker.start()
    sizes = [len(ws.collect(Query(max_score=n % 7 + 1))) for n in range(30)]
    worker.join(timeout=120)
    assert "error" not in outcome and outcome["report"].ok
    assert sizes[:7] == [len(ws.collect(Query(max_score=n + 1))) for n in range(7)]


# ------------------------------------------------------------------ the CLI


def test_boorulab_run_and_its_dry_run(ws, live, tmp_path, capsys):
    from boorulab.__main__ import main

    path = profile_for(live, tmp_path / "out", name="cli").save(tmp_path / "cli.json")
    root = str(ws.paths.root)
    assert main(["run", str(path), "--root", root, "--dry-run", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert [b["posts"] for b in plan["batches"]] == [4, 2]
    assert not (tmp_path / "out").exists()

    assert main(["run", str(path), "--root", root, "--plain"]) == 0
    printed = capsys.readouterr()
    assert "profile 'cli': 2 batches" in printed.out
    assert files_in(tmp_path / "out" / "dogs") == {"5.jpg", "5.txt", "11.jpg", "11.txt"}


def test_boorulab_run_reports_a_bad_profile_with_its_field(ws, tmp_path, capsys):
    from boorulab.__main__ import main

    path = Profile(name="typo", batches={"dogs": "require=dgo"}).save(tmp_path / "t.json")
    assert main(["run", str(path), "--root", str(ws.paths.root)]) == 2
    err = capsys.readouterr().err
    assert "dgo" in err and "at batches.dogs.query.require" in err
    assert main(["run", str(tmp_path / "absent.json")]) == 2
    assert "profile init" in capsys.readouterr().err


def test_boorulab_profile_init_writes_a_profile_that_loads(tmp_path, capsys):
    from boorulab.__main__ import main

    path = tmp_path / "nature.json"
    assert main(["profile", "init", str(path)]) == 0
    profile = Profile.load(path)
    assert profile.name == "nature" and list(profile.batches) == ["forest", "sky"]
    assert profile.compile_queries()["sky"].min_score == 200
    assert main(["profile", "init", str(path)]) == 1  # will not overwrite
    assert main(["profile", "init", str(path), "--force", "--name", "other"]) == 0
    assert Profile.load(path).name == "other"


def test_a_run_the_disk_cannot_hold_is_refused_before_its_first_batch(
    ws, live, tmp_path, monkeypatch
):
    """The plan says so as an error, and the run stops before selecting anything --
    files already in the folder are credited, so only what cannot fit is refused."""
    import boorulab.paths as paths
    from boorulab.errors import NotEnoughSpaceError

    profile = profile_for(live, tmp_path / "out")
    needed = ws.plan(profile).bytes
    monkeypatch.setattr(paths, "free_space", lambda path: needed - 1)
    [space] = [d for d in ws.plan(profile).diagnostics if d.kind == "space"]
    assert space.severity == "error" and space.detail["needed"] == needed
    with pytest.raises(NotEnoughSpaceError, match="not enough space for this run"):
        ws.run(profile)
    assert not (tmp_path / "out").exists(), "nothing selected, recorded or fetched"
    (tmp_path / "out" / "cats").mkdir(parents=True)
    (tmp_path / "out" / "cats" / "kept.bin").write_bytes(b"x" * 10)
    assert (
        ws.plan(
            profile.model_copy(
                update={"download": profile.download.model_copy(update={"check_free_space": False})}
            )
        ).diagnostics
        == []
    )
    ws.run(profile)  # the folder holds enough to make up the difference: on to the download
