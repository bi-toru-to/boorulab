"""The command modules, each tested where it is defined, in-process through the real
parser on the fixture database: running and starting profiles, tags and prompts, the
agent's tool command, and exporting a database. The configuration folder is a
temporary one, so nothing of the user's is read or written."""

from __future__ import annotations

import json

import pytest

from boorulab.__main__ import build_parser
from boorulab.cli_agent import _arguments, _cmd_skill, _cmd_tool
from boorulab.cli_api import _query_from, _cmd_db_export
from boorulab.cli_run import _load, _cmd_profile_init, _cmd_run
from boorulab.cli_tags import (
    _has_criteria,
    _cmd_prompt_check,
    _cmd_prompt_syntaxes,
    _cmd_tags_search,
)
from boorulab.db import build_database
from boorulab.service.agent import TOOLS

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("cli_parts")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))


def parse(*argv):
    return build_parser().parse_args([str(a) for a in argv])


@pytest.mark.parametrize(
    "words",
    [
        ("call", "count", "--root", "ws", '{"query": {}}'),
        ("call", "--root", "ws", "count", '{"query": {}}'),
        ("call", "count", '{"query": {}}', "--root", "ws"),
    ],
)
def test_call_reads_its_options_wherever_they_stand(words):
    """Before Python 3.12 argparse refused an option between call's operation and its
    input, as "unrecognized arguments" (CI's 3.11 jobs are where this would fail). Every
    order reads the same, stdin's ``-`` too."""
    args = parse(*words)
    assert (args.operation, args.input, args.root) == ("count", '{"query": {}}', "ws")
    args = parse("call", "count", "--root", "ws", "-")
    assert (args.operation, args.input) == ("count", "-")


@pytest.mark.parametrize(
    "words", [("call", "count", "{}", "more"), ("call", "count", "--bogus", "{}")]
)
def test_call_still_refuses_a_word_with_no_place(words, capsys):
    with pytest.raises(SystemExit) as stopped:
        parse(*words)
    assert stopped.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_a_placed_word_is_read_through_its_type_and_choices(capsys):
    """What Python before 3.12 leaves over is placed by the parser itself, and read as
    argparse reads a word: a typed positional gets its type, and a choice not offered is
    refused as argparse refuses it. Called directly, as 3.12 and later leave nothing over."""
    import argparse

    from boorulab.__main__ import _Parser

    parser = _Parser(prog="t")
    parser.add_argument("operation", nargs="?")
    parser.add_argument("count", nargs="?", type=int, choices=[1, 2, 3])
    namespace = argparse.Namespace(operation="op", count=None)
    assert parser._place_left_over(namespace, ["2", "--more"]) == ["--more"]
    assert namespace.count == 2
    with pytest.raises(SystemExit) as stopped:
        parser._place_left_over(argparse.Namespace(operation="op", count=None), ["9"])
    assert stopped.value.code == 2
    assert "argument count: invalid choice" in capsys.readouterr().err


def test_a_profile_is_started_loaded_and_dry_run(root, tmp_path, capsys):
    path = tmp_path / "walks.json"
    assert _cmd_profile_init(parse("profile", "init", path)) == 0
    assert _cmd_profile_init(parse("profile", "init", path)) == 1  # exists: --force
    profile, problem = _load(str(path))
    assert problem is None and profile.name == "walks"
    capsys.readouterr()
    # The starter searches for a tag the fixture lacks: the check names its batch.
    assert _cmd_run(parse("run", path, "--root", root, "--dry-run", "--json")) == 2
    assert "batch 'forest'" in capsys.readouterr().err
    text = path.read_text(encoding="utf-8")
    for word in ("forest", "sky"):
        text = text.replace(f'"require": "{word}"', '"require": "cat"')
    path.write_text(text, encoding="utf-8")
    assert _cmd_run(parse("run", path, "--root", root, "--dry-run", "--json")) == 0
    plan = json.loads(capsys.readouterr().out)
    # As the README says: under downloads/<name>, in the folder you are in. (The app,
    # which has no folder you are in, puts it in the database's: tests/test_service.py.)
    assert [b["dest"].replace("\\", "/") for b in plan["batches"]] == [
        "downloads/walks/forest",
        "downloads/walks/sky",
    ]


