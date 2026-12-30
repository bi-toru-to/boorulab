"""One change at a time to a ledger, whichever program or thread makes it.

A ledger is the only record of what was saved, and nothing can rebuild it. So these tests
put real processes in each other's way (``ledger_worker.py``), and count the rows after.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl
import pytest

from boorulab import Workspace, paths
from boorulab import history as history_module
from boorulab.errors import StateError
from boorulab.history import ON_DISK, UNFINISHED, History
from boorulab.paths import atomic_write, write_parquet_atomic

from .ledger_worker import posts

WINDOWS = sys.platform == "win32"


class Worker:
    """Another BooruLab, in a process of its own, that does as it is told."""

    def __init__(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("ledger_worker.py"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=os.environ | {"POLARS_MAX_THREADS": "1"},
        )

    def send(self, line: str) -> None:
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def answer(self):
        return json.loads(self.process.stdout.readline())

    def close(self) -> None:
        self.process.kill()
        self.process.communicate()


@pytest.fixture(scope="module")
def workers():
    started = [Worker() for _ in range(3)]
    yield started
    for worker in started:
        worker.close()


def start(workers, *jobs) -> list[Worker]:
    """Have a worker do each job, all beginning at one signal, once all are ready."""
    busy = workers[: len(jobs)]
    for worker, job in zip(busy, jobs, strict=True):
        worker.send(json.dumps(job, default=str))
    assert [worker.answer() for worker in busy] == ["ready"] * len(jobs)
    for worker in busy:
        worker.send("")
    return busy


def together(workers, *jobs) -> list:
    """What each job, all done at once, came to. No job may have failed."""
    answers = [worker.answer() for worker in start(workers, *jobs)]
    assert [a["error"] for a in answers if "error" in a] == []
    return [a["result"] for a in answers]


def ids(history: History, run: str) -> list[int]:
    return history.frame().filter(pl.col("run") == run)["id"].sort().to_list()


# ------------------------------------------------------------- changes made at once


def test_programs_recording_at_once_lose_no_row(workers, tmp_path):
    ledger = tmp_path / "nature.parquet"
    jobs = [
        {"do": "record", "path": ledger, "run": run, "first": first, "times": 25}
        for run, first in (("a", 0), ("b", 1000), ("c", 2000))
    ]
    assert together(workers, *jobs) == [50, 50, 50]
    history = History(ledger)
    assert len(history) == 150
    for run, first in (("a", 0), ("b", 1000), ("c", 2000)):
        assert ids(history, run) == list(range(first, first + 50))
    assert history.frame()["recorded_at"].is_sorted()  # "the oldest first", still


def test_threads_recording_at_once_lose_no_row(tmp_path):
    ledger = tmp_path / "nature.parquet"
    ready = threading.Barrier(4)

    def save(n: int) -> None:
        ready.wait()
        for i in range(15):
            History(ledger).record(posts([n * 1000 + i]), run=str(n))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(save, range(4)))
    history = History(ledger)
    for n in range(4):
        assert ids(history, str(n)) == [n * 1000 + i for i in range(15)]


def test_programs_recording_into_different_ledgers_of_one_folder(workers, tmp_path):
    ws = Workspace(tmp_path)
    names = ["birds", "nature", "reference-sheets"]
    jobs = [
        {"do": "record", "path": ws.history(n).path, "run": n, "first": 0, "times": 10}
        for n in names
    ]
    together(workers, *jobs)
    assert [ids(ws.history(n), n) for n in names] == [list(range(20))] * 3
    assert ws.histories() == names  # and no lock file among them


@pytest.mark.parametrize("change", ["finish", "forget", "relabel", "clear"])
def test_a_change_while_another_program_records(workers, tmp_path, change):
    """The rows recorded meanwhile all stay, and the change itself isn't undone."""
    ledger = tmp_path / "h.parquet"
    history = History(ledger)
    old = list(range(1, 21))
    for i in old:
        run = f"old {i}" if change == "relabel" else "old"
        history.record(posts([i]), run=run, unfinished=change == "finish")
    recording = {"do": "record", "path": ledger, "run": "new", "first": 1000, "times": 40}
    job = {
        "finish": {"ids": old},
        "forget": {"ids": old},
        "relabel": {"runs": [f"old {i}" for i in old]},
        "clear": {"times": 20},
    }[change]
    recorded, changed = together(workers, recording, {"do": change, "path": ledger, **job})
    new = list(range(1000, 1000 + recorded))
    if change == "clear":
        assert changed == 0, "rows from before a clear came back"
        left = ids(history, "new")
        assert left == new[len(new) - len(left) :]  # all since the last clear
        assert ids(history, "old") == []
        return
    assert changed == len(old)
    assert ids(history, "new") == new
    if change == "finish":
        assert UNFINISHED not in history.summary() and ids(history, "old") == old
    elif change == "forget":
        assert ids(history, "old") == []
    else:
        assert ids(history, "moved") == old


