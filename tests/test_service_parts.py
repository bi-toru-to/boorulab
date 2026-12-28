"""The service's parts, each tested where it is defined: argument models, the query and
collection operations, the agent's reading and saving tools, jobs, the client
operations and the sources -- on the fixture database."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from boorulab.db import build_database
from boorulab.service import Service
from boorulab.service.agent import ToolContext, ToolError
from boorulab.service.agent.reading import _count_posts, _search_syntax
from boorulab.service.agent.saving import (
    _plan_words,
    _progress,
    _result_words,
    _save_folder,
    _save_payload,
)
from boorulab.service.agent.inputs import CountIn, DbIn, SaveIn
from boorulab.service.clients import MOST, SelectArgs, _select
from boorulab.service.jobs import Jobs, event_dict
from boorulab.service.ops.args import JobArgs, PageArgs, _first_error
from boorulab.service.ops.collections import _profile_path
from boorulab.service.ops.query import post_rows
from boorulab.service.sources import _site_row, _status
from boorulab.events import Progress
from boorulab.options.query import query_model
from boorulab.registry import POST

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("parts")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture()
def svc(root, tmp_path):
    service = Service({"main": root}, config_dir=tmp_path / "config")
    yield service
    service.close()


def test_argument_errors_name_the_field():
    with pytest.raises(ValidationError) as caught:
        PageArgs.model_validate({"offset": -1})
    assert _first_error(caught.value).startswith("offset: ")
    with pytest.raises(ValidationError) as caught:
        JobArgs.model_validate({})
    assert _first_error(caught.value).startswith("id: ")


def test_post_rows_are_what_a_grid_shows(svc):
    ws = svc.workspace("main")
    posts = ws.page(query_model(POST)(), 0, 3).posts
    rows = post_rows(ws.site, posts, "main")
    assert len(rows) == 3
    assert {"id", "md5", "thumbnail"} <= set(rows[0])
    assert post_rows(ws.site, posts.df.head(0), "main") == []


def test_a_collection_lives_beside_its_database(svc, root):
    path = _profile_path(svc, "main", "forest walks")
    assert path.suffix == ".json" and path.is_relative_to(root)


def test_reading_tools_answer_in_brief(svc):
    counted = _count_posts(svc, CountIn(db="main", search="rating:safe"), ToolContext())
    assert (
        counted["count"]
        == svc.call(
            "count",
            {
                "db": "main",
                "query": svc.call("parse", {"db": "main", "text": "rating:safe"})["query"],
            },
        )["count"]
    )
    assert counted["of"] >= counted["count"]
    syntax = _search_syntax(svc, DbIn(db="main"), ToolContext())
    assert syntax["metatags"] and "order:score" in syntax["orders"] and syntax["ratings"]


def test_a_save_goes_only_where_it_is_allowed(svc, root, tmp_path):
    inside = SaveIn(db="main", search="", folder="saved")
    assert _save_folder(svc, inside, ToolContext()) == (root / "saved").resolve()
    outside = SaveIn(db="main", search="", folder=str(tmp_path / "elsewhere"))
    with pytest.raises(ToolError, match="outside the folders"):
        _save_folder(svc, outside, ToolContext())
    allowed = ToolContext(save_roots=(str(tmp_path),))
    assert _save_folder(svc, outside, allowed) == (tmp_path / "elsewhere").resolve()


def test_save_words_are_short_and_plain():
    payload = _save_payload(SaveIn(db="main", search="", folder="x", resize_to=512))
    assert payload["images"]["max_short_side"] == 512 and payload["dest"] == "x"
    words = _plan_words(
        {
            "posts": 3,
            "bytes": 2_500_000,
            "output_dir": "x",
            "batches": [{"already_obtained": 1}],
            "stages": [],
        }
    )
    assert words["posts"] == 3 and words["left_out_as_saved_before"] == 1
    assert (
        _progress({"stage": "download", "done": 2, "total": 5, "unit": "posts"})
        == "download: 2 of 5 posts"
    )
    assert _progress(None) is None
    plan = {"posts": 3, "bytes": 0, "unsized": 3, "output_dir": "x", "batches": [], "stages": []}
    assert _plan_words(plan)["size"] == "unknown: the site gives no file sizes"
    some = _plan_words({**plan, "bytes": 2_500_000, "unsized": 1})["size"]
    assert some == "2.5 MB for those with a known size; the site gives no size for the other 1"
    done = _result_words(
        {
            "batches": [
                {
                    "name": "a",
                    "selected": 4,
                    "stages": {"download": {"counts": {"ok": 3, "failed": 1}}},
                }
            ]
        }
    )
    assert done == [{"batch": "a", "posts": 4, "saved": 3, "could_not_be_had": 1}]


def test_jobs_run_and_report_as_plain_data():
    import time

    jobs = Jobs(workers=1)
    heard = []
    stop = jobs.listen(heard.append)
    try:
        job = jobs.start("demo", "a demo", lambda reporter, cancel: {"answer": 42})
        deadline = time.monotonic() + 10
        while jobs.get(job.id).state in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.01)
        assert jobs.get(job.id).state == "done"
        assert jobs.get(job.id).result == {"answer": 42}
    finally:
        stop()
        jobs.shutdown()
    assert any(m.get("type") == "job" for m in heard)
    data = event_dict(Progress("download", 1, 4, "posts"))
    assert data["kind"] == "Progress" and data["done"] == 1


def test_select_reads_counts_and_pages(svc):
    got = _select(svc, SelectArgs(db="main", text="", limit=2))
    assert len(got["posts"]) == 2 and got["count"] == got["total"]
    with pytest.raises(ValidationError):
        SelectArgs(db="main", limit=MOST + 1)


def test_sources_describe_a_database_and_a_site(svc, root):
    status = _status(root)
    assert status["ready"] and "posts" in status["built"]
    row = _site_row(svc.site("main"))
    assert row["name"] == svc.site("main").name and "aliases" in row
