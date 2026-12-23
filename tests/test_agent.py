"""Tools for language models, the MCP server that offers them, and ``boorulab tool``.

On the fixture database: each tool's short answer agrees with the operation under it, a
search term that cannot be read is refused, saving is hidden unless allowed and runs only
with its plan's confirmation and the user's yes, and the server speaks the protocol --
version agreement, tool listing, errors as results, elicitation -- on stdio.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from boorulab.db import build_database
from boorulab.mcp_server import PROTOCOLS, McpServer
from boorulab.service import Service
from boorulab.service.agent import TOOLS, ToolContext, ToolError, run_tool, tools

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("agent")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture()
def svc(root, tmp_path):
    service = Service({"main": root}, config_dir=tmp_path / "config")
    yield service
    service.close()


# --------------------------------------------------------------------------- tools


def test_every_tool_says_what_it_answers():
    for spec in TOOLS:
        assert len(spec.help) > 40, spec.name
        schema = spec.schema()
        assert schema["type"] == "object" and "title" not in schema
        for key, prop in schema.get("properties", {}).items():
            assert prop.get("description"), f"{spec.name}.{key}"
    names = [t.name for t in TOOLS]
    assert names[0] == "sources"  # listed as registered: the first to reach for first
    assert {t.name for t in tools()} == {t.name for t in TOOLS if not t.writes}
    assert {"save_posts", "run_collection", "cancel_job"} <= {t.name for t in TOOLS if t.writes}


def test_answers_agree_with_the_operations(svc):
    search = "cat rating:safe"
    query = svc.call("parse", {"text": search})["query"]
    counted = run_tool(svc, "count_posts", {"search": search, "explain": True})
    assert counted["count"] == svc.call("count", {"query": query})["count"]
    assert counted["steps"][-1]["left"] == counted["count"]

    found = run_tool(
        svc, "find_posts", {"search": search + " order:score", "limit": 2, "tags": True}
    )
    assert found["count"] == counted["count"] and len(found["posts"]) == 2
    first = found["posts"][0]
    assert {"id", "rating", "score", "page", "tags"} <= set(first)
    assert "cat" in first["tags"].split(", ")

    post = run_tool(svc, "get_post", {"id": first["id"]})
    assert "cat" in " ".join(post["tags"].values()).split()

    top = run_tool(svc, "top_tags", {"search": search, "limit": 3})
    assert top["posts"] == counted["count"] and top["tags"][0]["share"].endswith("%")
    assert isinstance(run_tool(svc, "related_tags", {"search": search})["tags"], list)
    described = run_tool(svc, "describe_posts", {"search": search})
    assert described["ratings"] == [{"name": "safe", "count": counted["count"]}]

    syntax = run_tool(svc, "search_syntax", {})
    assert {"name": "safe", "letter": "s"} in syntax["ratings"]
    assert "order:score" in syntax["orders"]
    assert run_tool(svc, "sources", {})["databases"][0]["name"] == "main"


def test_sources_say_what_each_database_holds_and_what_answers(svc):
    """A model took a 2,000-post Danbooru sample for all of Danbooru, and asked
    count_posts of a live source: sources said neither how many posts a database holds
    until it was opened, nor what a live source answers (the MCP check of 2026-12-15)."""
    said = run_tool(svc, "sources", {})  # before anything opened the database
    assert said["databases"][0]["posts"] == svc.call("count", {"query": {}})["total"]
    assert "a live source answers search_syntax, find_posts and get_post only" in said["notes"][0]


def test_what_a_live_source_answers_is_what_is_said_of_it(svc):
    """sources and each refusal said a live source answers find_posts and get_post only,
    and search_syntax, which says how its site's searches are written, answers too; and
    find_tags and check_prompt refused in the app's words, "Keep these… fetches its posts
    into one", a button no chat has (the check of 2026-12-16 and its testers' chats)."""
    assert run_tool(svc, "search_syntax", {"db": "live:danbooru"})["site"] == "danbooru"
    for name, arguments in (
        ("count_posts", {"search": "cat"}),
        ("top_tags", {"search": "cat"}),
        ("find_tags", {"text": "cat"}),
        ("check_prompt", {"text": "cat"}),
        ("plan_save", {"search": "cat", "folder": "x"}),
    ):
        with pytest.raises(ToolError, match="answers search_syntax, find_posts and get_post"):
            run_tool(svc, name, {"db": "live:danbooru", **arguments})


