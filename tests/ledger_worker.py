"""A second BooruLab for ``test_file_lock.py``: a program that changes or reads a ledger
when told to, so the tests have real processes in each other's way.

It reads one JSON object a line -- ``{"do": name, ...}`` -- answers ``"ready"``, waits for
an empty line, does it, and answers with what came of it. The empty lines are what makes
several of these start together. One process serves many tests, since importing polars
takes about a second.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import polars as pl

from boorulab.history import ON_DISK, History


def posts(ids, status="ok") -> pl.DataFrame:
    return pl.DataFrame({"id": list(ids)}, schema={"id": pl.UInt32}).with_columns(
        pl.lit(status).alias("status")
    )


def record(path, run, first, times, rows=2):
    """Record ``times`` batches of ``rows`` new posts, one batch after another."""
    history = History(path)
    for n in range(times):
        start = first + n * rows
        history.record(posts(range(start, start + rows)), run=run)
    return times * rows


def finish(path, ids):
    return sum(History(path).finish(posts([i]), run="old") for i in ids)


def forget(path, ids):
    return sum(History(path).forget([i], run="old") for i in ids)


def relabel(path, runs):
    return sum(History(path).relabel(run, "moved") for run in runs)


def clear(path, times):
    """Clear the ledger again and again. Returns how many times a row that was there
    before was there after."""
    history, back = History(path), 0
    for _ in range(times):
        before = history.frame()["id"].max() or 0
        history.clear()
        after = history.frame()["id"].min()
        back += after is not None and after <= before
        time.sleep(0.01)
    return back


def read(path, until, rows=2):
    """Read the ledger as the History screen does until the file ``until`` is there.
    Returns how often, and what was wrong with what it read."""
    history, wrong, times, last = History(path), [], 0, 0
    while not Path(until).exists():
        try:
            height = history.frame().height
            if height < last or height % rows:
                wrong.append(f"{height} rows after {last}")
            last = height
            history.ids_in("a", ON_DISK)
        except BaseException as exc:  # a polars panic is no Exception
            wrong.append(f"{type(exc).__name__}: {exc}"[:200])
        times += 1
    return {"times": times, "wrong": wrong}


def hold(path):
    """Stop halfway through a change, holding the lock, until killed."""
    with History(path)._changing():
        Path(path).with_name("half.tmp").write_bytes(b"half a ledger")
        print(json.dumps("holding"), flush=True)
        time.sleep(600)


def main() -> None:
    for line in sys.stdin:
        job = json.loads(line)
        print(json.dumps("ready"), flush=True)
        sys.stdin.readline()
        try:
            answer = {"result": globals()[job.pop("do")](**job)}
        except BaseException as exc:
            answer = {"error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main()
