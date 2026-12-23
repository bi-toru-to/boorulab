"""The selected/obtained ledger.

The distinction under test throughout: "what I wanted" and "what I got" are different
records. Keeping only the first and using it as a skip-list would mean a post that
failed every source was never attempted again.
"""

from __future__ import annotations

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.download import DownloadReport
from boorulab.history import IN_FOLDER, ON_DISK, UNFINISHED, History

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("history_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def report_for(ids: list[int], statuses: list[str]) -> DownloadReport:
    return DownloadReport(
        df=pl.DataFrame(
            {
                "id": pl.Series(ids, dtype=pl.UInt32),
                "status": statuses,
                "path": ["" for _ in ids],
                "bytes": pl.Series([0] * len(ids), dtype=pl.UInt64),
                "url": ["" for _ in ids],
                "reason": ["" for _ in ids],
            }
        ),
        requested=len(ids),
    )


# ----------------------------------------------------------------- the distinction


def test_selected_and_obtained_are_different_records(tmp_path):
    """The correction. Wanting four posts and getting two must leave both facts."""
    history = History(tmp_path / "nature.parquet")
    history.record(report_for([1, 2, 3, 4], ["ok", "skipped", "missing", "failed"]))

    assert history.selected() == [1, 2, 3, 4]
    assert history.obtained() == [1, 2]
    assert history.unobtained() == [3, 4]


def test_the_retry_list_keeps_failures_until_they_succeed(tmp_path):
    """A list of everything wanted, used as a skip-list, would skip failures forever.

    Here the failed post stays in unobtained() until an attempt actually succeeds, and
    then leaves without history being rewritten.
    """
    history = History(tmp_path / "h.parquet")
    history.record(report_for([7, 8], ["ok", "missing"]), run="first")
    assert history.unobtained() == [8]

    history.record(report_for([8], ["ok"]), run="retry")
    assert history.unobtained() == []
    assert history.obtained() == [7, 8]


def test_one_folders_saved_ids_are_read_without_the_rest(tmp_path):
    """``ids_in`` answers what the whole frame filtered would, for one run only."""
    history = History(tmp_path / "h.parquet")
    assert history.ids_in("first", ON_DISK).to_list() == []  # no ledger yet
    history.record(report_for([7, 8, 9], ["ok", "failed", "skipped"]), run="first")
    history.record(report_for([7, 10], ["ok", "ok"]), run="second")
    assert sorted(history.ids_in("first", ON_DISK).to_list()) == [7, 9]
    assert sorted(history.ids_in("second", ON_DISK).to_list()) == [7, 10]
    assert history.ids_in("third", ON_DISK).to_list() == []


def test_a_file_is_unfinished_until_the_save_says_it_is_done(tmp_path):
    """A file that landed is not "obtained" while steps are still to run for it: a save
    stopped there must be taken up again, not left out as saved before."""
    history = History(tmp_path / "h.parquet")
    landed = report_for([1, 2, 3, 4], ["ok", "skipped", "missing", "cancelled"])
    history.record(landed, run="folder", unfinished=True)
    assert history.summary() == {"cancelled": 1, "missing": 1, UNFINISHED: 2}
    assert history.obtained() == [] and history.ids_in("folder", ON_DISK).to_list() == []
    assert sorted(history.ids_in("folder", IN_FOLDER).to_list()) == [1, 2]  # its own files

    assert history.finish(landed, run="folder") == 2
    # Completed, not added to: as the downloader reported it, one row a post.
    assert history.summary() == {"cancelled": 1, "missing": 1, "ok": 1, "skipped": 1}
    assert history.obtained() == [1, 2] and len(history) == 4
    assert history.finish(landed, run="folder") == 0  # nothing left to finish


def test_finishing_a_save_leaves_an_earlier_stopped_one_as_it_was(tmp_path):
    """Only the latest unfinished row of a post is completed, and only in its folder:
    the record of the save that stopped stays what happened."""
    history = History(tmp_path / "h.parquet")
    history.record(report_for([1, 2], ["ok", "ok"]), run="folder", unfinished=True)  # stopped
    history.record(report_for([1], ["ok"]), run="elsewhere", unfinished=True)  # stopped too
    again = report_for([1, 2], ["skipped", "skipped"])
    history.record(again, run="folder", unfinished=True)
    assert history.finish(again, run="folder") == 2
    assert history.summary() == {"skipped": 2, UNFINISHED: 3}
    assert sorted(history.ids_in("folder", ON_DISK).to_list()) == [1, 2]
    assert history.ids_in("elsewhere", ON_DISK).to_list() == []


def test_a_postset_records_intent_not_outcome(ws, tmp_path):
    history = History(tmp_path / "h.parquet")
    posts = ws.collect(Query(min_score=1))
    history.record(posts, run="planning")

    assert history.summary() == {"selected": len(posts)}
    # Wanted, but nothing has been obtained yet -- so everything is still to do.
    assert history.obtained() == []
    assert set(history.unobtained()) == set(posts.ids())


def test_recording_a_selection_then_a_run_keeps_both(ws, tmp_path):
    """The full loop: plan, download, and be able to answer either question after."""
    history = History(tmp_path / "h.parquet")
    posts = ws.collect(Query(min_score=1)).head(4)
    history.record(posts, run="plan")
    wanted = posts.ids()

    history.record(report_for(wanted[:2], ["ok", "ok"]), run="run-1")

    assert set(history.selected()) == set(wanted)
    assert history.obtained() == wanted[:2]
    assert set(history.unobtained()) == set(wanted[2:])
    assert history.runs() == ["plan", "run-1"]


def test_a_saved_post_keeps_its_md5(ws, tmp_path):
    """A download's rows carry no md5; the post's selected row does, and it's the same
    picture. So what landed on disk can be looked up by md5."""
    history = History(tmp_path / "h.parquet")
    posts = ws.collect(Query(min_score=1)).head(3)
    history.record(posts, run="folder")
    ids = posts.ids()
    history.record(report_for(ids, ["ok", "skipped", "failed"]), run="folder")

    md5_of = dict(posts.df.select("id", "md5").iter_rows())
    assert history.md5s(ON_DISK) == [md5_of[ids[0]], md5_of[ids[1]]]
    on_disk = history.frame().filter(pl.col("status") != "selected")
    assert on_disk["md5"].null_count() == 0


def test_an_older_ledger_reads_its_saved_md5s(ws, tmp_path):
    """A ledger written before download rows kept their md5 still answers by md5, and
    keeps its format."""
    from boorulab import formats
    from boorulab.history import LEDGER_FORMAT

    history = History(tmp_path / "h.parquet")
    posts = ws.collect(Query(min_score=1)).head(2)
    ids = posts.ids()
    old = pl.concat(
        [
            posts.df.select(
                pl.col("id").cast(pl.UInt32), pl.col("md5"), pl.lit("selected").alias("status")
            ),
            pl.DataFrame(
                {"id": ids, "md5": [None, None], "status": ["ok", "ok"]},
                schema={"id": pl.UInt32, "md5": pl.String, "status": pl.String},
            ),
        ]
    ).with_columns(
        pl.lit("folder").alias("run"),
        pl.lit(None, dtype=pl.Datetime("us")).alias("recorded_at"),
    )
    old.write_parquet(history.path, metadata={formats.KEY: str(LEDGER_FORMAT)})

    assert set(history.md5s(ON_DISK)) == set(posts.md5s())


def test_saved_folders_give_the_md5_of_each_saved_post(ws, tmp_path):
    """The extension API: each post on disk in a folder comes with its md5."""
    from boorulab.saved_files import saved_folders

    folder = tmp_path / "saved"
    folder.mkdir()
    ledger = ws.history("md5s")
    posts = ws.collect(Query(min_score=1)).head(2)
    ledger.record(posts, run=folder.as_posix())
    ledger.record(report_for(posts.ids(), ["ok", "ok"]), run=folder.as_posix())
    try:
        (saved,) = [s for s in saved_folders(ws) if s.ledger == "md5s"]
        want = posts.df.select(pl.col("id").cast(pl.Int64), "md5").sort("id")
        assert saved.posts.to_dicts() == want.to_dicts()
    finally:
        ledger.clear()


# --------------------------------------------------------------- feeding back in


def test_the_ledger_closes_the_loop_through_queries(ws, tmp_path):
    history = History(tmp_path / "h.parquet")
    everything = ws.collect(Query(min_score=1))
    got = everything.ids()[:3]
    history.record(report_for(got, ["ok"] * 3))

    # Incremental: skip what is already on disk.
    remaining = ws.collect(Query(min_score=1, skip_ids=history.obtained()))
    assert not (set(remaining.ids()) & set(got))
    assert len(remaining) == len(everything) - len(got)

    # Reproduce a past selection exactly.
    again = ws.collect(Query(only_ids=history.selected()))
    assert set(again.ids()) == set(got)


def test_skip_ids_accepts_the_ledger_directly(ws, tmp_path):
    """No str() dance: history returns ints and the filter takes them."""
    history = History(tmp_path / "h.parquet")
    history.record(report_for(ws.collect(Query()).ids()[:2], ["ok", "ok"]))
    kept = ws.collect(Query(skip_ids=history.obtained()))
    assert not (set(kept.ids()) & set(history.obtained()))


# --------------------------------------------------------------------- mechanics


def test_appending_preserves_earlier_rows(tmp_path):
    history = History(tmp_path / "h.parquet")
    assert history.record(report_for([1], ["ok"])) == 1
    assert history.record(report_for([2], ["ok"])) == 1
    assert len(history) == 2
    assert history.selected() == [1, 2]


def test_a_missing_ledger_reads_as_empty(tmp_path):
    history = History(tmp_path / "never_written.parquet")
    assert not history.exists
    assert history.selected() == [] and history.obtained() == []
    assert history.unobtained() == [] and history.summary() == {}
    assert len(history) == 0


def test_forget_lets_a_post_be_selected_again(tmp_path):
    history = History(tmp_path / "h.parquet")
    history.record(report_for([1, 2, 3], ["ok"] * 3))
    assert history.forget([2]) == 1
    assert history.obtained() == [1, 3]


def test_recording_nothing_is_a_no_op(ws, tmp_path):
    history = History(tmp_path / "h.parquet")
    assert history.record(DownloadReport.empty()) == 0
    assert not history.exists


def test_a_bad_source_is_refused_clearly(tmp_path):
    history = History(tmp_path / "h.parquet")
    with pytest.raises(TypeError, match="PostSet"):
        history.record(["not", "a", "postset"])


def test_the_workspace_names_its_ledgers(ws):
    """Separate names keep separate skip-lists, so two recipes need not share one."""
    first, second = ws.history("alpha"), ws.history("beta")
    assert first.path != second.path
    # Constructing one touches nothing (R1).
    assert not first.exists

    first.record(report_for([1], ["ok"]))
    assert "alpha" in ws.histories()
    assert second.obtained() == []
    first.clear()


def test_history_survives_a_reopened_workspace(ws):
    ws.history("persisted").record(report_for([11, 12], ["ok", "missing"]))
    reopened = Workspace(ws.paths.root).load_db()
    ledger = reopened.history("persisted")
    assert ledger.obtained() == [11]
    assert ledger.unobtained() == [12]
    ledger.clear()
