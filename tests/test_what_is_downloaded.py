"""What "download" may be said of.

A database is a site's records: each post's tags and details as they were on a date. It
holds no images or videos, which reach the disk only when posts are saved. A text that
says a site, a catalogue, a database or posts are downloaded promises the opposite, so
none may: "download" takes export files (or an image, a video, a file) as its object,
and what is made of the export files is said by its result, a database built.

"Fetch" is the word for what comes through a site's API, and there too it is posts' tags
and details that come, so a text BooruLab shows may not say posts are fetched: a job that
reads "fetching posts" looks like one that brings the posts themselves.

Read here: every text BooruLab can show (the translators' template) and every page.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_THING = r"(?:sites?|boorus?|imageboards?|catalogues?|databases?|posts?)"
_BEFORE = (
    r"(?:(?:a|an|the|this|that|these|those|its|their|your|every|each|all|any|whole|entire"
    r"|more|new|newer|\w+'s)\s+)*"
)
MISLEADING = [
    # "download the site", "downloads its posts", "downloading a whole catalogue"; not
    # "download a site's exports" or "downloads post files".
    re.compile(
        rf"\bdownload(?:s|ed|ing)?\s+{_BEFORE}{_THING}\b(?!'s?\b)(?![-_])(?!\s+files?\b)", re.I
    ),
    # "Download {site}", where a name stands for the whole of it.
    re.compile(r"\bdownload(?:s|ed|ing)?\s+\{(?:site|title|name|db|database)\}(?!'s)", re.I),
    # "the catalogue is downloaded", "posts are then downloaded".
    re.compile(
        rf"\b{_THING}\s+(?:is|are|was|were|gets?|will be|can be|being)\s+(?:\w+\s+)?downloaded\b",
        re.I,
    ),
]
# "fetch posts", "fetching a search's posts"; not "fetch posts' tags and details", "fetches
# the tags and details of its posts" or "fetch each post's file".
FETCHED_WHOLE = re.compile(
    rf"\bfetch(?:es|ed|ing)?\s+{_BEFORE}posts?\b(?!')(?![-_])(?!\s+files?\b)", re.I
)


def _a_site_by_name() -> re.Pattern[str]:
    """ "Download e621": a site by the name or title its profile gives, whichever sites
    there are."""
    from boorulab.sites import listed_sites

    names = sorted({re.escape(n) for s in listed_sites() for n in (s.name, s.title) if n})
    return re.compile(rf"\bdownload(?:s|ed|ing)?\s+(?:{'|'.join(names)})\b(?!'s?\b)", re.I)


def misleading(text: str) -> list[str]:
    """Each place ``text`` says one of those things is downloaded."""
    flat = " ".join(text.split())
    patterns = [*MISLEADING, _a_site_by_name()]
    return [found.group(0) for pattern in patterns for found in pattern.finditer(flat)]


def shown_texts() -> list[str]:
    template = json.loads(
        (ROOT / "boorulab" / "locales" / "template.json").read_text(encoding="utf-8")
    )
    return [key for key in template if not key.startswith("@")]


def pages() -> list[Path]:
    top = [ROOT / name for name in ("README.md", "SECURITY.md", "CHANGELOG.md", "CONTRIBUTING.md")]
    return [p for p in [*top, *sorted((ROOT / "docs").rglob("*.md"))] if p.is_file()]


@pytest.mark.parametrize(
    "text",
    [
        "Download e621",
        "Download {site}",
        "download the whole site",
        "It downloads its posts",
        "downloading a booru's catalogue",
        "the catalogue is downloaded",
        "posts are then downloaded",
        "Download the database",
    ],
)
def test_the_rule_catches_what_it_is_for(text):
    assert misleading(text)


@pytest.mark.parametrize(
    "text",
    [
        "Download the exports and build",
        "Download a site's exports into it…",
        "downloads {title}'s export files and builds",
        "nothing to download",
        "No images or videos are downloaded.",
        "It holds no images or videos: those are downloaded only when you save posts.",
        "Downloads post files from the static CDN.",
        "A post's file that could not be downloaded",
    ],
)
def test_the_rule_leaves_what_is_true_alone(text):
    assert misleading(text) == []


def test_no_text_the_program_shows_says_a_site_or_its_posts_are_downloaded():
    found = {text: misleading(text) for text in shown_texts() if misleading(text)}
    assert found == {}, "say what is downloaded: the export files, or an image or a video"


@pytest.mark.parametrize(
    "text", ["fetch posts", "fetching posts", "fetch a search's posts through its API"]
)
def test_the_rule_for_fetch_catches_what_it_is_for(text):
    assert FETCHED_WHOLE.search(text)


@pytest.mark.parametrize(
    "text",
    [
        "fetch posts' tags and details",
        "Keep these… fetches the tags and details of its posts into a database.",
        "fetch the tags and details of a search's posts through its API",
        "Fetch each post's file into the batch's folder",
    ],
)
def test_the_rule_for_fetch_leaves_what_is_true_alone(text):
    assert FETCHED_WHOLE.search(text) is None


def test_no_text_the_program_shows_says_posts_are_fetched():
    found = [text for text in shown_texts() if FETCHED_WHOLE.search(" ".join(text.split()))]
    assert found == [], "say what is fetched: the posts' tags and details"


@pytest.mark.parametrize("path", pages(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_page_says_a_site_or_its_posts_are_downloaded(path):
    found = []
    for paragraph in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
        found += [(hit, " ".join(paragraph.split())[:120]) for hit in misleading(paragraph)]
    assert found == [], "say what is downloaded: the export files, or an image or a video"


def test_what_a_database_holds_is_said_wherever_exports_are_chosen():
    """The same sentence: in the command's help and its plan, and in the app's dialogs."""
    from boorulab.__main__ import build_parser
    from boorulab.api.site_exports import what_a_database_holds

    said = what_a_database_holds()
    assert "tags and details" in said and "no images or videos" in said
    assert "2026-01-01" in what_a_database_holds("2026-01-01")
    script = (ROOT / "boorulab/gui/static/js/sources.js").read_text(encoding="utf-8")
    joined = re.sub(r"""["']\s*\+\s*["']""", "", script)  # a text written in two halves
    assert said in joined, "the app's own copy of the sentence has drifted"
    subparsers = next(a for a in build_parser()._actions if a.dest == "command")
    db = next(a for a in subparsers.choices["db"]._actions if a.dest == "db_command")
    for command in ("download", "update"):
        text = " ".join(db.choices[command].description.split())
        assert "tags and details" in text and "mages" in text and "videos" in text, command
