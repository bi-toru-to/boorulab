"""The command line, exercised through its real parser.

Small, but it covers the failure mode that only appears when a command is actually
asked for help: the filter flags are generated from the registry, so a filter's help
text reaches argparse, and argparse renders help through %-formatting.
"""

from __future__ import annotations

import pytest

from boorulab.__main__ import build_parser


def _help_for(command: str) -> str:
    parser = build_parser()
    for action in parser._subparsers._group_actions[0].choices.values():
        if action.prog.endswith(command):
            return action.format_help()
    raise AssertionError(f"no {command!r} subcommand")


@pytest.mark.parametrize("command", ["query", "get", "filters", "db"])
def test_help_renders(command):
    """A literal percent in a filter's help text must not be a format specifier.

    ``min_up_ratio`` documents itself as "90% of votes", which argparse read as the
    ``%o`` conversion and raised on -- so ``--help`` failed for every command that
    lists registry-generated flags.
    """
    assert _help_for(command)


def test_generated_flags_cover_the_registry():
    from boorulab.registry import POST, REGISTRY, cli_flag

    text = _help_for("get")
    for spec in REGISTRY.for_entity(POST):
        assert cli_flag(spec.name) in text, spec.name


def test_get_requires_an_output_directory():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["get", "--min-score", "100"])


def test_get_parses_a_full_invocation():
    parser = build_parser()
    args = parser.parse_args(
        [
            "get",
            "--out",
            "downloads/forest",
            "--min-score",
            "300",
            "--ratings",
            "safe",
            "--require",
            "forest, sky",
            "--top-n",
            "20",
            "--sort-by",
            "score_desc",
            "--variant",
            "sample",
            "--dry-run",
        ]
    )
    assert args.out == "downloads/forest"
    assert args.f_min_score == "300"
    assert args.top_n == 20
    assert args.variant == "sample"
    assert args.dry_run

    from boorulab.cli_download import _options
    from boorulab.cli_query import build_query

    query = build_query(args)
    assert query.min_score == 300
    assert query.ratings == frozenset({"safe"})
    assert query.top_n == 20

    options = _options(args)
    assert options.cdn.variant == "sample"
    assert options.skip_existing is True
    assert options.try_alt_sources is True
    assert (options.verify_md5, options.check_free_space, options.max_speed) == (True, True, None)
    careful = _options(
        parser.parse_args(
            ["get", "--out", "x", "--no-verify-md5", "--no-space-check", "--max-speed", "500000"]
        )
    )
    assert (careful.verify_md5, careful.check_free_space, careful.max_speed) == (
        False,
        False,
        500_000,
    )


def test_base_url_is_normalised():
    from boorulab.options import CdnLayout

    assert CdnLayout(base_url="https://host/data/").base_url == "https://host/data"
    with pytest.raises(ValueError, match="http"):
        CdnLayout(base_url="static1.example.net/data")


def test_a_size_the_site_does_not_give_is_not_said_to_be_nothing(tmp_path, capsys):
    from boorulab.__main__ import main
    from boorulab.db import build_database

    from . import fixtures

    def said(name, only=None):
        root = tmp_path / name
        fixtures.blank_sizes(fixtures.write_all(root / "samples")["posts"], only)
        build_database(root)
        capsys.readouterr()
        get = ["get", "--root", str(root), "--out", str(tmp_path / "out"), "--dry-run"]
        assert main([*get, "--require", "cat", "--sort-by", "id_asc"]) == 0
        saving = capsys.readouterr().out
        assert main(["query", "--root", str(root), "--require", "cat", "--preview", "3"]) == 0
        return saving, capsys.readouterr().out

    for text in said("none"):
        assert "0.0 MB" not in text and "?" in text
    assert "posts, unknown size" in said("all")[0]
    assert " MB and 1 of unknown size" in said("one", {1})[0]


def test_stats_and_the_models_tool_say_when_sizes_are_not_given(tmp_path):
    from boorulab.db import build_database
    from boorulab.service import Service
    from boorulab.service.agent import run_tool

    from . import fixtures

    fixtures.blank_sizes(fixtures.write_all(tmp_path / "samples")["posts"])
    build_database(tmp_path)
    svc = Service({"main": tmp_path}, config_dir=tmp_path / "config", extensions=[])
    try:
        stats = svc.call("stats", {"query": {}})
        assert stats["unsized"] == stats["posts"] > 0
        described = run_tool(svc, "describe_posts", {"search": "cat"})
        assert described["size"] == "unknown: the site gives no file sizes"
        assert "unsized" not in described
    finally:
        svc.close()


def test_logging_switches_work_anywhere_in_a_command(tmp_path, capsys):
    """--debug shows an error's traceback; --log keeps the whole log in a file."""
    from boorulab.__main__ import main

    log = tmp_path / "boorulab.log"
    missing = str(tmp_path / "no database here")
    assert main(["query", "--root", missing, "--debug", "--log", str(log)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "Traceback" in err
    assert "Traceback" in log.read_text(encoding="utf-8")
    assert main(["-v", "query", "--root", missing]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_a_build_finishes_when_its_reader_stops_reading(tmp_path):
    """``boorulab db build | head -1`` closes the pipe after a line; the build must go
    on to the end rather than die at its next line of progress."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    from . import fixtures

    fixtures.write_all(tmp_path)
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
    }
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "boorulab",
            "--no-extensions",
            "db",
            "build",
            "--root",
            str(tmp_path),
            "--threads",
            "2",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    assert child.stdout is not None
    child.stdout.readline()
    child.stdout.close()  # the reader has gone
    assert child.wait(timeout=120) == 0
    assert (tmp_path / "db" / "tags.parquet").is_file()
