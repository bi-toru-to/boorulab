"""The ComfyUI node pack's files, checked without ComfyUI: every node has its help page,
every template uses nodes that exist and searches that read, says in its note what it
shows and needs, and has its picture; and the pack's pages link only to what is there."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from boorulab import syntax
from boorulab.sites import get_site

PACK = Path(__file__).resolve().parent.parent / "comfyui"
NODE_IDS = re.findall(r'node_id="(BooruLab\w+)"', (PACK / "nodes.py").read_text(encoding="utf-8"))
TEMPLATES = sorted((PACK / "example_workflows").glob("*.json"))
#: ComfyUI's own nodes the templates use.
CORE = {"PreviewAny", "PreviewImage", "MarkdownNote", "LoadImageTextDataSetFromFolder"}


def test_every_node_has_a_help_page():
    assert len(NODE_IDS) >= 7
    missing = [n for n in NODE_IDS if not (PACK / "web" / "docs" / f"{n}.md").is_file()]
    assert not missing, f"no help page: {missing}"


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.stem)
def test_a_template_uses_real_nodes_and_readable_searches(path):
    workflow = json.loads(path.read_text(encoding="utf-8"))
    types = {node["type"] for node in workflow["nodes"]}
    assert types <= set(NODE_IDS) | CORE, types - set(NODE_IDS) - CORE
    for node in workflow["nodes"]:
        for value in node.get("widgets_values") or []:
            if isinstance(value, str) and value.startswith("rating:"):
                # Whichever site the node is set to: its first site may not be e621.
                for site in ("e621", "danbooru", "gelbooru"):
                    assert syntax.parse(value, get_site(site)).ok, (value, site)


#: What every template's note says, in this order.
NOTE_LINES = ("**Shows:**", "**Set first:**", "**Makes:**", "**Needs:**")


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.stem)
def test_a_template_has_its_note_and_its_picture(path):
    workflow = json.loads(path.read_text(encoding="utf-8"))
    notes = [n for n in workflow["nodes"] if n["type"] == "MarkdownNote"]
    assert len(notes) == 1
    text = notes[0]["widgets_values"][0]
    assert text.startswith(f"## {path.stem}\n")
    found = [text.find(line) for line in NOTE_LINES]
    assert -1 not in found and found == sorted(found), "Shows, Set first, Makes, Needs"
    # ComfyUI's template browser shows <name>.jpg beside <name>.json.
    picture = path.with_suffix(".jpg")
    assert picture.is_file(), "scripts/make_comfyui_pictures.py draws it"
    assert picture.read_bytes()[:3] == b"\xff\xd8\xff"
    # The pack's nodes take their colours from the page (the Look setting), not the file.
    coloured = [n["type"] for n in workflow["nodes"] if n["type"] in NODE_IDS and "color" in n]
    assert not coloured


def test_every_picture_belongs_to_a_template():
    pictures = {p.stem for p in (PACK / "example_workflows").glob("*.jpg")}
    assert pictures == {p.stem for p in TEMPLATES}


def test_the_diagram_is_the_one_the_script_draws():
    import importlib.util

    script = PACK.parent / "scripts" / "make_comfyui_pictures.py"
    spec = importlib.util.spec_from_file_location("make_comfyui_pictures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    drawn = module.diagram().render()
    assert (PACK / "docs" / "img" / "nodes.svg").read_text(encoding="utf-8") == drawn
    # Every node is named in it, as ComfyUI shows it.
    names = re.findall(
        r'display_name="([^"]+) \(BooruLab\)"', (PACK / "nodes.py").read_text("utf-8")
    )
    assert len(names) == len(NODE_IDS)
    assert not [name for name in names if name not in drawn]


@pytest.mark.parametrize(
    "page", sorted(PACK.rglob("*.md")), ids=lambda p: p.relative_to(PACK).as_posix()
)
def test_a_page_of_the_pack_links_to_files_that_exist(page):
    text = page.read_text(encoding="utf-8")
    targets = re.findall(r'\]\(([^)#\s]+)[^)]*\)|src="([^"]+)"', text)
    local = [a or b for a, b in targets if not (a or b).startswith(("http://", "https://"))]
    missing = [target for target in local if not (page.parent / target).exists()]
    assert not missing


def test_the_stylesheet_names_every_class_the_page_script_uses():
    script = (PACK / "web" / "boorulab.js").read_text(encoding="utf-8")
    css = (PACK / "web" / "boorulab.css").read_text(encoding="utf-8")
    used = set(re.findall(r"""["'` .](boorulab-[a-z-]*[a-z])""", script))
    assert len(used) >= 12
    assert not sorted(name for name in used if f".{name}" not in css)