def test_a_prompts_loras_and_keywords_are_not_tags_to_check(svc):
    """check_prompt listed <lora:...> and BREAK as issues with nothing to say of them
    (the MCP check of 2026-12-15)."""
    said = run_tool(
        svc,
        "check_prompt",
        {"text": "<lora:foxstyle:0.8>, cat, BREAK, nosuchtag_x", "syntax": "a1111"},
    )
    assert [issue["text"] for issue in said["issues"]] == ["nosuchtag_x"]


def test_a_prompt_with_a_lora_is_read_as_one_that_loads_it(svc):
    """With no syntax named, ComfyUI's own, <lora:...> was still an unknown tag: the fix
    above passed it only when the model named a1111 (the check of 2026-12-16)."""
    text = "<lora:foxstyle:0.8>, cat, BREAK, embedding:foo, nosuchtag_x"
    said = run_tool(svc, "check_prompt", {"text": text})
    assert [issue["text"] for issue in said["issues"]] == ["nosuchtag_x"]
    assert (
        said["summary"]
        == run_tool(svc, "check_prompt", {"text": text, "syntax": "a1111"})["summary"]
    )
    assert "a1111" in said["notes"][0] and "<lora:foxstyle:0.8>" in said["notes"][0]
    # ComfyUI's own reading when asked for: there it is words, and no tag, and the
    # answer says how ComfyUI loads a LoRA (the review of 2026-12-16: it said nothing).
    own = run_tool(svc, "check_prompt", {"text": text, "syntax": "comfyui"})
    assert own["issues"][0]["text"] == "<lora:foxstyle:0.8>"
    assert own["notes"][0].startswith("comfyui reads <lora:foxstyle:0.8> as words")
    assert "LoRA node" in own["notes"][0]
    assert "notes" not in run_tool(svc, "check_prompt", {"text": "cat, 1 < 2, nosuchtag_x"})
    assert "notes" not in run_tool(svc, "check_prompt", {"text": "cat", "syntax": "comfyui"})
    assert "LoRAs (<lora:...>) and embeddings in a1111" in TOOLS.get("check_prompt").help


def test_a_live_source_that_is_not_there_is_named_among_those_that_are(svc):
    """The answer ended with registering a site in a recipe, which no chat can do (the
    MCP check of 2026-12-15)."""
    with pytest.raises(ToolError) as refused:
        run_tool(svc, "find_posts", {"db": "live:nosuchsite"})
    said = str(refused.value)
    assert said.startswith("no live source named live:nosuchsite; there are live:")
    assert "live:e621" in said and "register" not in said


def test_a_job_asked_to_stop_says_so_until_it_has(svc):
    """cancel_job answered "running", and so did job_status after it; a run stopped
    before its download did not say it saved nothing (the MCP check of 2026-12-15)."""
    import threading
    import time

    hold = threading.Event()

    def work(reporter, cancel):
        hold.wait(10)
        return {"batches": [{"name": "cats", "dest": "out", "selected": 5, "stages": {}}]}

    job = svc.jobs.start("save", "a save", work)
    stopped = run_tool(svc, "cancel_job", {"id": job.id}, writes=True)
    assert stopped["state"] == "stopping" and stopped["next"].startswith("it stops")
    assert run_tool(svc, "job_status", {"id": job.id})["state"] == "stopping"
    assert run_tool(svc, "job_status", {})["jobs"][0]["state"] == "stopping"
    hold.set()
    deadline = time.monotonic() + 10
    while job.state != "cancelled" and time.monotonic() < deadline:
        time.sleep(0.01)
    done = run_tool(svc, "job_status", {"id": job.id})
    assert done["state"] == "cancelled"
    assert done["result"] == [{"batch": "cats", "folder": "out", "posts": 5, "saved": 0}]


def test_find_tags_offers_close_spellings_for_a_typo(svc):
    """find_tags found nothing holding "landscpae" and said nothing more, while a search
    with it was refused with suggestions (the MCP check of 2026-12-15)."""
    said = run_tool(svc, "find_tags", {"text": "landscpae"})
    assert said["tags"] == [] and said["did_you_mean"] == ["landscape"]
    assert "did_you_mean" not in run_tool(svc, "find_tags", {"text": "land"})


