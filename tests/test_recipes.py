"""Recipes are the documentation people copy from, so they must not rot.

They run against the real export, which a test cannot assume, so this checks what can
drift silently as the library changes: that each recipe compiles, that every name it
imports from ``boorulab`` exists, and that every ``ws.<attribute>`` it uses is something
a Workspace has. A commented-out
``ws.write_tag_files(sample, "downloads/...", TagFileOptions())`` -- a call shape the
library never had -- is the kind of thing this catches once it is code.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest

from boorulab import Workspace

RECIPES = sorted((Path(__file__).resolve().parents[1] / "recipes").glob("*.py"))


@pytest.mark.parametrize("path", RECIPES, ids=lambda p: p.name)
def test_a_recipe_uses_only_what_the_library_has(path, tmp_path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    compile(tree, str(path), "exec")
    workspace = Workspace(tmp_path)  # constructing one touches nothing (R1)
    problems = []
    for node in ast.walk(tree):
        module_name = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
        if module_name.split(".")[0] == "boorulab":
            module = importlib.import_module(node.module)
            problems += [
                f"{node.module} has no {alias.name}"
                for alias in node.names
                if not hasattr(module, alias.name)
            ]
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "ws"
        ):
            try:
                inspect.getattr_static(workspace, node.attr)
            except AttributeError:
                problems.append(f"Workspace has no {node.attr!r} (line {node.lineno})")
    assert not problems, problems


def test_every_recipe_says_how_to_run_it():
    for path in RECIPES:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
        assert f"recipes/{path.name}" in doc, f"{path.name} does not say how to run it"


# -- Each recipe, run ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def run_recipe(tmp_path_factory):
    """Runs ``recipes/<name>`` in a workspace of sample posts, and gives what it printed.
    ``tests/recipe_runner.py`` says what stands in for the database and the site."""
    import os
    import subprocess
    import sys

    workspace = tmp_path_factory.mktemp("recipes_ws")
    runner = Path(__file__).with_name("recipe_runner.py")
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(workspace / ".config"),
        "POLARS_MAX_THREADS": "2",
        "PYTHONIOENCODING": "utf-8",
        "COLUMNS": "150",
    }

    def run(name: str, *args: str, cwd: Path | None = None) -> str:
        done = subprocess.run(  # noqa: S603 -- this repository's own recipe
            [sys.executable, str(runner), str(RECIPES[0].parent / name), *args],
            cwd=cwd or workspace,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
        assert done.returncode == 0, f"{name} {args}:\n{done.stdout[-1500:]}\n{done.stderr[-3000:]}"
        return done.stdout

    run.workspace = workspace
    return run


def test_the_example_recipe_looks_and_plans(run_recipe, tmp_path):
    # A workspace of its own: the other tests here save into the shared one.
    looked = run_recipe("example.py", cwd=tmp_path)
    assert "forest          79 posts" in looked
    assert "minus the clips batch           51" in looked
    assert "next: --plan" in looked
    planned = run_recipe("example.py", "--plan", cwd=tmp_path)
    assert "profile 'example': 452 posts" in planned and "in 6 batches" in planned
    assert not (tmp_path / "downloads").exists()  # neither writes anything


def test_the_example_recipe_runs_and_the_custom_stage_adds_to_it(run_recipe):
    pytest.importorskip("pyvips")  # the example's last stage resizes
    ran = run_recipe("example.py", "--run")
    assert "record 'example': {'ok': 18, 'selected': 18}" in ran
    out = run_recipe.workspace / "downloads" / "example"
    assert (out / "example.json").is_file() and (out / "_reports" / "run.json").is_file()
    small = sorted(p.name for p in (out / "small" / "sky").iterdir())
    assert [n for n in small if n.endswith(".webp")] and [n for n in small if n.endswith(".txt")]

    # custom_stage.py says to run it after that: the files are there, so none is fetched.
    listed = run_recipe("custom_stage.py")
    assert "download  3 skipped" in listed
    assert "path,id,score,rating,artist" in listed
    assert (out / "forest" / "manifest.csv").read_text(encoding="utf-8").count("\n") == 4


def test_the_pool_recipe_finds_a_pool_and_saves_it_in_page_order(run_recipe):
    out = run_recipe("pool.py")
    assert "finished safe series about forests: 1 pools" in out
    assert "named like 'cat knight': 1 pools" in out
    assert "pools containing post 5:" in out and "The_Forest_Walk" in out
    assert "downloading 'The_Forest_Walk': 12 pages" in out and "12 ok" in out
    assert "downloads/pools/The_Forest_Walk/0001_5.png" in out


def test_the_tagging_recipe_tags_the_best_scored_posts(run_recipe):
    out = run_recipe("tagging.py")
    assert "12 ok" in out and "tag files: 12 written" in out
    # The best-scored safe forest picture is the first one shown.
    assert out.split("\ndefault\n")[1].split()[0] == "235"
    assert "@artist" in out and "by artist" in out
    assert "counts: tags.csv, general.csv, artist.csv, meta.csv" in out


def test_the_balanced_recipe_caps_and_spreads(run_recipe):
    out = run_recipe("balanced.py")
    assert "capped at 10 per artist" in out and "busiest    10" in out
    assert "spans 7 years" in out


def test_the_site_variant_recipe_builds_both_sites(run_recipe):
    out = run_recipe("site_variant.py")
    assert "the build stops and says why" in out
    assert "built: 2 posts" in out and "recognised as gardenbooru" in out
    assert "gardener_kim_1.png" in out


def test_no_recipe_has_a_dash_made_of_hyphens():
    """The word rubric's rule for anything published: a sentence, not ' -- '."""
    found = [
        f"{path.name}:{number}"
        for path in RECIPES
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if " -- " in line or line.rstrip().endswith(" --")
    ]
    assert not found, found
