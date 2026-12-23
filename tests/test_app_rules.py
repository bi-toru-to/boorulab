"""Rules the app keeps, checked over its files so a later edit cannot break them quietly.

* Layers: the library never imports the web app; the service never imports HTTP code.
* Theming: the stylesheet uses only design tokens, so a theme -- a CSS file that
  redefines the tokens -- restyles everything, and nothing is left in a fixed colour.
* Safety: the front end builds elements, never markup from strings, and never
  evaluates code; it loads nothing from another site.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "boorulab"
STATIC = PACKAGE / "gui" / "static"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            names.add(prefix + (node.module or ""))
    return names


def test_the_library_never_imports_the_web_app():
    for path in PACKAGE.rglob("*.py"):
        rel = path.relative_to(PACKAGE)
        if rel.parts[0] == "gui" or path.name == "cli_app.py":
            continue
        assert not any("gui" in name.split(".") for name in _imports(path)), rel


def test_the_service_knows_nothing_of_http():
    for path in (PACKAGE / "service").rglob("*.py"):
        names = _imports(path)
        assert not any(n.split(".")[0] in ("aiohttp", "http") or "gui" in n for n in names), path


def test_the_stylesheet_uses_only_tokens():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", css), "a raw colour in app.css"
    assert not re.findall(r"\b(?:rgb|rgba|hsl|hsla)\(", css), "a raw colour in app.css"
    assert "font-family:" not in css.replace("font-family: var(", ""), "a raw font in app.css"


def test_every_theme_only_sets_tokens_that_exist():
    tokens = set(
        re.findall(r"(--[\w-]+):", (STATIC / "css" / "tokens.css").read_text(encoding="utf-8"))
    )
    for theme in (STATIC / "themes").glob("*.css"):
        text = theme.read_text(encoding="utf-8")
        assert re.search(r"/\*\s*Theme:", text), f"{theme.name} has no '/* Theme: Name */' label"
        unknown = set(re.findall(r"(--[\w-]+):", text)) - tokens
        assert not unknown, f"{theme.name} sets tokens nothing reads: {unknown}"


_CJK_TOKENS = {"--font-cjk", "--font-cjk-serif", "--font-cjk-mono"}


def _families(value):
    return {name.strip().strip("\"'").casefold() for name in value.split(",")}


def _without_comments(path):
    return re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)


def test_every_language_sets_its_own_cjk_fonts():
    """Japanese, both scripts of Chinese and Korean each set --font-cjk, --font-cjk-serif
    and --font-cjk-mono, and :root sets them for every other language."""
    css = _without_comments(STATIC / "css" / "tokens.css")
    rules = re.findall(r":root(?::where\(:lang\(([\w-]+)\)\))?\s*\{([^}]*)\}", css)
    first = dict(reversed(rules))  # a selector's first rule: :root's, not a media query's
    for language in ("", "ja", "zh-Hans", "zh-Hant", "ko"):
        tokens = set(re.findall(r"(--font-cjk[\w-]*):", first[language]))
        assert tokens == _CJK_TOKENS, language or ":root"


def test_a_theme_leaves_chinese_japanese_and_korean_fonts_to_the_language():
    """A built-in theme names no Chinese, Japanese or Korean font: its interface font
    takes one of the --font-cjk tokens, which follow the page's language, so Chinese is
    never drawn in a Japanese font's forms, nor Japanese in a Chinese one's."""
    css = _without_comments(STATIC / "css" / "tokens.css")
    cjk = set().union(*(_families(v) for v in re.findall(r"--font-cjk[\w-]*:\s*([^;]+);", css)))
    for theme in (STATIC / "themes").glob("*.css"):
        lists = dict(re.findall(r"(--font-[\w-]+):\s*([^;]+);", _without_comments(theme)))
        for token, value in lists.items():
            named = _families(value) & cjk
            assert not named, f"{theme.name} names {sorted(named)} in {token}"
        if "--font-ui" in lists:
            assert "var(--font-cjk" in lists["--font-ui"], f"{theme.name}: no --font-cjk"


#: Fonts macOS installs in a regular and a bold (Apple's "Fonts included with macOS"), and
#: those Ubuntu and Fedora install by default; names as the tests compare them.
_ON_A_MAC = {"avenir next condensed", "charter", "optima", "palatino", "system-ui"}
_ON_LINUX = {"noto sans", "noto serif", "system-ui"}
_BOLD_ONLY_ON_A_MAC = {"din alternate", "din condensed"}


def test_a_themes_font_is_there_on_a_mac_and_on_linux():
    """Before its --font-cjk token, a built-in theme names a font macOS has and one Linux
    has: the Noto CJK fonts have Latin and Russian letters too, so on Linux they would
    draw the whole interface. Nor does it name a font that a Mac has only in bold."""
    for theme in (STATIC / "themes").glob("*.css"):
        lists = dict(re.findall(r"(--font-[\w-]+):\s*([^;]+);", _without_comments(theme)))
        if "--font-ui" not in lists:
            continue
        before = _families(lists["--font-ui"].split("var(--font-cjk")[0])
        assert before & _ON_A_MAC, f"{theme.name}: no font of macOS's before --font-cjk"
        assert before & _ON_LINUX, f"{theme.name}: no font of Linux's before --font-cjk"
        assert not before & _BOLD_ONLY_ON_A_MAC, f"{theme.name}: a font a Mac has only in bold"


def test_every_picture_a_theme_names_is_there():
    """A built-in theme names its picture from the app's root, and ships it."""
    for theme in (STATIC / "themes").glob("*.css"):
        for url in re.findall(r'url\("([^"]+)"\)', _without_comments(theme)):
            assert url.startswith("/static/themes/"), f"{theme.name}: {url}"
            assert (STATIC / url.removeprefix("/static/")).is_file(), f"{theme.name}: {url}"


