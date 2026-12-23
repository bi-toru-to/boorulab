"""Suggestions while a search is typed: every registered source answers, in order.

The search box asks with ``terms``: your aliases, then the search terms -- their names
as a word is begun, their values once the colon is typed -- then the tags. An
extension's source joins them with no core edit, is listed in the catalog, and is
taken back if its extension fails; a source that fails while asked is skipped. Without
``terms`` (the Tags screen, the agents, ComfyUI) only aliases and tags answer, as before.
"""

from __future__ import annotations

import pytest

from boorulab.db import build_database
from boorulab.extensions import load_extensions
from boorulab.service import Service
from boorulab.suggest import SUGGESTERS, Suggester, register_suggester

from . import fixtures

EXTENSION = """
from boorulab.suggest import Suggester, register_suggester

BOORULAB_EXTENSION = {"name": "Painters", "api": 1}

def painters(ctx):
    if ctx.word.startswith("by "):
        return []
    return [{"name": "painter_" + ctx.word, "category": "artist", "note": "made up",
             "help": "A test source"}]

register_suggester(Suggester("test painters", painters, order=15, help="Made-up painters"))
"""

BROKEN = """
from boorulab.suggest import Suggester, register_suggester

register_suggester(Suggester("test half", lambda ctx: [], order=5))
raise RuntimeError("this extension is broken")
"""


@pytest.fixture(scope="module")
def svc(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("suggest")
    root = tmp / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    service = Service({"main": root}, config_dir=tmp / "config")
    service.call("settings_update", {"patch": {"search_aliases": {"*": {"ratfriends": "cat dog"}}}})
    yield service
    service.close()


def names(found):
    return [item["name"] for item in found]


def test_search_terms_are_suggested_as_they_are_typed(svc):
    begun = svc.call("suggest", {"needle": "rat", "terms": True})
    assert names(begun)[:3] == ["ratfriends", "rating:", "ratio:"]
    assert begun[1] == {
        "name": "rating:",
        "category": "metatag",
        "partial": True,
        "help": begun[1]["help"],
        "source": "terms",
    }
    ratings = svc.call("suggest", {"needle": "rating:", "terms": True})
    assert names(ratings) == ["rating:safe", "rating:questionable", "rating:explicit"]
    assert names(svc.call("suggest", {"needle": "rating:q", "terms": True})) == [
        "rating:questionable"
    ]
    # After a comma, the next value, and not one already given.
    assert names(svc.call("suggest", {"needle": "Rating:safe,", "terms": True})) == [
        "Rating:safe,questionable",
        "Rating:safe,explicit",
    ]
    assert names(svc.call("suggest", {"needle": "sort:sc", "terms": True})) == [
        "sort:score",
        "sort:score_asc",
    ]
    assert names(svc.call("suggest", {"needle": "parent:", "terms": True})) == [
        "parent:any",
        "parent:none",
    ]
    # A range takes no fixed words, and a known term's key is no tag.
    assert svc.call("suggest", {"needle": "score:", "terms": True}) == []


def test_without_terms_only_aliases_and_tags_answer(svc):
    plain = svc.call("suggest", {"needle": "rat"})
    assert [i["category"] for i in plain][:1] == ["alias"]
    assert all(i["category"] != "metatag" for i in plain)
    assert "source" not in plain[0]
    assert svc.call("suggest", {"needle": "rating:"}) == []


def test_an_extensions_source_joins_in_order_and_is_listed(svc, tmp_path):
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "a_painters.py").write_text(EXTENSION, encoding="utf-8")
    (folder / "b_broken.py").write_text(BROKEN, encoding="utf-8")
    try:
        good, broken = load_extensions(directory=folder, entry_points=False)
        assert good.contributed == {"suggestion sources": ["test painters"]}
        assert broken.error and "test half" not in SUGGESTERS
        found = svc.call("suggest", {"needle": "rat", "terms": True})
        assert names(found)[:3] == ["ratfriends", "painter_rat", "rating:"]
        assert found[1]["source"] == "test painters" and found[1]["note"] == "made up"
        rows = svc.call("catalog")["suggesters"]
        assert [r["name"] for r in rows] == ["aliases", "test painters", "terms", "tags"]
        assert rows[1] == {"name": "test painters", "order": 15, "help": "Made-up painters"}
    finally:
        SUGGESTERS.discard("test painters")


def test_a_source_that_fails_is_skipped(svc):
    def boom(ctx):
        raise ValueError("no")

    register_suggester(Suggester("test boom", boom, order=1))
    try:
        assert names(svc.call("suggest", {"needle": "rating:s", "terms": True})) == ["rating:safe"]
    finally:
        SUGGESTERS.discard("test boom")


def test_your_keys_are_kept_in_the_settings(svc):
    saved = svc.call(
        "settings_update", {"patch": {"keys": {"search.focus": ["Ctrl+K"], "edit.undo": []}}}
    )
    assert saved["settings"]["keys"] == {"search.focus": ["Ctrl+K"], "edit.undo": []}
    assert svc.call("settings")["settings"]["keys"]["search.focus"] == ["Ctrl+K"]


def test_a_dialogs_size_is_kept_in_the_settings(svc):
    sizes = {"settings": {"w": 900, "h": 600}}
    saved = svc.call("settings_update", {"patch": {"dialog_sizes": sizes}})
    assert saved["settings"]["dialog_sizes"] == sizes
