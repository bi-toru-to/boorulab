"""The README's translations keep up with it in everything but the words.

A translation has the README's headings, commands, sample output, code, links and pictures, in
the same order, and names the same version: a step changed in the README fails here until each
translation has it. Whether the words say the same is for a reader to judge.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from boorulab import __version__

ROOT = Path(__file__).resolve().parent.parent
TRANSLATIONS = ["README.ja.md", "README.zh-Hans.md", "README.ru.md"]
HERE = "https://github.com/bi-toru-to/boorulab"
FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```", re.M | re.S)
LINK = re.compile(r"(?:\]\(|href=\")([^)\s\"]+)[)\"]")


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def prose(text: str) -> str:
    return FENCE.sub("", text)


def headings(text: str) -> list[tuple[str, str]]:
    return re.findall(r"^(#{2,6}) (.+?)[ \t]*$", prose(text), re.M)


def anchor(heading: str) -> str:
    """GitHub's anchor for a heading."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def links(text: str) -> list[str]:
    """Where the page leads, a part of itself named by its place among the headings. The
    links between the README's languages, which each page has its own of, are left out."""
    places = {anchor(title): f"heading {n}" for n, (_, title) in enumerate(headings(text))}
    found = []
    for target in LINK.findall(prose(text)):
        path, _, part = target.partition("#")
        if path in ("", HERE, f"{HERE}/blob/main/README.md") and part:
            assert part in places, f"no heading has the anchor #{part}"
            found.append(places[part])
        elif not re.fullmatch(r"README(\.[\w-]+)?\.md", target):
            found.append(target)
    return found


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_a_translation_has_the_readmes_parts(name):
    english, text = read("README.md"), read(name)
    assert [level for level, _ in headings(text)] == [level for level, _ in headings(english)]
    for what, pattern in {
        "code and sample output": FENCE,
        "pictures": re.compile(r'<img src="([^"]+)"'),
        "numbered steps": re.compile(r"^\d+\. ", re.M),
        "list items": re.compile(r"^- ", re.M),
        "table rows": re.compile(r"^\| ", re.M),
        "quoted notes": re.compile(r"^> \*\*", re.M),
    }.items():
        assert pattern.findall(text) == pattern.findall(english), what


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_a_translation_leads_where_the_readme_does(name):
    # Sorted: another language may name two pages of one sentence the other way round.
    assert sorted(links(read(name))) == sorted(links(read("README.md")))


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_a_translation_names_the_same_commands_and_files(name):
    def code(text: str) -> set[str]:
        return set(re.findall(r"`([^`\n]+)`", prose(text)))

    # A tag typed as an exclusion is an example in the reader's own language.
    ours, english = code(read(name)), code(read("README.md")) - {"-exclusions"}
    assert english - ours == set(), "in the README only"
    assert {c for c in ours - english if not c.startswith("-")} == set(), "in the translation only"


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_a_translation_covers_this_version(name):
    last = read(name).rstrip().splitlines()[-1]
    assert f" BooruLab {__version__}" in last, last


def test_the_readmes_link_to_each_other():
    pages = ["README.md", *TRANSLATIONS]
    for page in pages:
        opening = read(page).split("\n## ", 1)[0]
        assert {p for p in pages if f"]({p})" in opening} == set(pages) - {page}, page