def test_the_front_end_never_builds_markup_from_strings():
    banned = re.compile(
        r"\.innerHTML\b|\.outerHTML\b|insertAdjacentHTML|document\.write|"
        r"\beval\(|new Function\(|setTimeout\(\s*['\"]"
    )
    for path in STATIC.rglob("*.js"):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert not banned.search(line), f"{path.relative_to(STATIC)}:{number}"


def test_the_front_end_loads_nothing_from_another_site():
    pattern = re.compile(r"""(?:src|href|import)\s*[=(]?\s*["'`]https?://""")
    for path in (
        list(STATIC.rglob("*.js")) + list(STATIC.rglob("*.html")) + list(STATIC.rglob("*.css"))
    ):
        assert not pattern.search(path.read_text(encoding="utf-8")), path


def test_every_import_points_down_and_none_go_round():
    """CONTRIBUTING's layer table, kept: every module in a layer, every import (inside
    functions too) to the same layer or a lower one, and no cycle."""
    from .import_graph import Graph

    graph = Graph()
    assert graph.cycles() == []
    assert graph.upward() == []
    assert graph.unlisted() == []


def test_importing_the_package_loads_nothing_heavy():
    """``import boorulab`` costs milliseconds: polars, pydantic, numpy and aiohttp arrive
    with the first name used, and every public name is still there."""
    import json
    import subprocess
    import sys

    code = (
        "import json, sys, boorulab;"
        "heavy = sorted(m for m in ('polars', 'pydantic', 'numpy', 'aiohttp', 'pyvips')"
        " if m in sys.modules);"
        "missing = [n for n in boorulab.__all__ if not hasattr(boorulab, n)];"
        "print(json.dumps({'heavy': heavy, 'missing': missing,"
        " 'query': 'min_score' in boorulab.Query.model_fields}))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    first = json.loads(done.stdout)
    # heavy is measured before any name is read; the names then all resolve.
    assert first["heavy"] == [] and first["missing"] == [] and first["query"]


@pytest.mark.parametrize("first", ["download", "DownloadReport"])
def test_download_can_be_called_whichever_name_was_read_first(first, tmp_path):
    """``boorulab.download`` is the function until its package is imported, and the
    package after: reading ``DownloadReport`` imports it. Either can be called."""
    import os
    import subprocess
    import sys

    code = (
        f"import boorulab, polars as pl; boorulab.{first};"
        "empty = pl.DataFrame(schema={'id': pl.UInt32, 'md5': pl.String, 'file_ext': pl.String});"
        "print(type(boorulab.download(empty, 'nowhere')).__name__)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={**os.environ, "BOORULAB_CONFIG_DIR": str(tmp_path / "config")},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.stdout.strip() == "DownloadReport", done.stderr


def test_every_text_colour_is_readable_in_every_theme():
    """WCAG AA for body text: every ink token at 4.5:1 or more on every ground, in the
    built-in tokens and each theme that changes them."""

    def tokens(text):
        return {k: v.lower() for k, v in re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})\b", text)}

    def luminance(hex_colour):
        channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    def ratio(a, b):
        high, low = sorted((luminance(a), luminance(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    base = tokens((STATIC / "css" / "tokens.css").read_text(encoding="utf-8"))
    for theme in [None, *sorted((STATIC / "themes").glob("*.css"))]:
        merged = dict(base)
        if theme is not None:
            merged.update(tokens(theme.read_text(encoding="utf-8")))
        grounds = [merged[k] for k in ("--bg", "--surface", "--surface-2", "--surface-sunk")]
        for ink in ("--ink", "--ink-2", "--ink-3"):
            worst = min(ratio(merged[ink], g) for g in grounds)
            assert worst >= 4.5, f"{ink} in {theme.name if theme else 'tokens.css'}: {worst:.2f}"
