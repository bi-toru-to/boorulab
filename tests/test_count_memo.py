"""A count asked again is answered without a scan.

What matters: the same query counts once; a list edited, the caches cleared or the
database loaded again counts afresh; the memo stays bounded; and a frame the filter
cache already holds for exactly a query's steps answers its count without a scan.
"""

from __future__ import annotations

import threading
import time

import pytest

import boorulab.workspace.querying as querying
from boorulab import Query, Workspace
from boorulab.db import build_database
from boorulab.lists import PostLists

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    root = tmp_path_factory.mktemp("count_memo_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


@pytest.fixture()
def scans(ws, monkeypatch):
    """The queries ``collect.count`` was run for, from a cold memo."""
    ws.clear_caches()
    calls: list[Query] = []
    real = querying.count

    def counting(base, query, ctx):
        calls.append(query)
        return real(base, query, ctx)

    monkeypatch.setattr(querying, "count", counting)
    return calls


def test_a_repeated_count_does_not_scan_again(ws, scans):
    first = ws.count(Query(require="cat"))
    assert ws.count(Query(require="cat")) == first  # an equal query, built anew
    assert len(scans) == 1
    ws.count(Query(require="cat", min_score=2))
    assert len(scans) == 2


def test_clearing_the_caches_counts_afresh(ws, scans):
    ws.count(Query(require="cat"))
    ws.clear_caches()
    ws.count(Query(require="cat"))
    ws.load_db()
    ws.count(Query(require="cat"))
    assert len(scans) == 3


def test_editing_a_list_counts_afresh(ws, scans, tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    lists = PostLists()
    ids = ws.page(Query(sort_by="id_asc"), 0, 3).posts.ids()
    lists.add("grow", ids[:1])
    assert ws.count(Query(in_lists=("grow",))) == 1
    assert ws.count(Query(in_lists=("grow",))) == 1
    time.sleep(0.02)  # a later modification time, even on a coarse clock
    lists.add("grow", ids[1:3])
    assert ws.count(Query(in_lists=("grow",))) == 3
    assert len(scans) == 2


def test_the_memo_stays_bounded(ws, scans, monkeypatch):
    monkeypatch.setattr(querying, "_COUNTS_KEPT", 3)
    for score in range(6):
        ws.count(Query(min_score=score))
    assert len(ws._count_memo) == 3
    ws.count(Query(min_score=5))  # among the newest: kept
    ws.count(Query(min_score=0))  # the oldest: let go
    assert len(scans) == 7


def test_a_frame_the_cache_holds_answers_the_count(ws, scans):
    query = Query(require="cat")
    collected = ws.collect(query)
    assert ws.count(query) == collected.df.height
    assert ws.count(Query(require="cat", top_n=1)) == 1
    assert scans == []


def test_a_count_does_not_wait_for_a_collect(ws, scans):
    """While another thread holds the filter cache, the count scans instead."""
    ws.collect(Query(require="cat"))
    ws._count_memo.clear()
    with ws.cache._lock:
        result: list[int] = []
        worker = threading.Thread(target=lambda: result.append(ws.count(Query(require="cat"))))
        worker.start()
        worker.join(timeout=30)
    assert result and len(scans) == 1
