"""A build replaces the database whole or not at all (:mod:`boorulab.db.replacing`).

The failure these guard against: a rebuild that stopped while writing the posts used to
leave the first few score bands, and new tag ids beside old posts, and the database
loaded without a word.
"""

from __future__ import annotations

import logging

import polars as pl
import pytest

from boorulab import Workspace
from boorulab.db import build_database
from boorulab.db.append import append_export
from boorulab.db.replacing import recover, replacing
from boorulab.errors import DbNotFoundError
from boorulab.paths import DbPaths, write_parquet_atomic

from . import fixtures


def _built(root):
    exports = fixtures.write_all(root / "samples")
    build_database(root)
    return exports


def _snapshot(paths: DbPaths) -> dict[str, bytes]:
    """Every built file's bytes, by its place under ``db/``. The ledgers are not built."""
    return {
        p.relative_to(paths.db_dir).as_posix(): p.read_bytes()
        for p in sorted(paths.db_dir.rglob("*"))
        if p.is_file()
    }


class _DiskFullError(OSError):
    pass


def _fail_posts_writes(monkeypatch) -> None:
    """Make every write of a posts part fail, as a full disk would."""
    write = pl.DataFrame.write_parquet

    def failing(frame, file, *args, **kwargs):
        if getattr(file, "parent", None) is not None and file.parent.name == "posts":
            raise _DiskFullError(28, "No space left on device")
        return write(frame, file, *args, **kwargs)

    monkeypatch.setattr(pl.DataFrame, "write_parquet", failing)


def test_a_failed_rebuild_leaves_the_previous_database_as_it_was(tmp_path, monkeypatch):
    exports = _built(tmp_path)
    paths = DbPaths.of(tmp_path)
    before = _snapshot(paths)
    rows = Workspace(tmp_path).load_db().total_posts()
    # A new tags export renumbers every tag, so new tags beside old posts would be wrong.
    with exports["tags"].open("a", encoding="utf-8") as handle:
        handle.write("999,brand_new_tag,0,999999,2019-01-01 00:00:00.1,2026-01-01 00:00:00.1,f\n")
    _fail_posts_writes(monkeypatch)

    with pytest.raises(_DiskFullError):
        build_database(tmp_path, force=True)

    assert _snapshot(paths) == before
    assert not (paths.db_dir / ".previous").exists()
    assert Workspace(tmp_path).load_db().total_posts() == rows


def test_a_failed_first_build_leaves_no_database_to_load(tmp_path, monkeypatch):
    fixtures.write_all(tmp_path / "samples")
    _fail_posts_writes(monkeypatch)

    with pytest.raises(_DiskFullError):
        build_database(tmp_path)

    paths = DbPaths.of(tmp_path)
    assert not paths.tags.exists()
    assert not any(paths.db_dir.rglob("*.parquet"))
    with pytest.raises(DbNotFoundError):
        Workspace(tmp_path).load_db()


def test_a_build_killed_halfway_is_undone_when_the_database_is_next_opened(tmp_path, caplog):
    _built(tmp_path)
    paths = DbPaths.of(tmp_path)
    before = _snapshot(paths)
    rows = Workspace(tmp_path).load_db().total_posts()

    # What a killed process leaves: the replacement begun and never finished.
    stopped = replacing(paths)
    stopped.__enter__()
    for part in sorted(paths.posts.glob("*.parquet")):
        part.unlink()
    write_parquet_atomic(pl.DataFrame({"local_id": [0]}), paths.tags)
    write_parquet_atomic(pl.DataFrame({"x": [1]}), paths.db_dir / "added_by_the_build.parquet")
    pl.DataFrame({"id": [1]}).write_parquet(paths.posts / "part_0000.parquet")

    with caplog.at_level(logging.WARNING, logger="boorulab.db.replacing"):
        workspace = Workspace(tmp_path).load_db()

    assert workspace.total_posts() == rows
    assert _snapshot(paths) == before
    assert "did not finish" in caplog.text


def test_a_finished_build_leaves_nothing_set_aside(tmp_path):
    _built(tmp_path)
    build_database(tmp_path, force=True)
    assert not (DbPaths.of(tmp_path).db_dir / ".previous").exists()


def test_what_a_finished_build_left_set_aside_is_cleared_not_restored(tmp_path):
    _built(tmp_path)
    paths = DbPaths.of(tmp_path)
    leftover = paths.db_dir / ".previous" / "tags.parquet"
    leftover.parent.mkdir()
    leftover.write_bytes(b"superseded")
    before = paths.tags.read_bytes()

    assert recover(paths) is False

    assert not leftover.parent.exists()
    assert paths.tags.read_bytes() == before


def test_the_ledgers_are_never_touched(tmp_path, monkeypatch):
    _built(tmp_path)
    paths = DbPaths.of(tmp_path)
    ledger = paths.history("mine")
    ledger.parent.mkdir(parents=True)
    pl.DataFrame({"id": [1, 2]}).write_parquet(ledger)
    _fail_posts_writes(monkeypatch)

    with pytest.raises(_DiskFullError):
        build_database(tmp_path, force=True)

    assert pl.read_parquet(ledger)["id"].to_list() == [1, 2]


def test_a_failed_append_adds_nothing(tmp_path, monkeypatch):
    from boorulab import Query
    from boorulab.database_export import write_database_export

    _built(tmp_path)
    write_database_export(Workspace(tmp_path).load_db(), Query(), tmp_path / "export")
    paths = DbPaths.of(tmp_path)
    # Drop one post from the target so the append has something to add.
    kept = pl.read_parquet(paths.posts_glob).sort("id").slice(1)
    for part in paths.posts.glob("*.parquet"):
        part.unlink()
    kept.write_parquet(paths.posts / "part_0000.parquet")
    before = _snapshot(paths)
    _fail_posts_writes(monkeypatch)

    with pytest.raises(_DiskFullError):
        append_export(tmp_path, tmp_path / "export")

    assert _snapshot(paths) == before
