"""The docs site in docs/: its pages, its links, and its feature catalogue's coverage.

These read the Markdown and the code, so they run without Zensical:

- every page is in the nav and every nav entry is a page; each has its front matter (what
  kind of page it is, against which version it was checked, who owns it) and one
  title;
- catalogue entries keep their shape: a feature as the heading, a stable id, a short body,
  and a "Use it from:" line;
- every relative link and #anchor resolves, and so do links to this repository's own
  files on GitHub;
- public pages keep to the project's words;
- every user-facing item the code offers (tests/docs_inventory.py) has a place in the
  catalogue (tests/docs_coverage.toml).

With ``BOORULAB_DOCS_SITE`` naming a built site (``zensical build`` writes ``site/``), the
tests also check what only a build shows: links in the built pages, included README
sections among them, the page language and titles, and that the search index puts set
questions on the entries that answer them.

``BOORULAB_DOCS_RELEASE=1`` is for publishing: a page still marked ``!!! pending``, or an
item placed only on a page and not yet in an entry, fails.
"""

from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
import tomllib
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

from boorulab._version import __version__
from tests.docs_inventory import inventory

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
CONFIG = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))["project"]
COVERAGE = tomllib.loads((ROOT / "tests" / "docs_coverage.toml").read_text(encoding="utf-8"))
RELEASE = os.environ.get("BOORULAB_DOCS_RELEASE") == "1"
SITE = os.environ.get("BOORULAB_DOCS_SITE")

REPO_BLOB = "https://github.com/bi-toru-to/boorulab/blob/main/"
EXTENSIONS_TREE = "https://github.com/bi-toru-to/boorulab-extensions/tree/main/"
#: The extensions are published from their own repository; boorulab's copy has none of them.
EXTENSIONS_HERE = (ROOT / "extensions").is_dir()
PAGE_TYPES = {"tutorial", "how-to", "reference", "explanation"}
#: Where each kind of item is used from, as a catalogue entry's "Use it from:" line says it.
USED_FROM = {
    "cli": "Command line",
    "stage": "Command line",
    "screen": "App",
    "panel": "App",
    "view": "App",
    "dialog": "App",
    "comfyui": "ComfyUI",
    "tool": "Language models",
    "extension": "Extension",
}
PLACES = {"App", "Command line", "Library", "ComfyUI", "Language models"}
#: Words public docs don't use: the project's vocabulary, and internal records and
#: promises.
BANNED = [
    r"\bdatasets?\b",
    r"\btraining\b",
    r"\bscrap(?:e|ing|er)\b",
    r"\bphases?\b",
    r"coming soon",
    r"\bplanned\b",
    r"\bTODO\b",
    r"\broadmap\b",
]


# -- reading pages ---------------------------------------------------------------------------


def pages() -> list[Path]:
    return sorted(DOCS.rglob("*.md"))


def rel(path: Path) -> str:
    return path.relative_to(DOCS).as_posix()


def nav_pages(nav: list | None = None) -> Iterator[str]:
    for item in CONFIG["nav"] if nav is None else nav:
        if isinstance(item, str):
            yield item
        else:
            for value in item.values():
                yield from ([value] if isinstance(value, str) else nav_pages(value))


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.index("\n---\n", 4)
    meta = dict(line.split(": ", 1) for line in text[4:end].splitlines() if line.strip())
    return meta, text[end + 5 :]


def prose(text: str) -> str:
    """The page without its front matter, fenced code and inline code."""
    body = split_front_matter(text)[1]
    body = re.sub(r"^[ \t]*```.*?^[ \t]*```", "", body, flags=re.M | re.S)
    return re.sub(r"`[^`\n]+`", "", body)


def slug(heading: str) -> str:
    """Python-Markdown's toc slug, which Zensical uses for headings with no {#id}."""
    value = unicodedata.normalize("NFKD", heading).encode("ascii", "ignore").decode()
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


def github_slug(heading: str) -> str:
    """GitHub's anchor for a heading in a file it shows."""
    value = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return value.replace(" ", "-")


HEADING = re.compile(r"^(#{1,6}) (.+?)(?: \{#([\w-]+)\})?[ \t]*$", re.M)


