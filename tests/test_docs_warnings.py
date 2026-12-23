"""The pages warn before the steps that can't be taken back, and say when a step runs code
from elsewhere.

A step that deletes the reader's own records, or replaces them, has a warning set apart
before it, saying what is lost and that it is for good. So does a step that stores an API
key, which acts for the reader's account and may be kept as plain text. A step that
installs or runs code from outside BooruLab says that code runs with the reader's rights.
And the uninstall steps remove the keys while the command that removes them still exists.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def page(name: str) -> str:
    """The page as the reader sees it: a section it includes (``--8<-- "FILE:part"``) in place."""
    text = (ROOT / name).read_text(encoding="utf-8")

    def included(match: re.Match[str]) -> str:
        source = (ROOT / match.group(1)).read_text(encoding="utf-8")
        start = source.index(f"--8<-- [start:{match.group(2)}]")
        start = source.index("\n", start) + 1
        end = source.rindex("\n", 0, source.index(f"--8<-- [end:{match.group(2)}]"))
        return source[start:end]

    return re.sub(r'^--8<-- "([^":]+):([\w-]+)"$', included, text, flags=re.M)


def section(text: str, heading: str) -> str:
    start = text.index(heading)
    level = heading.split(" ")[0] + " "
    ends = [i for i in (text.find("\n" + level, start + 1), text.find("\n## ", start + 1)) if i > 0]
    return text[start : min(ends)] if ends else text[start:]


#: (page, section, the warning, the risky step it must come before)
WARNED = [
    (
        "README.md",
        "### Uninstalling",
        "> **Warning: steps 3 and 4 delete your own records for good.**",
        "3. Delete the config folder",
    ),
    (
        "README.md",
        "## Backing up",
        "> **Warning: step 1 replaces the config folder that is there.**",
        "1. Copy the config folder back",
    ),
    (
        "README.md",
        "## Language models",
        "> **Before you add `--allow-save`:**",
        "`claude mcp add boorulab",
    ),
    (
        "README.md",
        "## Quick start",
        "> **Before you give BooruLab a key: treat it as a password.**",
        "`boorulab auth set gelbooru` asks",
    ),
    (
        "docs/sites/index.md",
        "## Accounts and API keys",
        "> **Before you give BooruLab a key: treat it as a password.**",
        "Then give it to BooruLab once",
    ),
    (
        "SECURITY.md",
        "## What BooruLab keeps about you",
        "> **Warning: removing these is for good.**",
        "| What | Where | To remove it |",
    ),
    (
        "extensions/README.md",
        "## Installing one",
        "> **An extension is code BooruLab runs with your rights**",
        "- **Copy its package**",
    ),
]


@pytest.mark.parametrize(
    ("name", "heading", "warning", "step"), WARNED, ids=[w[3][:30] for w in WARNED]
)
def test_a_warning_comes_before_the_step(name, heading, warning, step):
    if not (ROOT / name).is_file():
        # The extensions are published as a repository of their own; this one has none.
        pytest.skip(f"{name} is not in this repository")
    text = section(page(name), heading)
    assert warning in text, f"{name} {heading}: the warning is gone"
    assert step in text, f"{name} {heading}: the step is gone -- update this test"
    assert text.index(warning) < text.index(step), (
        f"{name} {heading}: the warning comes after the step"
    )


#: (page, a sentence's start, what it must also say: that the code runs with your rights)
OUTSIDE_CODE = [
    ("README.md", "Fourteen extensions are published", "runs with your rights"),
    ("README.md", "2. Check it:", "SHA256SUMS"),
    ("comfyui/README.md", "2. Put this folder into ComfyUI's `custom_nodes`", "with your rights"),
]


@pytest.mark.parametrize(
    ("name", "start", "says"), OUTSIDE_CODE, ids=[o[1][:30] for o in OUTSIDE_CODE]
)
def test_a_step_running_outside_code_says_so(name, start, says):
    text = page(name)
    at = text.index(start)
    paragraph = text[at : text.find("\n\n", at)]
    assert says in paragraph, f"{name}: {start!r} no longer says {says!r}"


def test_the_keys_are_removed_before_the_program():
    steps = section(page("README.md"), "### Uninstalling")
    assert steps.index("boorulab auth clear") < steps.index("pipx uninstall boorulab")