def test_tags_counted_on_a_sample_say_so(svc, monkeypatch):
    """related_tags gave a sample's counts as the search's -- 17,389 of 122,364 fox posts
    -- where top_tags said it counted a sample (the MCP check of 2026-12-15)."""
    import boorulab.related as related

    whole = run_tool(svc, "related_tags", {"search": ""})
    assert "notes" not in whole  # a search smaller than the sample is counted whole
    monkeypatch.setattr(related, "DEFAULT_SAMPLE", 8)
    for name in ("top_tags", "related_tags"):
        said = run_tool(svc, name, {"search": ""})
        assert said["posts"] > 8, name
        assert any(
            note.startswith("counted on a sample of ")
            and f" of the search's {said['posts']:,} posts" in note
            for note in said.get("notes", [])
        ), name


def test_posts_come_newest_first_when_the_search_names_no_order(svc):
    """As find_posts says: a database keeps its posts by score, which a model read as the
    newest when asked for the latest (the MCP check of 2026-12-15)."""

    def ids(search):
        return [
            p["id"] for p in run_tool(svc, "find_posts", {"search": search, "limit": 50})["posts"]
        ]

    assert ids("") == ids("order:date") != ids("order:score")
    assert ids("rating:safe") == ids("rating:safe order:date")
    # The operation under it, asked for no order, still gives the database's own.
    kept = [p["id"] for p in svc.call("select", {"limit": 50, "text": ""})["posts"]]
    assert kept != ids("") and sorted(kept) == sorted(ids(""))


def test_the_first_n_are_the_same_posts_for_every_tool(svc, tmp_path):
    """find_posts listed "rating:safe limit:3" newest first and plan_save took the
    database's first three for the same words, its best-scored: a user shown three posts
    who said "save those" got three others (the check of 2026-12-16)."""
    from boorulab.service.agent.answers import _query

    def shown(search):
        return [p["id"] for p in run_tool(svc, "find_posts", {"search": search})["posts"]]

    def planned(search):
        ctx = ToolContext(save_roots=(str(tmp_path),))
        plan = run_tool(svc, "plan_save", {"search": search, "folder": str(tmp_path / "x")}, ctx)
        return plan, [int(Path(e).stem) for e in plan["examples"]]

    newest, best = shown("limit:3"), shown("order:score limit:3")
    assert len(newest) == 3 and newest != best  # else the fixture cannot tell them apart
    plan, ids = planned("limit:3")
    assert ids == newest
    assert any("newest first, as find_posts lists them" in n for n in plan["notes"])
    plan, ids = planned("order:score limit:3")
    assert ids == best and "notes" not in plan
    # The other tools read the search the same way, and one with no "first N" as before.
    assert _query(svc, None, "cat limit:3")[0]["sort_by"] == "date_desc"
    assert _query(svc, None, "cat order:score limit:3")[0]["sort_by"] == "score_desc"
    assert _query(svc, None, "cat") == (svc.call("parse", {"text": "cat"})["query"], [])
    listed = run_tool(svc, "top_tags", {"search": "limit:3", "limit": 50})
    assert listed["posts"] == 3
    assert (
        listed["tags"]
        == run_tool(svc, "top_tags", {"search": "order:date limit:3", "limit": 50})["tags"]
    )


@pytest.mark.filterwarnings("ignore::boorulab.diagnostics.TagSlipWarning")
def test_a_rare_slip_is_named_by_find_tags_and_a_search(svc, monkeypatch):
    """find_tags gave sitting_on_the_ground, a tag on one post, with nothing more, and a
    search with it counted 0 with no note, where check_prompt named sitting_on_ground;
    a tester's model then guessed another tag (the review of 2026-12-16). Which tag is a
    slip is TagVocab.slips' (tests/test_workflow.py); here, that every tool says it."""
    from boorulab.db.tags import TagVocab

    meant = {"name": "artist_alpha", "category": "artist", "post_count": 1_500, "score": 1.0}
    monkeypatch.setattr(
        TagVocab, "slips", lambda self, name, n=3, rare_below=100: [meant] * (name == "artist_beta")
    )
    note = "'artist_beta' is a tag on 12 posts; 'artist_alpha' (1,500) may be what was meant"
    found = run_tool(svc, "find_tags", {"text": "artist beta"})
    assert found["exact"]["maybe_meant"] == ["artist_alpha"]
    assert found["notes"] == [
        "artist_beta is a tag on 12 posts; artist_alpha (1,500 posts) may be what was meant"
    ]
    assert run_tool(svc, "count_posts", {"search": "artist_beta"})["notes"] == [note]
    assert note in run_tool(svc, "find_posts", {"search": "artist_beta"})["notes"]
    assert "notes" not in run_tool(svc, "find_tags", {"text": "cat"})
    assert "notes" not in run_tool(svc, "count_posts", {"search": "cat"})