def test_a_reader_sees_a_whole_ledger_every_time(workers, tmp_path):
    """The app's History screen, read again and again while two saves record. A reader
    that opened the file twice would meet two ledgers."""
    ledger, done = tmp_path / "h.parquet", tmp_path / "done"
    History(ledger).record(posts([1, 2]), run="a")
    reader, *writers = start(
        workers,
        {"do": "read", "path": ledger, "until": done},
        {"do": "record", "path": ledger, "run": "a", "first": 1000, "times": 40},
        {"do": "record", "path": ledger, "run": "b", "first": 2000, "times": 40},
    )
    wrote = [worker.answer() for worker in writers]
    done.touch()
    seen = reader.answer()["result"]
    assert wrote == [{"result": 80}] * 2
    assert seen["wrong"] == [] and seen["times"] > 10
    assert len(History(ledger)) == 162


# ------------------------------------------------------------------- the lock itself


def test_a_program_killed_during_a_change_holds_nobody_up(tmp_path):
    ledger = tmp_path / "h.parquet"
    history = History(ledger)
    history.record(posts([1, 2]), run="a")
    before = ledger.read_bytes()
    victim = Worker()
    try:
        (busy,) = start([victim], {"do": "hold", "path": ledger})
        assert busy.answer() == "holding"
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(history_module, "LOCK_WAIT", 0.2)
            with pytest.raises(StateError):  # it does hold the lock
                history.record(posts([3]), run="a")
    finally:
        victim.close()
    assert ledger.read_bytes() == before
    started = time.monotonic()
    history.record(posts([3]), run="a")
    assert time.monotonic() - started < 2
    assert ids(history, "a") == [1, 2, 3]


def test_a_lock_file_left_behind_blocks_nothing(tmp_path):
    (tmp_path / ".lock").write_text("left by a program that died")
    history = History(tmp_path / "h.parquet")
    history.record(posts([1]))
    history.record(posts([2]))
    assert history.obtained() == [1, 2]


def test_a_lock_that_stays_held_is_said_so(tmp_path, monkeypatch):
    from boorulab.file_lock import locked

    history = History(tmp_path / "h.parquet")
    history.record(posts([1, 2]), run="a")
    before = history.path.read_bytes()
    monkeypatch.setattr(history_module, "LOCK_WAIT", 0.2)
    changes = [
        lambda: history.record(posts([3])),
        lambda: history.finish(posts([1]), run="a"),
        lambda: history.forget([1]),
        lambda: history.relabel("a", "b"),
        history.clear,
    ]
    with locked(tmp_path / ".lock", wait=0):
        for change in changes:
            with pytest.raises(StateError, match="another BooruLab is writing it") as caught:
                change()
            assert str(history.path) in str(caught.value)
        assert history.obtained() == [1, 2]  # reading waits for nobody
    assert history.path.read_bytes() == before
    assert history.forget([1]) == 1


def test_a_lock_file_only_readable_still_locks(tmp_path):
    """Another user's, in a folder both save into."""
    from boorulab.file_lock import LockTimeoutError, locked

    path = tmp_path / ".lock"
    path.touch()
    path.chmod(0o444)
    try:
        with locked(path, wait=0):
            with pytest.raises(LockTimeoutError):
                with locked(path, wait=0.05):
                    pass
        with locked(path, wait=0):
            pass
    finally:
        path.chmod(0o644)


def test_a_folder_that_takes_no_lock_file_is_not_said_to_lack_one(tmp_path, monkeypatch):
    """A record from before there were lock files, in a folder this user may only read. A
    change said ".lock: no such file", not that the folder is closed to them."""
    from boorulab import file_lock

    def refuse(path, mode="r"):
        if mode == "a+b":
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return open(path, mode)

    history = History(tmp_path / "h.parquet")
    history.record(posts([1]))
    (tmp_path / ".lock").unlink()
    monkeypatch.setattr(file_lock, "open", refuse, raising=False)
    monkeypatch.setattr(paths, "BLOCKED_WAIT", 0.0)
    history.record(posts([2]))  # as far as the lock goes: here the write itself may
    assert history.obtained() == [1, 2] and not (tmp_path / ".lock").exists()