def anchors(path: Path) -> set[str]:
    text = prose(path.read_text(encoding="utf-8"))
    return {given or slug(title) for _, title, given in HEADING.findall(text)}


def github_anchors(path: Path) -> set[str]:
    """The anchors in a file that GitHub shows. It doesn't know the docs site's ``{#id}``,
    and takes it for words of the heading."""
    text = re.sub(r"^[ \t]*```.*?^[ \t]*```", "", path.read_text("utf-8"), flags=re.M | re.S)
    return {github_slug(title) for title in re.findall(r"^#{1,6} (.+?)[ \t]*$", text, re.M)}


# -- catalogue entries -----------------------------------------------------------------------

ENTRY = re.compile(r"^## (.+?)(?: \{#([\w-]+)\})?\n(.*?)(?=^## |^!!! |\Z)", re.M | re.S)
#: Catalogue pages whose entries follow the contract; not-included.md's say what's left out.
NOT_ENTRIES = {"features/index.md", "features/not-included.md"}


def entries(path: Path) -> list[tuple[str, str | None, str]]:
    return [
        (t, i or None, b.strip())
        for t, i, b in ENTRY.findall(prose(path.read_text(encoding="utf-8")))
    ]


def catalogue_pages() -> list[Path]:
    return [p for p in sorted((DOCS / "features").glob("*.md")) if rel(p) not in NOT_ENTRIES]


def entry_ids() -> dict[str, tuple[str, str]]:
    """Every entry's place ("features/save.md#named-folders") -> (title, body)."""
    found = {}
    for path in [*catalogue_pages(), DOCS / "features" / "not-included.md"]:
        for title, ident, body in entries(path):
            if ident:
                found[f"{rel(path)}#{ident}"] = (title, body)
    return found


def used_from(body: str) -> list[str]:
    line = next((x for x in body.splitlines() if x.startswith("Use it from: ")), "")
    return [
        part.strip() for part in line.removeprefix("Use it from: ").split(" · ") if part.strip()
    ]


# -- pages and the nav -----------------------------------------------------------------------


def test_every_page_is_in_the_nav_and_every_nav_entry_is_a_page():
    on_disk = {rel(p) for p in pages()}
    in_nav = list(nav_pages())
    assert len(in_nav) == len(set(in_nav)), "a page is in the nav twice"
    assert sorted(set(in_nav) - on_disk) == [], "in the nav, but no such page"
    assert sorted(on_disk - set(in_nav)) == [], "a page that isn't in the nav"


@pytest.mark.parametrize("path", pages(), ids=rel)
def test_each_page_says_what_it_is_what_it_was_checked_against_and_who_owns_it(path):
    meta, body = split_front_matter(path.read_text(encoding="utf-8"))
    assert meta.get("type") in PAGE_TYPES, f"type: one of {sorted(PAGE_TYPES)}"
    assert "checked" not in meta, "no date: the version says what the page was checked against"
    assert meta.get("version") == __version__, "checked against an older version: check it again"
    assert meta.get("owner")
    titles = re.findall(r"^# .+", prose(body), re.M)
    assert len(titles) == 1, f"one title (# …) per page, found {titles}"


# -- the catalogue ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", catalogue_pages(), ids=rel)
def test_catalogue_entries_keep_their_shape(path):
    problems = []
    for title, ident, body in entries(path):
        where = f"{rel(path)}: {title!r}"
        if title.endswith("?"):
            problems.append(f"{where}: name the feature, not a question")
        if not ident:
            problems.append(f"{where}: give it a stable {{#id}}")
        text = "\n".join(x for x in body.splitlines() if not x.startswith("Use it from: "))
        words = len(text.split())
        sentences = len(re.findall(r"[.!?](?:\s|$)", text))
        if words > 80 or sentences > 4:
            problems.append(
                f"{where}: {words} words, {sentences} sentences; keep it to about 80 and 4"
            )
        places = used_from(body)
        if not places:
            problems.append(f"{where}: no 'Use it from:' line")
        for i, part in enumerate(places):
            link = part.startswith("[")
            if link and i != len(places) - 1:
                problems.append(f"{where}: the link goes last on 'Use it from:'")
            if not link and part not in PLACES and not part.startswith("Extension "):
                problems.append(f"{where}: 'Use it from:' doesn't know {part!r}")
    assert problems == []


