"""The Tags and History screens' operations: a tag in full, checking a prompt, export
files, and the records saves keep -- read, turned into post lists, forgotten.
"""

from __future__ import annotations

import time

import polars as pl
import pytest

from boorulab.db import build_database
from boorulab.service import Service, ServiceError

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("tags_history")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture()
def svc(root, tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    service = Service({"main": root}, config_dir=tmp_path / "config")
    yield service
    service.close()


def wait(svc, job):
    for _ in range(400):
        current = svc.jobs.get(job["id"])
        if current.state not in ("queued", "running"):
            return current
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def test_a_tag_in_full(svc):
    tag = svc.call("tag", {"name": "cat"})
    assert tag["known"] and tag["post_count"] > 0 and tag["category"] == "species"
    missing = svc.call("tag", {"name": "catt"})
    assert not missing["known"] and "cat" in [s["name"] for s in missing["suggestions"]]


def test_a_prompt_is_checked_and_cleaned(svc):
    r = svc.call("prompt_check", {"text": "cat, (outdoors:1.2), catt, cat"})
    problems = {t["text"]: t["problem"] for t in r["terms"]}
    assert problems["catt"] == "unknown"
    assert r["cleaned"] == "cat, (outdoors:1.2)"
    assert r["fixed"].startswith("cat, (outdoors:1.2)")
    assert {s["name"] for s in r["syntaxes"]} >= {"comfyui", "a1111"}


def test_tags_are_exported_for_other_tools(svc, tmp_path):
    target = tmp_path / "out" / "tags.csv"
    job = wait(
        svc, svc.call("tags_export", {"kind": "autocomplete", "path": str(target), "min_count": 1})
    )
    assert job.state == "done", job.error
    assert target.exists() and "cat" in target.read_text(encoding="utf-8")
    with pytest.raises(ServiceError, match="whole path"):
        svc.call("tags_export", {"kind": "autocomplete", "path": "relative.csv"})
    with pytest.raises(ServiceError, match="categories"):
        svc.call("tags_export", {"kind": "wildcards", "path": str(tmp_path / "wild")})


def _record(svc, name):
    """A ledger with two folders: in 'a' posts 1 and 2 landed and 3 failed; in 'b'
    post 1 landed."""
    from datetime import datetime

    from boorulab.history import SCHEMA

    rows = pl.DataFrame(
        {
            "id": [1, 2, 3, 1],
            "md5": [None] * 4,
            "status": ["ok", "ok", "failed", "ok"],
            "run": ["a", "a", "a", "b"],
            "recorded_at": [datetime(2026, 1, 1)] * 4,
        },
        schema=SCHEMA,
    )
    ledger = svc.workspace().history(name)
    ledger._write(rows)
    return ledger


def test_records_are_read_folder_by_folder(svc):
    _record(svc, "kept")
    record = next(r for r in svc.call("histories") if r["name"] == "kept")
    runs = {r["run"]: r for r in record["runs"]}
    assert (runs["a"]["selected"], runs["a"]["obtained"], runs["a"]["unobtained"]) == (3, 2, 1)
    assert runs["a"]["failed"] == 1 and runs["b"]["obtained"] == 1


def test_a_record_becomes_a_post_list(svc):
    _record(svc, "kept")
    r = svc.call(
        "history_list", {"name": "kept", "run": "a", "which": "unobtained", "list": "retry"}
    )
    assert r["added"] == 1
    assert svc.call("count", {"query": {"in_lists": ["retry"]}})["count"] == 1
    with pytest.raises(ServiceError, match="no posts"):
        svc.call(
            "history_list", {"name": "kept", "run": "b", "which": "unobtained", "list": "none"}
        )


def test_forgetting_one_folder_keeps_the_others(svc):
    ledger = _record(svc, "kept")
    assert svc.call("history_forget", {"name": "kept", "run": "a"})["forgotten"] == 3
    assert ledger.frame()["run"].to_list() == ["b"], "post 1 stays recorded in folder b"
    assert svc.call("history_forget", {"name": "kept"})["forgotten"] == 1
    assert not ledger.exists
    with pytest.raises(ServiceError, match="no record"):
        svc.call("history_forget", {"name": "kept"})