def refuse_locks(monkeypatch, code: int) -> None:
    """Have the system answer every lock with this error."""

    def refuse(*args):
        raise OSError(code, os.strerror(code))

    if WINDOWS:
        monkeypatch.setattr("msvcrt.locking", refuse)
    else:
        monkeypatch.setattr("fcntl.flock", refuse)


@pytest.mark.parametrize("name", ["ENOLCK", "ENOTSUP", "EOPNOTSUPP", "ENOSYS", "EINVAL"])
def test_a_disk_without_locks_still_saves(tmp_path, monkeypatch, name):
    from boorulab.api.site_exports import _Lock

    refuse_locks(monkeypatch, getattr(errno, name))
    history = History(tmp_path / "h.parquet")
    history.record(posts([1, 2]), run="a", unfinished=True)
    assert history.finish(posts([1, 2]), run="a") == 2
    assert history.forget([1]) == 1 and history.relabel("a", "b") == 1
    assert ids(history, "b") == [2]
    history.clear()
    assert not history.exists
    with _Lock(tmp_path) as lock:  # nor does a download of export files stop there
        assert lock.path.exists()
    assert not lock.path.exists()


# -------------------------------------------------------- a file another program has open


def writes(target: Path) -> dict:
    """The three ways a file is put in another's place."""

    def plain() -> None:
        with atomic_write(target) as handle:
            handle.write(b"new")

    return {
        "atomic_write": plain,
        "write_parquet_atomic": lambda: write_parquet_atomic(posts([2]), target),
        "record": lambda: History(target).record(posts([2])),
    }


@pytest.mark.skipif(not WINDOWS, reason="an open file is in nobody's way here")
@pytest.mark.parametrize("way", ["atomic_write", "write_parquet_atomic", "record"])
def test_a_file_open_elsewhere_for_a_moment_is_replaced(tmp_path, way):
    target = tmp_path / "h.parquet"
    History(target).record(posts([1]))
    before = target.read_bytes()
    handle = open(target, "rb")  # as an antivirus or an indexer does
    closing = threading.Timer(0.3, handle.close)
    closing.start()
    try:
        writes(target)[way]()
    finally:
        closing.join()
    assert target.read_bytes() != before
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("way", ["atomic_write", "write_parquet_atomic", "record"])
def test_a_file_that_stays_blocked_is_an_error_and_leaves_nothing(tmp_path, monkeypatch, way):
    target = tmp_path / "h.parquet"
    History(target).record(posts([1]))
    before = target.read_bytes()
    monkeypatch.setattr(paths, "BLOCKED_WAIT", 0.1, raising=False)
    if not WINDOWS:  # there, nothing but the folder's permissions stops a rename

        def refuse(*args):
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(os, "replace", refuse)
    with open(target, "rb"):
        with pytest.raises(PermissionError):
            writes(target)[way]()
    assert target.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_two_threads_writing_one_file_each_leave_it_whole(tmp_path):
    """The app saves from several threads. Both wrote one temporary file, so the first to
    finish put the other's half of a file in place, or failed."""
    target = tmp_path / "settings.json"

    def write_whole() -> None:
        with atomic_write(target) as handle:
            handle.write(b"all of the second")

    with ThreadPoolExecutor(1) as other, atomic_write(target) as first:
        first.write(b"half of the first, ")
        other.submit(write_whole).result(timeout=30)
        assert target.read_bytes() == b"all of the second"
        first.write(b"and the rest")
    assert target.read_bytes() == b"half of the first, and the rest"
    assert not list(tmp_path.glob("*.tmp"))


# ------------------------------------------------------------------- making nothing


def test_reading_makes_nothing(tmp_path):
    """A workspace on a read-only disk still opens, and still shows its records."""
    folder = tmp_path / "history"
    missing = History(folder / "none.parquet")
    assert missing.obtained() == [] and missing.summary() == {} and len(missing) == 0
    assert missing.ids_in("a", ON_DISK).to_list() == []
    # Nor do the changes that find no ledger to change.
    missing.clear()
    assert missing.finish(posts([1])) == 0 and missing.forget([1]) == 0
    assert missing.relabel("a", "b") == 0
    assert not folder.exists()

    history = History(folder / "h.parquet")
    history.record(posts([1, 2]), run="a")
    (folder / ".lock").unlink(missing_ok=True)
    folder.chmod(0o555)  # what stops a new file there, but on Windows
    try:
        assert history.obtained() == [1, 2] and history.runs() == ["a"]
        assert history.ids_in("a", ON_DISK).len() == 2
        assert [p.name for p in folder.iterdir()] == ["h.parquet"]
    finally:
        folder.chmod(0o755)