def test_a_broken_profile_says_where(tmp_path):
    assert "profile init" in _load(str(tmp_path / "missing.json"))[1]
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert "not valid JSON" in _load(str(bad))[1]
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"name": "x", "batches": "many"}), encoding="utf-8")
    assert "batches" in _load(str(wrong))[1]


def test_tags_and_prompts(root, capsys):
    assert _cmd_tags_search(parse("tags", "search", "ca", "--root", root, "--json")) == 0
    names = [row["name"] for row in json.loads(capsys.readouterr().out)]
    assert "cat" in names
    # An unknown tag makes the check fail, as a script would want.
    assert _cmd_prompt_check(parse("prompt", "check", "cat, kitten", "--root", root, "--json")) == 1
    checked = json.loads(capsys.readouterr().out)
    assert any(t.get("problem") for t in checked["terms"])
    assert _cmd_prompt_syntaxes(parse("prompt", "syntaxes", "--json")) == 0
    assert any(row["name"] == "comfyui" for row in json.loads(capsys.readouterr().out))


def test_filter_flags_make_a_query_only_when_given(root):
    plain = parse("api", "fetch", "--site", "e621", "--into", "x")
    assert not _has_criteria(plain) and _query_from(plain) is None
    asked = parse("api", "fetch", "--site", "e621", "--into", "x", "--min-score", "10")
    assert _has_criteria(asked) and _query_from(asked).filter_values()["min_score"] == 10


def test_the_tool_command_reads_key_value_arguments(root, capsys):
    spec = TOOLS.get("count_posts")
    assert _arguments(spec, ["search=cat solo", "explain=true"]) == {
        "search": "cat solo",
        "explain": True,
    }
    assert _arguments(spec, ['{"search": "cat"}']) == {"search": "cat"}
    with pytest.raises(ValueError, match="key=value"):
        _arguments(spec, ["cat"])
    args = parse(
        "tool", "count_posts", "db=main", "search=cat", "--db", f"main={root}", "--no-extensions"
    )
    assert _cmd_tool(args) == 0
    assert json.loads(capsys.readouterr().out)["count"] >= 1
    assert _cmd_tool(parse("tool", "no_such_tool", "--no-extensions")) == 2


def test_the_skill_is_printed_or_written(tmp_path, capsys):
    assert _cmd_skill(parse("skill")) == 0
    assert "boorulab" in capsys.readouterr().out.lower()
    assert _cmd_skill(parse("skill", "--into", tmp_path)) == 0
    assert (tmp_path / "boorulab" / "SKILL.md").is_file()


def test_a_database_exports_to_a_folder(root, tmp_path, capsys):
    out = tmp_path / "export"
    assert _cmd_db_export(parse("db", "export", out, "--root", root, "--plain", "--json")) == 0
    assert (out / "manifest.json").is_file()


def test_a_folders_files_become_a_list_from_the_command_line(root, tmp_path, capsys):
    from boorulab.cli_lists import _cmd_from_files

    folder = tmp_path / "pictures"
    folder.mkdir()
    (folder / "a.png").write_bytes(b"pixels")
    (folder / "a.txt").write_text("cat", encoding="utf-8")
    assert (
        _cmd_from_files(parse("lists", "from-files", folder, "--name", "pictures", "--root", root))
        == 0
    )
    out = capsys.readouterr().out
    assert "1 files read" in out and "-list:pictures" in out
    assert _cmd_from_files(parse("lists", "from-files", tmp_path / "none", "--name", "x")) == 2