def test_a_shaping_step_is_not_said_to_take_the_newest(svc):
    """top_percent:0.1 got "its posts are taken newest first ... limit:N keeps the N
    newest", with no limit:N in it: a step ranks by its own measure (the review of
    2026-12-16)."""
    from boorulab.service.agent.answers import _query

    for search in ("cat top_percent:0.5", "limit_per:group=rating;n=2"):
        said = run_tool(svc, "count_posts", {"search": search})
        assert "notes" not in said, search
        assert _query(svc, None, search)[0].get("sort_by") is None
    assert "newest first" in run_tool(svc, "count_posts", {"search": "cat limit:2"})["notes"][0]


def test_search_syntax_lists_the_shaping_steps(svc):
    """A user asked for the top 10% by score, and the model, finding no step in
    search_syntax, made do with score cut-offs (the review of 2026-12-16)."""
    from boorulab.shaping import SHAPERS

    said = run_tool(svc, "search_syntax", {})
    steps = {step["name"]: step for step in said["steps"]}
    assert set(steps) == {spec.name for spec in SHAPERS}  # an extension's too
    assert "top_percent:0.1" in said["terms"] and "limit_per:group=artist;n=3" in said["terms"]
    assert steps["top_percent"]["settings"]["by"]["choices"][0] == "score"
    for step in said["steps"]:  # each is written as a search reads it
        parsed = svc.call("parse", {"text": f"cat {step['write']}"})
        assert not parsed["problems"] and parsed["query"]["shape"][0]["op"] == step["name"]


def test_tags_and_prompts_are_looked_up(svc):
    found = run_tool(svc, "find_tags", {"text": "ca"})
    assert "cat" in [t["name"] for t in found["tags"]]
    assert run_tool(svc, "find_tags", {"text": "cat"})["exact"]["name"] == "cat"
    checked = run_tool(svc, "check_prompt", {"text": "cat, catt, cat"})
    assert checked["ok"] is False
    problems = {i["text"]: i for i in checked["issues"]}
    assert "cat" in problems and problems["cat"].get("duplicate")
    assert "catt" in problems


def test_a_term_that_cannot_be_read_is_refused_not_dropped(svc):
    with pytest.raises(ToolError, match="correct or remove"):
        run_tool(svc, "count_posts", {"search": "cat rating:nonsense"})
    with pytest.raises(ToolError, match="limit"):
        run_tool(svc, "find_posts", {"limit": 0})
    with pytest.raises(ToolError, match="needs a database"):
        run_tool(svc, "count_posts", {"db": "live:e621", "search": "cat"})
    with pytest.raises(ToolError, match="no tool"):
        run_tool(svc, "nothing_like_it")


def test_a_save_stays_in_the_folders_allowed(svc, root, tmp_path):
    inside = run_tool(svc, "plan_save", {"search": "cat", "folder": "saved"})
    assert Path(inside["folder"]) == (root / "saved").resolve()
    for folder in (str(tmp_path / "elsewhere"), "../escape", str(root.parent)):
        with pytest.raises(ToolError, match="outside the folders"):
            run_tool(svc, "plan_save", {"search": "cat", "folder": folder})
    allowed = ToolContext(save_roots=(str(tmp_path),))
    plan = run_tool(svc, "plan_save", {"search": "cat", "folder": str(tmp_path / "out")}, allowed)
    assert Path(plan["folder"]) == (tmp_path / "out").resolve()


