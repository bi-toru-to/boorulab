"""Extensions: code dropped into the config folder (or installed) that adds to the
registries -- and appears in the app with no edit to the core.

A test extension adds a filter, a metatag and a service operation; the catalogue the
app is built from then offers the filter (with its widget and help), the search box
reads its metatag, and the operation is callable. A broken one is reported and rolled
back, and one written for a newer API is refused.
"""

from __future__ import annotations

import textwrap

import pytest

from boorulab.db import build_database
from boorulab.errors import UsageError
from boorulab.extensions import API_VERSION, load_extensions, registries
from boorulab.service import Service

from . import fixtures

GOOD = '''
"""Adds a 'square' filter, a 'squareish' metatag and a 'hello' operation."""
import polars as pl
from pydantic import BaseModel
from boorulab._registry import FieldSpec
from boorulab.registry import FilterSpec, register_filter
from boorulab.service.ops import operation
from boorulab import syntax

BOORULAB_EXTENSION = {"name": "Square things", "version": "1.0", "api": 1}

@register_filter
class Square(FilterSpec):
    name = "square_only"
    group = "size"
    cost = 65
    field = FieldSpec(annotation=bool, label="Square only", widget="toggle",
                      help="Keep posts exactly as wide as they are tall.")
    def expr(self, value, ctx):
        same = pl.col("image_width") == pl.col("image_height")
        return same if value else ~same

def _read(raw, negated, state, term):
    state.set("square_only", not negated, term)

syntax.register_metatag(syntax.Metatag("squareish", ("square_only",), "Square posts.", _read))

class HelloArgs(BaseModel):
    name: str = "world"

@operation("hello", HelloArgs, light=True)
def hello(svc, args):
    """Say hello."""
    return {"greeting": f"hello, {args.name}"}
'''

BROKEN = '''
from boorulab.service.ops import operation
from pydantic import BaseModel

class A(BaseModel):
    pass

@operation("half_registered", A)
def half(svc, args):
    """Registered before the failure below."""
    return {}

raise RuntimeError("this extension is broken")
'''

TOO_NEW = 'BOORULAB_EXTENSION = {"api": %d}\n' % (API_VERSION + 1)


@pytest.fixture()
def loaded(tmp_path):
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "square.py").write_text(textwrap.dedent(GOOD), encoding="utf-8")
    (folder / "broken.py").write_text(textwrap.dedent(BROKEN), encoding="utf-8")
    (folder / "future.py").write_text(TOO_NEW, encoding="utf-8")
    (folder / "off.py").write_text("raise SystemExit('never imported')\n", encoding="utf-8")
    before = {
        kind: set(reg.names()) if not reg.by_entity else None for kind, reg in registries().items()
    }
    exts = {
        e.id: e for e in load_extensions(directory=folder, entry_points=False, disabled=["off"])
    }
    yield exts
    # Leave the registries as they were for the rest of the suite.
    from boorulab.registry import POST, REGISTRY
    from boorulab.service.ops import OPERATIONS
    from boorulab.syntax.metatags import METATAGS

    REGISTRY.discard("square_only", POST)
    METATAGS.discard("squareish")
    OPERATIONS.discard("hello")
    assert {
        k: set(r.names()) if not r.by_entity else None for k, r in registries().items()
    } == before


def test_a_good_extension_contributes_and_says_what(loaded):
    ext = loaded["square"]
    assert ext.loaded and ext.name == "Square things" and ext.version == "1.0"
    assert ext.contributed == {
        "filters": ["square_only"],
        "metatags": ["squareish"],
        "operations": ["hello"],
    }


def test_failures_are_reported_and_rolled_back(loaded):
    from boorulab.service.ops import OPERATIONS

    assert "this extension is broken" in loaded["broken"].error
    assert "half_registered" not in OPERATIONS
    assert "needs extension API" in loaded["future"].error
    assert loaded["off"].enabled is False and loaded["off"].error is None


def test_the_app_offers_what_an_extension_adds_with_no_core_edit(loaded, tmp_path):
    from boorulab import syntax

    root = tmp_path / "db"
    fixtures.write_all(root / "samples")
    build_database(root)
    svc = Service({"main": root}, config_dir=tmp_path / "config", extensions=list(loaded.values()))
    try:
        catalog = svc.call("catalog")
        square = next(f for f in catalog["filters"] if f["name"] == "square_only")
        assert square["group"] == "size" and square["widget"] == "toggle"
        assert square["help"].startswith("Keep posts exactly")
        assert syntax.parse("squareish:yes").query == {"square_only": True}
        assert svc.call("count", {"query": {"square_only": True}})["count"] >= 0
        assert svc.call("hello", {"name": "BooruLab"}) == {"greeting": "hello, BooruLab"}
        info = svc.call("info")
        assert {e["id"] for e in info["extensions"]} == {"square", "broken", "future", "off"}
    finally:
        svc.close()