def test_left_out_features_have_ids_and_stay_short():
    path = DOCS / "features" / "not-included.md"
    for title, ident, body in entries(path):
        assert ident, f"{title!r}: give it a stable {{#id}}"
        assert len(body.split()) <= 80, f"{title!r}: keep it to about 80 words"


def test_stubs_are_only_allowed_before_release():
    pending = [rel(p) for p in pages() if "!!! pending" in p.read_text(encoding="utf-8")]
    if RELEASE:
        assert pending == [], "pages still marked pending"


# -- links -----------------------------------------------------------------------------------

LINK = re.compile(r"\]\(([^)\s]+)\)")
SNIPPET = re.compile(r'^--8<-- "([^":]+)(?::([\w-]+))?"', re.M)


def check_link(page: Path, target: str) -> str | None:
    """What's wrong with one link, or None."""
    if target.startswith(REPO_BLOB):
        path, _, anchor = target.removeprefix(REPO_BLOB).partition("#")
        local = ROOT / unquote(path)
        if not local.is_file():
            return f"{target}: no {path} in this repository"
        if anchor and local.suffix == ".md" and anchor not in github_anchors(local):
            return f"{target}: no #{anchor} in {path}"
        return None
    if target.startswith(EXTENSIONS_TREE):
        name = target.removeprefix(EXTENSIONS_TREE).strip("/").split("/")[0]
        if not EXTENSIONS_HERE or (ROOT / "extensions" / name).is_dir():
            return None
        return f"{target}: no extension {name}"
    if urlsplit(target).scheme or target.startswith("mailto:"):
        return None  # listed by test_external_links, not fetched
    path, _, anchor = target.partition("#")
    dest = (page.parent / unquote(path)).resolve() if path else page
    if not dest.is_file():
        return f"{target}: no such file"
    if DOCS not in dest.parents:
        return f"{target}: outside docs/; link to it on GitHub ({REPO_BLOB}…)"
    if anchor and dest.suffix == ".md" and anchor not in anchors(dest):
        return f"{target}: no #{anchor} in {rel(dest)}"
    return None


@pytest.mark.parametrize("path", pages(), ids=rel)
def test_links_resolve(path):
    text = prose(path.read_text(encoding="utf-8"))
    problems = [p for t in LINK.findall(text) if (p := check_link(path, t))]
    for name, section in SNIPPET.findall(path.read_text(encoding="utf-8")):
        source = ROOT / name
        if not source.is_file():
            problems.append(f"includes {name}, which doesn't exist")
        elif section and f"--8<-- [start:{section}]" not in source.read_text(encoding="utf-8"):
            problems.append(f"includes {name}:{section}, which has no such section")
    assert problems == []