def test_saving_needs_permission_its_plan_and_a_yes(svc, tmp_path, monkeypatch):
    args = {"search": "cat", "folder": str(tmp_path / "out"), "tag_files": True, "resize_to": 512}
    roots = ToolContext(save_roots=(str(tmp_path),))
    plan = run_tool(svc, "plan_save", args, roots)
    assert plan["posts"] and plan["confirmation"] and plan["folder"].endswith("out")
    assert any(step.startswith("resize") for step in plan["steps"])

    with pytest.raises(ToolError, match="not allowed"):
        run_tool(svc, "save_posts", {**args, "confirmation": plan["confirmation"]}, roots)
    with pytest.raises(ToolError, match="plan it again"):
        run_tool(
            svc,
            "save_posts",
            {**args, "search": "dog", "confirmation": plan["confirmation"]},
            roots,
            writes=True,
        )

    started = []
    real = svc.call

    def call(name, payload=None):
        if name == "save":  # no download here: what the save would be asked
            started.append(payload)
            return {"id": 7, "title": "Save", "folder": payload["dest"]}
        return real(name, payload)

    monkeypatch.setattr(svc, "call", call)
    asked = []
    no = ToolContext(
        ask=lambda message: asked.append(message) or False, save_roots=(str(tmp_path),)
    )
    said_no = run_tool(
        svc, "save_posts", {**args, "confirmation": plan["confirmation"]}, no, writes=True
    )
    assert said_no["started"] is False and not started
    assert said_no["reason"].startswith("the user answered no") and said_no["question"] == asked[0]
    assert asked[0].startswith(f"Save {plan['posts']} posts")

    went = run_tool(
        svc, "save_posts", {**args, "confirmation": plan["confirmation"]}, roots, writes=True
    )
    assert went["started"] and went["job"] == 7
    assert started[0]["tag_files"] is True
    assert started[0]["images"] == {"max_short_side": 512, "delete_original": True, "ext": "same"}


def test_a_collection_says_where_it_saves_before_the_user_is_asked(svc, monkeypatch):
    """A collection's plan gave no folder, so its run asked the user "... into None?"
    (the MCP check of 2026-12-15): one batch names its own folder, several the
    collection's."""
    svc.call("profile_new", {"template": "empty", "name": "where"})
    for batch, tag in (("cats", "cat"), ("dogs", "dog")):
        svc.call(
            "profile_add_batch", {"profile": "where", "batch": batch, "query": {"require": tag}}
        )
    home = Path(svc.call("profile", {"name": "where"})["folder"])
    one = run_tool(svc, "plan_collection", {"name": "where", "only": ["cats"]})
    assert one["posts"] and Path(one["folder"]) == home / "cats"
    every = run_tool(svc, "plan_collection", {"name": "where"})
    assert Path(every["folder"]) == home
    assert [Path(b["folder"]) for b in every["batches"]] == [home / "cats", home / "dogs"]

    real = svc.call
    monkeypatch.setattr(
        svc,
        "call",
        lambda name, payload=None: (
            {"id": 3, "title": "Run"} if name == "profile_run" else real(name, payload)
        ),
    )
    asked = []
    went = run_tool(
        svc,
        "run_collection",
        {"name": "where", "only": ["cats"], "confirmation": one["confirmation"]},
        ToolContext(ask=lambda message: asked.append(message) or True),
        writes=True,
    )
    assert went["started"] and asked == [
        f"Run where: {one['posts']:,} posts ({one['size']}) into {one['folder']}?"
    ]


# --------------------------------------------------------------------- the server


class Client:
    """The client side of an in-process session: what the server sent, by id."""

    def __init__(self, svc, writes=False, save_roots=()):
        self.lines: list[dict] = []
        self.arrived = threading.Condition()
        self.server = McpServer(svc, writes=writes, save_roots=save_roots, write=self._got)

    def _got(self, line: bytes) -> None:
        assert line.endswith(b"\n") and b"\n" not in line[:-1]
        with self.arrived:
            self.lines.append(json.loads(line))
            self.arrived.notify_all()

    def send(self, message: dict) -> None:
        self.server.receive(json.dumps({"jsonrpc": "2.0", **message}))

    def wait(self, test, timeout=30):
        with self.arrived:
            assert self.arrived.wait_for(lambda: any(test(m) for m in self.lines), timeout), (
                self.lines
            )
            return next(m for m in self.lines if test(m))

    def answer(self, id):
        return self.wait(lambda m: m.get("id") == id and "method" not in m)

    def ask(self, id, method, params=None):
        self.send({"id": id, "method": method, "params": params or {}})
        return self.answer(id)