TOOLED = '''
"""Adds a job operation and an agent tool, beside the square extension's pieces."""
from pydantic import BaseModel
from boorulab.agent_tools import tool
from boorulab.service.ops import operation

class CountArgs(BaseModel):
    upto: int = 3

@operation("count_up", CountArgs, job=True, title=lambda args: f"count to {args.upto}")
def count_up(svc, args, reporter, cancel):
    """Count, as a job."""
    return {"counted": list(range(1, args.upto + 1))}

@tool("wave", CountArgs, title="Wave")
def wave(svc, args, context):
    """Wave a number of times."""
    return {"waves": args.upto}
'''


@pytest.fixture()
def configured(tmp_path, monkeypatch):
    """A config folder with two extensions, as every command loads them: the database
    they are tried on, and the registries as they were afterwards."""
    from boorulab import cli_app
    from boorulab.agent_tools import TOOLS
    from boorulab.registry import POST, REGISTRY
    from boorulab.service.ops import OPERATIONS
    from boorulab.syntax.metatags import METATAGS

    config = tmp_path / "config"
    (config / "extensions").mkdir(parents=True)
    (config / "extensions" / "square.py").write_text(textwrap.dedent(GOOD), encoding="utf-8")
    (config / "extensions" / "tooled.py").write_text(textwrap.dedent(TOOLED), encoding="utf-8")
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(config))
    monkeypatch.setattr(cli_app, "_configured", None)
    root = tmp_path / "db"
    fixtures.write_all(root / "samples")
    build_database(root)
    yield str(root)
    REGISTRY.discard("square_only", POST)
    METATAGS.discard("squareish")
    for name in ("hello", "count_up"):
        OPERATIONS.discard(name)
    TOOLS.discard("wave")


