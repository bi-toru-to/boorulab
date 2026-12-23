"""The ComfyUI nodes, loaded from the pack's files against stub ComfyUI modules: each
declares a schema ComfyUI can read, asks BooruLab what its inputs say, and turns the
answer into its outputs -- or into a message on the node. No ComfyUI, no BooruLab
process: the bridge's answers are given here."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
from pathlib import Path

import pytest

from .comfy_stubs import load_pack, stub_comfy_api

PACK_INIT = Path(__file__).resolve().parent.parent / "comfyui" / "__init__.py"
NODES_FILE = Path(__file__).resolve().parent.parent / "comfyui" / "nodes.py"


@pytest.fixture()
def pack(tmp_path, monkeypatch):
    stub_comfy_api(monkeypatch)
    pack, _routes = load_pack(tmp_path, monkeypatch)
    assert Path(pack.__file__) == PACK_INIT
    folder_paths = sys.modules["folder_paths"]
    folder_paths.is_within_directory = lambda base, target: (
        os.path.commonpath([os.path.abspath(base), os.path.abspath(target)])
        == os.path.abspath(base)
    )
    return pack


@pytest.fixture()
def nodes(pack, monkeypatch):
    spec = importlib.util.spec_from_file_location(f"{pack.__name__}.nodes", NODES_FILE)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


class Bridge:
    """Answers by operation name, and remembers what was asked."""

    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def __call__(self, name, args):
        self.asked.append((name, args))
        return self.answers[name]


def test_every_node_declares_a_schema(nodes):
    ids = []
    for node in nodes.NODES:
        schema = node.define_schema()
        ids.append(schema.node_id)
        assert schema.category == nodes.CATEGORY and schema.display_name
        assert all(getattr(i, "args", None) for i in schema.inputs)
    assert len(set(ids)) == len(ids) and all(i.startswith("BooruLab") for i in ids)


def test_the_extension_offers_every_node(pack, nodes):
    extension = asyncio.run(pack.comfy_entrypoint())
    assert asyncio.run(extension.get_node_list()) == sys.modules[f"{pack.__name__}.nodes"].NODES


def test_a_search_node_passes_posts_on(nodes, monkeypatch):
    bridge = Bridge(select={"posts": [{"id": 1}, {"id": 2}], "count": 9, "notes": []})
    monkeypatch.setattr(nodes, "_call", bridge)
    out = nodes.Posts.execute("main", "cat", 2, 0)
    assert out.values == ({"db": "main", "text": "cat", "posts": [{"id": 1}, {"id": 2}]}, 9)
    out = nodes.SiteSearch.execute("e621", "cat", 2, "oldest")
    assert out.values[0]["db"] == "live:e621" and out.values[1] == 2
    assert bridge.asked[-1] == (
        "select",
        {"db": "live:e621", "text": "cat", "limit": 2, "order": "oldest"},
    )


def test_following_the_app_needs_a_search_there(nodes, monkeypatch):
    monkeypatch.setattr(nodes, "_call", Bridge(shared_search={"revision": 3}))
    assert nodes.Posts.fingerprint_inputs(follow_app=True) == 3
    with pytest.raises(nodes.NodeError, match="not searched anything"):
        nodes.Posts.execute("main", "", 1, 0, follow_app=True)


def test_tags_become_prompts_with_the_nodes_options(nodes, monkeypatch):
    bridge = Bridge(post_texts={"texts": [{"text": "cat, solo"}]})
    monkeypatch.setattr(nodes, "_call", bridge)
    posts = {"db": "main", "posts": [{"id": 1}]}
    out = nodes.TagsToPrompt.execute(posts, "a1111", True, True, "tagme, *_(artwork)", "by ", False)
    assert out.values == (["cat, solo"],)
    options = bridge.asked[0][1]["options"]
    assert options["escape"] == "a1111" and options["prefixes"] == {"artist": "by "}
    assert options["remove_tags"] == ["tagme", "*_(artwork)"]
    with pytest.raises(nodes.NodeError, match="no posts came in"):
        nodes.TagsToPrompt.execute({"db": "main", "posts": []}, "none", True, True, "", "", False)


def test_a_prompt_check_reports_each_unknown_term(nodes, monkeypatch):
    monkeypatch.setattr(
        nodes,
        "_call",
        Bridge(
            prompt_check={
                "cleaned": "cat",
                "fixed": "cat, kitty",
                "summary": "1 unknown tag",
                "terms": [
                    {"text": "kitten", "problem": "unknown", "suggestions": [{"name": "kitty"}]},
                    {"text": "cat"},
                ],
            }
        ),
    )
    out = nodes.CheckPrompt.execute("cat, kitten", "main", "comfyui", "closest real tag")
    prompt, report = out.values
    assert report.splitlines() == ["1 unknown tag", "kitten: unknown (closest: kitty)"]
    assert out.ui.text == report
    assert nodes.CheckPrompt.validate_inputs("") == "choose a database"


def test_a_collection_saves_only_into_comfyuis_input(nodes, tmp_path):
    assert nodes.SaveCollection.validate_inputs("main/walks", "walks") is True
    assert nodes.SaveCollection.validate_inputs("walks", "walks") == "choose a collection"
    for outside in ("", "..", str(tmp_path)):
        said = nodes.SaveCollection.validate_inputs("main/walks", outside)
        # The refusal says why, and where a folder elsewhere can be saved.
        assert "loaders read only from there" in said and "BooruLab app" in said


def test_every_input_and_output_explains_itself(nodes):
    silent = [
        f"{schema.node_id}.{getattr(item, 'display_name', None) or item.args[0]}"
        for schema in (node.define_schema() for node in nodes.NODES)
        for item in [*schema.inputs, *schema.outputs]
        if not getattr(item, "tooltip", None)
    ]
    assert not silent, f"no tooltip: {silent}"


def test_a_run_says_what_it_found_under_the_node(nodes, monkeypatch):
    bridge = Bridge(select={"posts": [{"id": 1}, {"id": 2}], "count": 1204, "notes": []})
    monkeypatch.setattr(nodes, "_call", bridge)
    assert nodes.Posts.execute("main", "cat", 2, 0).ui == {
        "boorulab_summary": ["2 of 1,204 posts", "main"],
        "boorulab_warn": [False],
    }
    assert nodes.Posts.execute("main", "cat", 2, 8).ui["boorulab_summary"][1] == "from 9"
    assert nodes.SiteSearch.execute("e621", "cat", 2, "oldest").ui["boorulab_summary"] == [
        "2 posts",
        "e621, oldest first",
    ]
    monkeypatch.setattr(nodes, "_call", Bridge(select={"posts": [], "count": 0}))
    assert nodes.Posts.execute("main", "nothing_has_this", 2, 0).ui == {
        "boorulab_summary": ["no posts", "main"],
        "boorulab_warn": [True],
    }
    monkeypatch.setattr(nodes, "_call", Bridge(post_texts={"texts": [{"text": "cat"}]}))
    out = nodes.TagsToPrompt.execute(
        {"db": "main", "posts": [{"id": 1}]}, "a1111", True, True, "", "", False
    )
    assert out.ui["boorulab_summary"] == ["1 prompt", "for a1111"]


def test_following_the_app_needs_no_database_chosen(nodes):
    assert nodes.Posts.validate_inputs("") == "choose a database"
    assert nodes.Posts.validate_inputs("", follow_app=True) is True
    assert nodes.Posts.validate_inputs("main") is True


def test_loading_pictures_says_how_many_and_what_was_left_out(nodes, monkeypatch):
    files = [
        {"id": 1, "path": "a.png", "ext": "png", "reason": None},
        {"id": 2, "path": None, "ext": "swf", "reason": "flash"},
    ]
    monkeypatch.setattr(nodes, "_fetch", lambda posts, rows, variant, fallback=None: files)
    monkeypatch.setattr(nodes.pictures, "load", lambda path: (f"image {path}", f"mask {path}"))
    said = []
    monkeypatch.setattr(nodes, "_notice", lambda message, severity="info": said.append(severity))
    out = nodes.LoadImages.execute({"db": "main", "posts": [{"id": 1}, {"id": 2}]}, "sample")
    assert out.values == (["image a.png"], ["mask a.png"], {"db": "main", "posts": [{"id": 1}]}, 1)
    assert out.ui == {"boorulab_summary": ["1 picture", "1 left out"], "boorulab_warn": [True]}
    assert said == ["warn"]