def test_the_server_agrees_a_version_and_lists_reading_tools(svc):
    client = Client(svc)
    hello = client.ask(
        1,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    )
    assert hello["result"]["protocolVersion"] == "2025-06-18"
    assert hello["result"]["serverInfo"]["name"] == "boorulab"
    assert "plan_save" in hello["result"]["instructions"]
    client.send({"method": "notifications/initialized"})

    listed = client.ask(2, "tools/list")["result"]["tools"]
    names = {t["name"] for t in listed}
    assert "count_posts" in names and "save_posts" not in names
    count = next(t for t in listed if t["name"] == "count_posts")
    assert count["annotations"]["readOnlyHint"] is True and count["title"]
    assert count["inputSchema"]["properties"]["search"]["type"] == "string"

    unknown = Client(svc).ask(1, "initialize", {"protocolVersion": "1999-01-01"})
    assert unknown["result"]["protocolVersion"] == PROTOCOLS[0]
    old = Client(svc)
    old.ask(1, "initialize", {"protocolVersion": "2024-11-05"})
    assert "annotations" not in old.ask(2, "tools/list")["result"]["tools"][0]


def test_calls_answer_and_errors_are_results(svc):
    client = Client(svc)
    client.ask(1, "initialize", {"protocolVersion": "2025-06-18"})
    ok = client.ask(2, "tools/call", {"name": "count_posts", "arguments": {"search": "cat"}})[
        "result"
    ]
    assert ok["isError"] is False
    assert json.loads(ok["content"][0]["text"]) == ok["structuredContent"]
    assert ok["structuredContent"]["count"] > 0

    refused = client.ask(
        3, "tools/call", {"name": "count_posts", "arguments": {"search": "rating:nonsense"}}
    )
    assert refused["result"]["isError"] is True
    assert "correct or remove" in refused["result"]["content"][0]["text"]

    assert client.ask(4, "tools/call", {"name": "save_posts"})["error"]["code"] == -32602
    assert client.ask(5, "ping")["result"] == {}
    assert client.ask(6, "no/such")["error"]["code"] == -32601
    client.server.receive("{not json")
    assert client.wait(lambda m: m.get("error", {}).get("code") == -32700)


def test_a_fault_reaches_the_model_without_a_path(svc, monkeypatch):
    """What a tool says goes to the model's provider: an unexpected failure names its
    kind and reason, never a path on the user's computer."""
    import boorulab.mcp_server as mcp

    def broken(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "C:/Users/name/a.txt")

    monkeypatch.setattr(mcp, "run_tool", broken)
    client = Client(svc)
    client.ask(1, "initialize", {"protocolVersion": "2025-06-18"})
    said = client.ask(2, "tools/call", {"name": "count_posts", "arguments": {}})["result"]
    assert said["isError"] is True
    text = said["content"][0]["text"]
    assert text == "BooruLab failed: FileNotFoundError: No such file or directory"


def test_a_save_asks_the_user_through_the_client(svc, tmp_path, monkeypatch):
    """The user's no and a question the chat app closed unanswered are told apart: headless
    Claude Code closes every question at once, and the model then told its user they had
    said no to a question they never saw (the MCP check of 2026-12-15)."""
    real = svc.call
    monkeypatch.setattr(
        svc,
        "call",
        lambda name, payload=None: (
            {"id": 3, "title": "Save", "folder": payload["dest"]}
            if name == "save"
            else real(name, payload)
        ),
    )
    client = Client(svc, writes=True, save_roots=(str(tmp_path),))
    client.ask(
        1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {"elicitation": {}}}
    )
    args = {"search": "cat", "folder": str(tmp_path / "out")}
    plan = client.ask(2, "tools/call", {"name": "plan_save", "arguments": args})
    code = plan["result"]["structuredContent"]["confirmation"]

    answered = set()
    reasons = {}
    for id, action, started in ((3, "decline", False), (4, "cancel", False), (5, "accept", True)):
        client.send(
            {
                "id": id,
                "method": "tools/call",
                "params": {"name": "save_posts", "arguments": {**args, "confirmation": code}},
            }
        )
        question = client.wait(
            lambda m: m.get("method") == "elicitation/create" and m["id"] not in answered
        )
        assert question["params"]["message"].startswith("Save ")
        answered.add(question["id"])
        client.send({"id": question["id"], "result": {"action": action}})
        result = client.answer(id)["result"]["structuredContent"]
        assert result["started"] is started
        reasons[action] = result.get("reason")
    assert reasons["decline"].startswith("the user answered no to BooruLab's own question")
    assert reasons["cancel"].startswith("the chat app closed BooruLab's question without an answer")