@pytest.mark.parametrize(
    "name", ["README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "comfyui/README.md"]
)
def test_links_on_the_pages_read_on_github_lead_somewhere(name):
    """A link into this repository leads to a file that is there, and to a part by the name
    GitHub gives it. For a heading with a ``{#id}``, link to the docs site: on GitHub the
    page opens, but not at that part."""
    page = ROOT / name
    problems = []
    for target in LINK.findall(prose(page.read_text(encoding="utf-8"))):
        path, _, anchor = target.removeprefix(REPO_BLOB).partition("#")
        if urlsplit(path).scheme:
            continue  # elsewhere on the web: not fetched
        base = ROOT if target.startswith(REPO_BLOB) else page.parent
        dest = (base / unquote(path)).resolve() if path else page
        if not dest.exists():
            problems.append(f"{target}: no such file")
        elif anchor and dest.suffix == ".md" and anchor not in github_anchors(dest):
            problems.append(f"{target}: GitHub knows no #{anchor} there")
    assert problems == []


def test_the_readme_gives_the_build_cost_its_source_gives():
    """The README can't include a section, so its copy of the build's cost is checked against
    the one place it lives, measured.md, which the site's pages include."""
    source = (DOCS / "measured.md").read_text(encoding="utf-8")
    part = source[source.index("[start:build-cost]") : source.index("[end:build-cost]")]
    figures = re.findall(r"about ([\d.]+ GB|\d+ minutes)", part)
    assert len(figures) == 4, figures
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    missing = [f for f in figures if f"about {f}" not in readme and f"at most {f}" not in readme]
    assert missing == [], f"the README no longer gives {missing}, as measured.md does"


def _set_version():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "set_version", ROOT / "scripts" / "set_version.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_page_beside_the_code_says_what_it_was_checked_against():
    """As the site's footer does for its pages, each page beside the code ends naming the
    version it was checked against and its owner, and no date."""
    beside = _set_version().beside()
    # The extensions' pages are there only where the extensions are (not in the public repo).
    core = {"CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "comfyui/README.md"}
    assert core <= {p.relative_to(ROOT).as_posix() for p in beside}, beside
    expected = f"Checked against BooruLab {__version__} by bi-toru-to."
    stale = [
        rel(p) if DOCS in p.parents else p.relative_to(ROOT).as_posix()
        for p in beside
        if p.read_text(encoding="utf-8").rstrip().splitlines()[-1] != expected
    ]
    assert stale == [], f"these don't end with {expected!r}"


def test_no_page_names_the_day_it_was_checked_or_measured():
    """The version says what a page holds for; a day only makes it look old. The date of an
    export that was measured is another matter: it names the file."""
    said = re.compile(r"\b(?:checked|measured|tested)\s+on\s+\d{4}-\d\d-\d\d", re.I)
    read = [ROOT / "README.md", *pages(), *_set_version().beside()]
    dated = [
        p.relative_to(ROOT).as_posix() for p in read if said.search(p.read_text(encoding="utf-8"))
    ]
    assert dated == []


def test_the_steps_name_the_exports_e621s_page_says_are_needed():
    """The README's and build-a-database's steps for files downloaded by hand each name the
    exports to get, a copy of e621's page's table (a step can't send the reader away for
    it): they must agree."""
    table = (DOCS / "sites" / "e621.md").read_text(encoding="utf-8")
    rows = dict(re.findall(r"^\| `(\w+)` \| (Needed|Optional)", table, re.M))
    assert {"posts", "tags", "pools", "tag_aliases"} <= set(rows), rows
    needed = {name for name, kind in rows.items() if kind == "Needed"}
    for page in (ROOT / "README.md", DOCS / "sites" / "build-a-database.md"):
        text = re.sub(r"\s+", " ", page.read_text(encoding="utf-8"))
        said = re.search(
            r"you need `(\w+)` and `(\w+)`; `(\w+)` and `(\w+)` are optional", text, re.I
        )
        assert said, f"{page.name}: the download step's list of exports"
        assert set(said.groups()[:2]) == needed, page.name
        assert all(rows.get(name) == "Optional" for name in said.groups()[2:]), page.name


def test_included_readme_sections_link_to_github_not_to_relative_paths():
    """The site shows these sections from its own pages, so a README-relative link breaks there."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    problems = []
    for name in re.findall(r"--8<-- \[start:([\w-]+)\]", readme):
        part = readme[readme.index(f"[start:{name}]") : readme.index(f"[end:{name}]")]
        part = re.sub(r"^[ \t]*```.*?^[ \t]*```", "", part, flags=re.M | re.S)
        for target in LINK.findall(part):
            if not urlsplit(target).scheme:
                problems.append(f"README {name}: {target}")
    assert problems == []


def test_external_links():
    """Listed, so a reviewer can see them; fetched by nobody, so the tests stay offline."""
    found = {t for p in pages() for t in LINK.findall(prose(p.read_text(encoding="utf-8")))}
    external = sorted(t for t in found if urlsplit(t).scheme in ("http", "https"))
    assert all(" " not in t for t in external)


# -- words -----------------------------------------------------------------------------------


@pytest.mark.parametrize("path", pages(), ids=rel)
def test_public_pages_keep_to_the_projects_words(path):
    text = prose(path.read_text(encoding="utf-8"))
    found = [m.group(0) for pattern in BANNED for m in re.finditer(pattern, text, re.I)]
    assert found == []


# -- coverage --------------------------------------------------------------------------------


def place_of(item: str) -> str | None:
    """Where coverage.toml puts an item: an exact key, else the first pattern that matches."""
    if item in COVERAGE["internal"] or any(
        any(c in key for c in "*?[") and fnmatch.fnmatchcase(item, key)
        for key in COVERAGE["internal"]
    ):
        return "internal"
    if item in COVERAGE["place"]:
        return COVERAGE["place"][item]
    for key, value in COVERAGE["place"].items():
        if any(c in key for c in "*?[") and fnmatch.fnmatchcase(item, key):
            return value
    return None


def test_every_user_facing_item_has_a_place_in_the_catalogue():
    unplaced = [item for item in inventory() if place_of(item) is None]
    assert unplaced == [], "add each to tests/docs_coverage.toml: an entry, a page, or [internal]"


def test_the_inventory_lists_boorulabs_own_stages_whatever_this_process_has_loaded():
    # A command loads the installed extensions into the registry, and the stages
    # stay: an extension's are its own entry's, not BooruLab's.
    from boorulab.runner import STAGES
    from boorulab.runner.stages import StageSpec

    from tests.docs_inventory import stages

    def run(ctx: object) -> None:
        return None

    run.__module__ = "an_extension"
    STAGES.add(StageSpec(name="an_extensions_stage", run=run))
    # BooruLab's own, registered with an argument filled in: still BooruLab's.
    filled = functools.partial(STAGES.get("download").run)
    STAGES.add(StageSpec(name="a_filled_in_stage", run=filled))
    try:
        listed = stages()
        assert "stage:an_extensions_stage" not in listed
        assert "stage:a_filled_in_stage" in listed
        assert {"stage:download", "stage:tag_files", "stage:resize"} <= set(listed)
    finally:
        STAGES.discard("an_extensions_stage")
        STAGES.discard("a_filled_in_stage")


def test_every_place_exists():
    ids = entry_ids()
    problems = []
    for key, place in COVERAGE["place"].items():
        page, _, anchor = place.partition("#")
        if not (DOCS / page).is_file():
            problems.append(f"{key}: no page {page}")
        elif anchor and place not in ids:
            problems.append(f"{key}: no entry #{anchor} on {page}")
        elif not anchor and RELEASE:
            problems.append(f"{key}: only a page, {page}; it needs an entry")
    for key, reason in COVERAGE["internal"].items():
        if not reason.strip():
            problems.append(f"{key}: internal, but no reason given")
    assert problems == []


def test_no_mapping_is_stale():
    items = inventory()
    stale = [
        key
        for key in [*COVERAGE["place"], *COVERAGE["internal"]]
        if not (key.startswith("extension:") and not EXTENSIONS_HERE)
        and not any(
            fnmatch.fnmatchcase(item, key) if any(c in key for c in "*?[") else item == key
            for item in items
        )
    ]
    assert stale == [], "these name nothing the code offers any more"


def test_entries_say_where_their_items_are_used_from():
    ids = entry_ids()
    problems = []
    for item in inventory():
        place = place_of(item)
        if place in ids:
            needed = USED_FROM[item.split(":", 1)[0]]
            places = used_from(ids[place][1])
            if not any(p == needed or p.startswith(needed + " ") for p in places):
                problems.append(f"{place} covers {item}, so 'Use it from:' needs {needed!r}")
    assert problems == []


# -- the built site --------------------------------------------------------------------------

built = pytest.mark.skipif(not SITE, reason="set BOORULAB_DOCS_SITE to a built site to check it")
#: Questions a new reader asks, and the entry the site's search must find with their words.
FINDABLE = {
    "two sites in one grid": "features/sites/#several-sites",
    "name files by artist": "features/save/#named-folders",
    "upload": "features/not-included/#no-upload",
}
STOP = {"in", "one", "by", "a", "the", "of", "to", "can", "i"}


def site() -> Path:
    return Path(SITE or "site").resolve()


def html_pages() -> list[Path]:
    return sorted(site().rglob("*.html"))


@built
def test_built_links_resolve():
    """Catches what --strict misses: links in sections the pages include from the README."""
    problems = []
    for page in html_pages():
        html = page.read_text(encoding="utf-8")
        for target in re.findall(r'href="([^"]+)"', html):
            if urlsplit(target).scheme or target.startswith(("mailto:", "#", "data:")):
                continue
            path, _, anchor = target.partition("#")
            path = path.partition("?")[0]
            base = urlsplit(CONFIG["site_url"]).path  # 404.html links from the site's root
            if path.startswith(base):
                dest = (site() / unquote(path.removeprefix(base))).resolve()
            else:
                dest = (page.parent / unquote(path)).resolve()
            if dest.is_dir():
                dest = dest / "index.html"
            if not dest.exists():
                problems.append(f"{page.relative_to(site()).as_posix()}: {target}")
            elif (
                anchor
                and dest.suffix == ".html"
                and f'id="{anchor}"' not in dest.read_text(encoding="utf-8")
            ):
                problems.append(f"{page.relative_to(site()).as_posix()}: {target} (no anchor)")
    assert problems == []


@built
def test_built_pages_have_a_language_and_their_own_titles():
    for page in html_pages():
        html = page.read_text(encoding="utf-8")
        assert '<html lang="en"' in html, page
        title = re.search(r"<title>([^<]*)</title>", html)
        assert title and title.group(1).strip(), page


@built
@pytest.mark.parametrize("question", FINDABLE)
def test_search_finds_the_entry_with_a_readers_words(question):
    index = json.loads((site() / "search.json").read_text(encoding="utf-8"))
    items = {item["location"]: item for item in index["items"]}
    expected = FINDABLE[question]
    assert expected in items, f"{expected} isn't in the search index"
    text = re.sub(r"<[^>]+>", " ", f"{items[expected]['title']} {items[expected]['text']}").lower()
    words = set(re.split(index["config"]["separator"], text))
    missing = [w for w in question.lower().split() if w not in STOP and w not in words]
    assert missing == [], f"the entry doesn't use the reader's words {missing}"


def test_the_generated_reference_pages_are_current():
    """reference/cli.md, query-syntax.md, settings.md, site-profiles.md and the Python
    library's pages (reference/python/) are written from the code by
    scripts/docs_reference.py: a changed command, option, signature or docstring shows
    here, and so does a public name with no place in those pages or a public method with
    no docstring."""
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "docs_reference.py"), "--check"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_source_link_is_the_same_whatever_folder_the_clone_is_in(tmp_path, monkeypatch):
    """GitHub checks a repository out into a folder of its name inside another of its name:
    boorulab/boorulab/boorulab/..."""
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("docs_python", ROOT / "scripts/docs_python.py")
    assert spec and spec.loader
    docs_python = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "docs_python", docs_python)  # its dataclasses ask for it
    spec.loader.exec_module(docs_python)
    for clone in ("src", "boorulab", "boorulab/boorulab"):
        package = tmp_path / clone / "boorulab"
        file = package / "options" / "profile.py"
        shown = docs_python.in_package(str(file), str(package / "__init__.py"))
        assert shown == "options/profile.py", clone


def test_the_cli_reference_gives_each_default_once():
    """An option whose help says its default ("(default: no limit)") isn't given it again
    from the code: the two can read as different values ("keep each file's own", `same`)."""
    text = (DOCS / "reference" / "cli.md").read_text(encoding="utf-8")
    twice = [
        row
        for row in text.splitlines()
        if row.startswith("| `") and "(default" in row and " Default: `" in row
    ]
    assert twice == []


def test_the_site_modules_page_shows_every_hook():
    """The page says it gives the hooks, what each is given and returns: each of the
    site's hooks has a section with a sample that registers it (tests/test_docs_steps.py
    runs them)."""
    from boorulab.sites.base import HOOKS

    text = (DOCS / "reference" / "site-modules.md").read_text(encoding="utf-8")
    samples = re.findall(r"^```python\n(.*?)^```", text, re.M | re.S)
    shown = {hook for hook in HOOKS for sample in samples if f'name="mybooru", {hook}=' in sample}
    assert shown == set(HOOKS)
    assert f"the {len(HOOKS)} hooks" in re.sub(r"\s+", " ", text).replace("four", "4")


def test_the_readmes_links_to_the_site_name_its_pages():
    """The README links to the published site's pages; each is a page here."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    site = CONFIG["site_url"]
    problems = []
    for url in sorted(set(re.findall(re.escape(site) + r"[^)\s\"]*", readme))):
        path = url[len(site) :].split("#")[0].strip("/")
        candidates = (
            [DOCS / f"{path}.md", DOCS / path / "index.md"] if path else [DOCS / "index.md"]
        )
        if not any(c.is_file() for c in candidates):
            problems.append(url)
    assert problems == []
