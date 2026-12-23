"""BooruLab's public surfaces, as names: what outside code, scripts, agents and extensions
build on. ``tests/contracts.json`` is the last release's record of them, and
``tests/test_contracts.py`` fails when one of those names disappears or is renamed --
adding is free; taking away is a breaking change (CONTRIBUTING, "Compatibility").

    python tests/contracts.py           # what is there now, as JSON
    python tests/contracts.py --write   # record it, after a change the CHANGELOG notes

Read in a process of its own, with no extension loaded, so only BooruLab's own count.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RECORD = Path(__file__).resolve().parent / "contracts.json"
# The BooruLab of this tree, whichever one is installed: what is recorded is this copy's.
sys.path.insert(0, str(RECORD.parent.parent))


def _cli(parser: argparse.ArgumentParser, prefix: str = "") -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    flags = sorted(
        option
        for action in parser._actions
        for option in action.option_strings
        if option.startswith("--") and option != "--help"
    )
    out[prefix or "boorulab"] = flags
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                out.update(_cli(sub, f"{prefix} {name}".strip()))
    return out


def surfaces() -> dict[str, dict[str, list[str]]]:
    """Every public name, by surface: each maps a name to the names under it."""
    import boorulab
    from boorulab.__main__ import build_parser
    from boorulab.extension_api import API_VERSION
    from boorulab.extensions import registries
    from boorulab.operations import OPERATIONS
    from boorulab.service import ops as _ops  # noqa: F401 -- registers the operations
    from boorulab.service.agent import TOOLS

    def fields(model: type) -> list[str]:
        return sorted(model.model_json_schema().get("properties", {}))

    return {
        "python": {name: [] for name in sorted(boorulab.__all__)},
        "operations": {op.name: fields(op.input) for op in OPERATIONS},
        "agent tools": {tool.name: fields(tool.input) for tool in TOOLS},
        "commands": _cli(build_parser()),
        "extension api": {
            f"api version {API_VERSION}": [],
            **{f"registry: {name}": [] for name in sorted(registries())},
        },
    }


if __name__ == "__main__":
    found = surfaces()
    if "--write" in sys.argv:
        text = json.dumps(found, indent=1, sort_keys=True) + "\n"
        RECORD.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {RECORD}")
    else:
        print(json.dumps(found, indent=1, sort_keys=True))