def test_no_test_runs_with_the_extensions_this_computer_has(tmp_path, monkeypatch):
    """tests/conftest.py: with one installed, a command run here would load it, and every
    test after it would count its filters among BooruLab's."""
    from importlib.metadata import entry_points

    from boorulab import cli_app
    from boorulab.extension_api import ENTRY_POINT_GROUP

    info = tmp_path / "site" / "installed_one-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Name: installed-one\nVersion: 1.0\n", encoding="utf-8")
    (info / "entry_points.txt").write_text(
        f"[{ENTRY_POINT_GROUP}]\ninstalled_one = installed_one\n", encoding="utf-8"
    )
    (info.parent / "installed_one.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(info.parent))
    assert "installed_one" in entry_points(group=ENTRY_POINT_GROUP).names

    assert cli_app.configured_extensions() == []  # nor those in this user's own folder
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(cli_app, "_configured", None)
    assert cli_app.configured_extensions() == []


def test_every_command_runs_with_the_extensions(configured, capsys):
    """An extension's operation, filter and tool work from the command line as in the
    app: before 20a only app, mcp and tool loaded them."""
    import json

    from boorulab.__main__ import main

    db = ["--db", f"main={configured}"]
    # Without them, nothing of theirs is there.
    assert main(["--no-extensions", "call", "hello", "{}", *db]) == 2
    assert "no operation named 'hello'" in capsys.readouterr().err

    assert main(["call", "hello", '{"name": "shell"}', *db]) == 0
    assert json.loads(capsys.readouterr().out) == {"greeting": "hello, shell"}
    # The parser is built after they load, so a filter of theirs has its flag.
    assert main(["query", "--root", configured, "--square-only", "yes", "--count", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] >= 0
    assert main(["call", "count", '{"query": {"square_only": true}}', *db]) == 0
    assert json.loads(capsys.readouterr().out)["count"] >= 0
    # A job is followed to its end, and its record is the answer.
    assert main(["call", "count_up", '{"upto": 2}', *db]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["state"] == "done" and job["result"] == {"counted": [1, 2]}
    assert main(["tool", "wave", "upto=4", *db]) == 0
    assert json.loads(capsys.readouterr().out) == {"waves": 4}


def test_call_lists_explains_and_refuses(configured, capsys, monkeypatch):
    import io
    import json

    from boorulab.__main__ import main

    db = ["--db", f"main={configured}"]
    assert main(["call"]) == 0
    listed = capsys.readouterr().out
    assert "count_up" in listed and "(job)" in listed and "hello" in listed
    assert main(["call", "hello", "--schema", *db]) == 0
    assert "name" in json.loads(capsys.readouterr().out)["properties"]
    monkeypatch.setattr("sys.stdin", io.StringIO('{"name": "pipe"}'))
    assert main(["call", "hello", "-", *db]) == 0
    assert json.loads(capsys.readouterr().out)["greeting"] == "hello, pipe"
    assert main(["call", "hello", "[1]", *db]) == 2
    assert "must be a JSON object" in capsys.readouterr().err
    assert main(["call", "count", '{"query": {"min_score": "high"}}', *db]) == 2
    assert "min_score: Input should be a valid integer" in capsys.readouterr().err


def test_an_extensions_agent_tool_is_tracked_and_rolled_back(tmp_path):
    from boorulab.agent_tools import TOOLS

    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "tooled.py").write_text(textwrap.dedent(TOOLED), encoding="utf-8")
    (folder / "half.py").write_text(
        textwrap.dedent('''
        from pydantic import BaseModel
        from boorulab.agent_tools import tool

        class A(BaseModel):
            pass

        @tool("half_tool", A, title="Half")
        def half(svc, args, context):
            """Registered before the failure below."""
            return {}

        raise RuntimeError("broken after its tool")
        '''),
        encoding="utf-8",
    )
    from boorulab.service.ops import OPERATIONS

    try:
        exts = {e.id: e for e in load_extensions(directory=folder, entry_points=False)}
        assert exts["tooled"].contributed == {"agent tools": ["wave"], "operations": ["count_up"]}
        assert "broken after its tool" in exts["half"].error and "half_tool" not in TOOLS
    finally:
        TOOLS.discard("wave")
        OPERATIONS.discard("count_up")


# ------------------------------------------------------------ contribution points

GAMES_OWNER = """
from boorulab.extensions import contribution_point

GAMES = contribution_point("test games", "Games to play while a job runs")
GAMES.add({"name": "wait", "label": "Just wait", "order": 90})

def playable():
    return [g["name"] if isinstance(g, dict) else g.name for g in GAMES]
"""

GAME = """
from dataclasses import dataclass
from boorulab.extensions import contribution_point

@dataclass
class Game:
    name: str
    label: str
    help: str = ""
    order: int = 50

contribution_point("test games").add(Game("snake", "Snake", "Eat, grow, avoid yourself", 20))
"""

BROKEN_OPENER = """
from boorulab.extensions import contribution_point

contribution_point("test captions", "Caption styles").add({"name": "short"})
raise RuntimeError("broken")
"""


def test_an_extension_opens_a_point_others_add_to_in_any_order(tmp_path):
    from boorulab.contribution_points import POINTS

    folder = tmp_path / "extensions"
    folder.mkdir()
    # "a_snake" loads before "b_games", which opens the point it adds to.
    (folder / "a_snake.py").write_text(GAME, encoding="utf-8")
    (folder / "b_games.py").write_text(GAMES_OWNER, encoding="utf-8")
    (folder / "c_broken.py").write_text(BROKEN_OPENER, encoding="utf-8")
    try:
        snake, games, broken = load_extensions(directory=folder, entry_points=False)
        assert snake.contributed == {"test games": ["snake"]}
        assert games.contributed == {"test games": ["wait"], "contribution points": ["test games"]}
        point = POINTS["test games"]
        assert point.owner == "b_games" and point.description.startswith("Games")
        assert point.names() == ["snake", "wait"]  # by order, then name
        assert point.lookup("snake").label == "Snake"
        assert registries()["test games"] is point
        row = point.row()
        assert row["entries"][0] == {
            "name": "snake",
            "label": "Snake",
            "help": "Eat, grow, avoid yourself",
            "order": 20,
        }
        # A failed load takes back its entries and the empty point it opened.
        assert broken.error and "test captions" not in POINTS
        with pytest.raises(Exception, match="already added"):
            point.add({"name": "snake"})
        with pytest.raises(Exception, match="own registries"):
            from boorulab.extensions import contribution_point

            contribution_point("filters")
    finally:
        POINTS.pop("test games", None)


def test_no_point_takes_the_name_of_a_registry_of_boorulabs():
    """The names are written out beside the points, so a registry added to the library is
    missing there until it is named: a point of its name would then stand in for it."""
    from boorulab.contribution_points import CORE_REGISTRIES, POINTS, contribution_point

    assert CORE_REGISTRIES == set(registries()) - set(POINTS)
    for name in sorted(CORE_REGISTRIES | {"contribution points"}):
        with pytest.raises(UsageError, match="own registries"):
            contribution_point(name)


def test_the_catalog_lists_the_points(tmp_path):
    from boorulab.contribution_points import POINTS, contribution_point

    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    contribution_point("test layouts", "Pool layouts").add({"name": "grid"})
    svc = Service({"main": root}, config_dir=tmp_path / "config")
    try:
        points = svc.call("catalog")["points"]
        assert {
            "name": "test layouts",
            "description": "Pool layouts",
            "owner": None,
            "entries": [{"name": "grid", "label": "grid", "help": "", "order": 50}],
        } in points
    finally:
        svc.close()
        POINTS.pop("test layouts", None)


def test_what_an_extension_imports_of_boorulab_stays_boorulabs(tmp_path):
    """An extension importing the service's operations first -- they register on import
    -- is credited with none of them, and rolling it back removes none. A fresh process,
    since this one imported them long ago."""
    import subprocess
    import sys

    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "uses_ops.py").write_text(
        "from boorulab.service.ops import DbArgs  # noqa\nraise RuntimeError('and fails')\n",
        encoding="utf-8",
    )
    code = (
        "import sys; from pathlib import Path; from boorulab.extensions import load_extensions; "
        "from boorulab.operations import OPERATIONS; "
        "(e,) = load_extensions(directory=Path(sys.argv[1]), entry_points=False); "
        "print(e.contributed, e.error is not None, 'catalog' in {o.name for o in OPERATIONS})"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(folder)], capture_output=True, text=True, check=True
    )
    assert done.stdout.split() == ["{}", "True", "True"]