def test_a_plan_where_saving_is_off_says_it_cannot_be_run(svc, tmp_path):
    """On a server that cannot save, a folder outside the database's was refused for the
    folder alone, and the model offered the user a save it could not do; and a model
    planned all 2,434 posts (8.8 GB) when the user wanted two, limit:N being told
    nowhere (the MCP check of 2026-12-15)."""
    from boorulab.mcp_server import instructions

    client = Client(svc)
    client.ask(1, "initialize", {"protocolVersion": "2025-06-18"})
    plan = client.ask(2, "tools/call", {"name": "plan_save", "arguments": {"folder": "out"}})
    said = plan["result"]["structuredContent"]
    assert said["posts"] > 0 and "confirmation" not in said
    assert said["saving"].startswith("not allowed on this server")
    outside = {"folder": str(tmp_path / "elsewhere")}
    refused = client.ask(3, "tools/call", {"name": "plan_save", "arguments": outside})
    assert refused["result"]["isError"] is True
    assert refused["result"]["content"][0]["text"].startswith(
        "saving is not allowed on this server, and "
    )
    assert "offer no save" in instructions(False)
    assert "limit:N" in instructions(True) and "limit:N" in TOOLS.get("plan_save").help
    # Where it can save, the plan is to be run.
    assert "confirmation" in run_tool(svc, "plan_save", {"folder": "out"})


def test_boorulab_mcp_speaks_on_stdout_only(root, tmp_path):
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
        "PYTHONIOENCODING": "utf-8",
    }
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "count_posts", "arguments": {"search": "cat"}},
        },
    ]
    done = subprocess.run(
        [sys.executable, "-m", "boorulab", "mcp", "--root", str(root), "--no-extensions"],
        input="".join(json.dumps(m) + "\n" for m in messages).encode(),
        capture_output=True,
        env=env,
        timeout=120,
    )
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    assert [m["id"] for m in lines] == [1, 2], done.stderr.decode()
    assert lines[1]["result"]["structuredContent"]["count"] > 0
    assert b"saving not offered" in done.stderr


# ------------------------------------------------------------------- the commands


def test_boorulab_tool_and_the_skill(root, tmp_path, capsys, monkeypatch):
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    assert (
        main(
            [
                "tool",
                "count_posts",
                "search=cat rating:safe",
                "explain=true",
                "--root",
                str(root),
                "--no-extensions",
            ]
        )
        == 0
    )
    answer = json.loads(capsys.readouterr().out)
    assert answer["count"] > 0 and answer["steps"]
    assert (
        main(
            [
                "tool",
                "count_posts",
                "search=rating:nonsense",
                "--root",
                str(root),
                "--no-extensions",
            ]
        )
        == 1
    )
    assert "correct or remove" in capsys.readouterr().err

    # Saving needs the user's --allow-save on the command itself, as on the server.
    assert (
        main(
            [
                "tool",
                "save_posts",
                "search=cat",
                "folder=saved",
                "confirmation=x",
                "--root",
                str(root),
                "--no-extensions",
            ]
        )
        == 1
    )
    assert "not allowed" in capsys.readouterr().err

    assert main(["tools"]) == 0
    listing = capsys.readouterr().out
    assert "save_posts  (saves files)" in listing

    assert main(["skill"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("---\nname: boorulab\n") and "plan_save" in text
    assert main(["skill", "--into", str(tmp_path / "skills")]) == 0
    written = tmp_path / "skills" / "boorulab" / "SKILL.md"
    assert written.read_text(encoding="utf-8") == text[:-1]  # print added a newline


@pytest.mark.parametrize("tool", sorted(t.name for t in TOOLS))
def test_a_tool_refuses_an_argument_it_does_not_take(svc, tool):
    """A model's call is untrusted: an argument a tool does not declare -- a misspelling,
    or ``path`` and ``root`` slipped in -- is refused, never ignored or passed on."""
    with pytest.raises(ToolError) as refused:
        run_tool(svc, tool, {"save_root": "C:/", "not_an_argument": 1}, writes=True)
    assert "not_an_argument" in str(refused.value) or "save_root" in str(refused.value)
