"""What BooruLab offers a user, listed from the code, for the docs site's coverage check.

Each source is one small function returning item ids such as ``cli:db build`` or
``panel:funnel``. A new kind of feature (a new registry, a new contribution point) is one
more function in ``SOURCES``; ``tests/docs_coverage.toml`` then has to place every item
it finds, so nothing reaches users without a line in the feature catalogue.

Kept free of Zensical: it reads the code and the app's JavaScript, nothing built.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable, Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "boorulab" / "gui" / "static" / "js"


def _subcommands(parser: argparse.ArgumentParser, prefix: str = "") -> Iterator[str]:
    """Every subcommand under ``parser``, nested ones as ``db build``."""
    actions = parser._subparsers._group_actions if parser._subparsers else []  # noqa: SLF001
    for action in actions:
        if not isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            continue
        for name, sub in action.choices.items():
            path = f"{prefix}{name}"
            yield path
            yield from _subcommands(sub, f"{path} ")


def cli_commands() -> list[str]:
    """The command line's commands and subcommands."""
    from boorulab.__main__ import build_parser

    return [f"cli:{name}" for name in _subcommands(build_parser())]


def stages() -> list[str]:
    """The stages BooruLab's own code offers a collection. The registry also holds what
    this process has loaded by then: an extension's stages once a command has loaded the
    extensions (its ``extension:`` entry covers them), and the test suite's own. Where a
    stage's code lives says whose it is."""
    from boorulab.runner import STAGES

    return [f"stage:{spec.name}" for spec in STAGES.specs() if _boorulabs(spec.run)]


def _boorulabs(code: object) -> bool:
    """Whether ``code`` is BooruLab's own, not an extension's or a test's. A function
    with some arguments filled in (``functools.partial``) is its function's."""
    code = getattr(code, "func", code)
    return str(getattr(code, "__module__", "")).split(".")[0] == "boorulab"


_REGISTER = re.compile(r'app\.register(Screen|Panel|View)\(\{\s*id:\s*"([^"]+)"')


def app_parts() -> list[str]:
    """The app's screens, panels and views, as the core registers them."""
    text = (JS / "core.js").read_text(encoding="utf-8")
    return [f"{kind.lower()}:{name}" for kind, name in _REGISTER.findall(text)]


_DIALOG = re.compile(r'openDialog\(\{(?:(?!openDialog).){0,400}?title:\s*t\("([^"]+)"', re.S)


def app_dialogs() -> list[str]:
    """The app's dialogs that have a fixed title."""
    titles: set[str] = set()
    for path in JS.rglob("*.js"):
        titles.update(_DIALOG.findall(path.read_text(encoding="utf-8")))
    return [f"dialog:{title}" for title in sorted(titles)]


_NODE = re.compile(r'node_id="(BooruLab\w+)"')


def comfyui_nodes() -> list[str]:
    """The ComfyUI pack's nodes."""
    text = (ROOT / "comfyui" / "nodes.py").read_text(encoding="utf-8")
    return [f"comfyui:{node}" for node in _NODE.findall(text)]


def extensions() -> list[str]:
    """The extensions that ship beside BooruLab."""
    return sorted(
        f"extension:{p.parent.name}" for p in (ROOT / "extensions").glob("*/pyproject.toml")
    )


_TOOL = re.compile(r'@tool\("([a-z_]+)"')


def model_tools() -> list[str]:
    """The tools a language model can use, through MCP or ``boorulab call``."""
    names: set[str] = set()
    for path in (ROOT / "boorulab" / "service" / "agent").rglob("*.py"):
        names.update(_TOOL.findall(path.read_text(encoding="utf-8")))
    return [f"tool:{name}" for name in sorted(names)]


SOURCES: list[Callable[[], list[str]]] = [
    cli_commands,
    stages,
    app_parts,
    app_dialogs,
    comfyui_nodes,
    extensions,
    model_tools,
]


def inventory() -> list[str]:
    """Every item from every source, in source order, without repeats."""
    seen: dict[str, None] = {}
    for source in SOURCES:
        for item in source():
            seen.setdefault(item, None)
    return list(seen)


if __name__ == "__main__":
    for item in inventory():
        print(item)
