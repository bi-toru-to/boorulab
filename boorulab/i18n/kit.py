"""A translation kit: every text BooruLab shows, with its context, for translating
elsewhere -- and the import of what comes back.

:func:`make_kit` writes a folder a translator (a person, or a model in another session)
needs nothing beyond: the brief (``README.md``), the glossary of core terms, the texts
in parts by where they appear -- each with its placeholders, plural forms, whether it is
a short label, and the code that shows it -- a standalone ``check.py``, and an empty
``out/`` for the results. :func:`import_kit` reads ``out/<code>/``, checks it as
``boorulab locale check`` does, and writes the language's file.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..text_input import ENCODING
from . import PLURAL_FORMS, _CODE, _NONE, _SLAVIC, template_keys
from .tools import Problem, Text, check, fresh_texts

__all__ = ["ASSETS", "PARTS", "Imported", "import_kit", "make_kit", "part_of", "where_of"]

#: The brief, the glossary and the checker, copied into every kit.
ASSETS = Path(__file__).resolve().parent / "kit_files"

#: The parts a kit is split into, in order: (file name, what is in it).
PARTS = (
    (
        "01-app-shell",
        "the app's frame: menus, commands, Settings, dialogs, shared controls, themes",
    ),
    (
        "02-searching",
        "searching: the search box, chips, filters, the funnel, results, panels, tags",
    ),
    (
        "03-saving",
        "saving: the Save dialog, collections, history, tag files, resizing, option forms",
    ),
    ("04-sources", "sources: databases, sites, accounts, exports, building and fetching"),
    (
        "05-messages",
        "the library's messages and help: errors, warnings, progress, operations' help",
    ),
)

_JS = "gui/static/js/"
#: Where a text is seen, by the file that shows it (first match wins).
_WHERE = (
    (
        _JS + "core.js",
        "01-app-shell",
        "menus, commands, right-click menus, and the names and help of the screens, "
        "panels, results views and layouts",
    ),
    (_JS + "keyboard.js", "01-app-shell", "Settings > Keyboard and Help > Keyboard shortcuts"),
    (_JS + "dialogs.js", "01-app-shell", "Settings and the Help dialogs"),
    (_JS + "main.js", "01-app-shell", "the app's frame: header, notices, start-up"),
    (_JS + "layouts.js", "01-app-shell", "View > Layout: your own layouts"),
    (_JS + "embed.js", "01-app-shell", "the app inside ComfyUI"),
    (_JS + "core/", "01-app-shell", "shared controls: dialogs, menus, forms, tooltips"),
    ("built-in themes", "01-app-shell", "a theme's name (Settings, View > Theme)"),
    (_JS + "workbench/save", "03-saving", "the Save dialog"),
    (
        _JS + "workbench/search.js",
        "02-searching",
        "the search box, its chips, + Filter and the search syntax guide",
    ),
    (_JS + "workbench/funnel.js", "02-searching", "the Funnel panel"),
    (_JS + "workbench/views.js", "02-searching", "the results: grid, table and statistics"),
    (_JS + "workbench/lightbox.js", "02-searching", "an enlarged post"),
    (_JS + "workbench/sites.js", "02-searching", "+ Sites: searching several databases"),
    (_JS + "workbench/actions.js", "02-searching", "the action buttons over the results"),
    (_JS + "workbench/lists.js", "02-searching", "post lists"),
    (
        _JS + "workbench/tile_labels.js",
        "02-searching",
        "what thumbnails show (View > Thumbnail labels)",
    ),
    (
        _JS + "workbench/panels.js",
        "02-searching",
        "the Workbench's panels: Inspector, Jobs, Saved searches, Post lists",
    ),
    (_JS + "workbench/", "02-searching", "the Workbench"),
    (_JS + "tags.js", "02-searching", "the Tags screen"),
    (_JS + "collections.js", "03-saving", "the Collections screen"),
    (_JS + "history.js", "03-saving", "the History screen"),
    (_JS + "sources.js", "04-sources", "the Sources screen"),
    (
        "registry: filters",
        "02-searching",
        "a filter's name and help: + Filter, the Filters panel, tooltips",
    ),
    ("registry: pool filters", "02-searching", "a pool search's fields and help"),
    (
        "registry: filter groups",
        "02-searching",
        "a group of filters in + Filter and the Filters panel",
    ),
    ("registry: metatags", "02-searching", "a search term's help: the syntax guide and tooltips"),
    (
        "registry: shaping",
        "02-searching",
        "+ Filter: shaping steps (sample, top, group) and their fields",
    ),
    ("registry: groupings", "02-searching", "+ Filter: a grouping's name"),
    ("registry: suggestion", "02-searching", "a source of the search box's suggestions"),
    ("registry: attributes", "03-saving", "an attribute a name template can use (Save dialog)"),
    ("registry: template filters", "03-saving", "a filter in a name template (Save dialog)"),
    ("registry: tag steps", "03-saving", "a tag-file step and its settings (Save dialog)"),
    ("registry: save steps", "03-saving", "a step of a save (Save dialog, plans)"),
    ("registry: file handlers", "03-saving", "code that makes some files' outputs (Save dialog)"),
    ("registry: collection templates", "03-saving", "a starting point for a new collection"),
    ("registry: prompt syntaxes", "03-saving", "a prompt syntax (escaping, Tags screen)"),
    (
        "option form",
        "03-saving",
        "an option's name and help in a form (Save dialog, a collection's settings)",
    ),
    ("site profile", "04-sources", "a site's own texts (Sources > Sites and accounts)"),
    ("registry: operations", "05-messages", "help mode's explanation of one of the app's actions"),
)
_PY = {
    "syntax/": ("02-searching", "a problem with a search term, or its help"),
    "filters/": ("02-searching", "a step of the Funnel, or an error about a filter"),
    "shaping.py": ("02-searching", "a step of the Funnel, or an error about a shaping step"),
    "runner/": ("03-saving", "a save's plan, steps and progress, or an error"),
    "download/": ("03-saving", "saving files: progress or an error"),
    "tagfiles/": ("03-saving", "tag files: an error"),
    "images.py": ("03-saving", "resizing: progress or an error"),
    "db/": ("04-sources", "building a database: progress or an error"),
    "sites/": ("04-sources", "a site profile's problem"),
    "api/": ("04-sources", "talking to a site: progress or an error"),
    "exchange.py": ("04-sources", "exporting or importing a database: an error"),
    "credentials.py": ("04-sources", "where an account's key is kept"),
}
#: Code that shows a label, a heading or a button: its text should stay short.
_SHORT = re.compile(
    r"""\b(label|title|sectionLabel):|h\("(button|th|h[1-6]|option|strong|legend)\b|textContent =|"""
    r"""\b(menu|item|cmd|postKey|postCmd)\("""
)


def where_of(text: Text) -> tuple[str, str]:
    """(part, where a person sees it) by the first place the text is written."""
    source = text.places[0]["source"] if text.places else ""
    for prefix, part, where in _WHERE:
        if source.startswith(prefix):
            return part, where
    path = source.split(":")[0]
    for prefix, (part, where) in _PY.items():
        if path.startswith(prefix):
            return part, where
    return (
        "05-messages",
        "a message from the library: an error, a warning or a progress note shown in the app",
    )


def part_of(text: Text) -> str:
    return where_of(text)[0]


def _entry(text: Text) -> dict[str, Any]:
    part, where = where_of(text)
    english = text.key.strip()
    # A label, a heading or a button: shown so in the code, or a few words, not a sentence.
    short = (
        any(_SHORT.search(p.get("code", "")) for p in text.places if p["source"].startswith("gui/"))
        or any(
            p["source"].startswith(("registry", "option form", "built-in themes"))
            and p.get("code", "").startswith(("label:", "title:"))
            for p in text.places
        )
        or (len(english.split()) <= 4 and not english.endswith((".", "?", "!", ":", ")")))
    )
    return {
        "text": text.key,
        "plural": text.plural,
        "one": text.one,
        "placeholders": text.placeholders,
        "short": short,
        "where": where,
        "places": text.places[:3],
    }


def make_kit(dest: str | Path, *, force: bool = False) -> dict[str, int]:
    """Write a kit into ``dest``; what is already in its ``out/`` is kept. Returns how
    many texts each part holds."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()) and not force and not (dest / "texts.json").is_file():
        raise FileExistsError(f"{dest} holds other files; choose an empty folder")
    (dest / "parts").mkdir(parents=True, exist_ok=True)
    (dest / "out").mkdir(exist_ok=True)
    texts = fresh_texts()
    entries: dict[str, list[dict[str, Any]]] = {name: [] for name, _ in PARTS}
    for text in texts.values():
        entries[part_of(text)].append(_entry(text))
    for name, about in PARTS:
        data = {
            "@about": f"Part {name}: {about}. Translate into out/<code>/{name}.json (see README.md).",
            "entries": entries[name],
        }
        (dest / "parts" / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
    index = {k: {"part": part_of(t), "plural": t.plural, "one": t.one} for k, t in texts.items()}
    _write(dest / "texts.json", {"@about": "Every text, for check.py.", "texts": index})
    _write(
        dest / "plurals.json",
        {
            "forms": {k: list(v) for k, v in PLURAL_FORMS.items()},
            "families": {
                "none": sorted(_NONE),
                "slavic": sorted(_SLAVIC),
                "polish": ["pl"],
                "french": ["fr"],
            },
            "default": "english",
        },
    )
    # The checker is a command of its own (hence cli_ in the package); the kit calls it check.py.
    for name, there in (
        ("README.md", "README.md"),
        ("glossary.json", "glossary.json"),
        ("cli_check.py", "check.py"),
    ):
        shutil.copyfile(ASSETS / name, dest / there)
    return {name: len(entries[name]) for name, _ in PARTS}


def _write(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )


@dataclass
class Imported:
    """What importing one language did: its code, the file written (None if refused),
    how many texts it translates, and the problems found."""

    code: str
    path: Path | None
    translated: int
    problems: list[Problem]


def import_kit(
    out: str | Path,
    into: str | Path,
    *,
    codes: list[str] | None = None,
    allow_missing: bool = False,
    machine: bool = True,
) -> list[Imported]:
    """Read each ``out/<code>/`` and write ``<into>/<code>.json``: its meta (marked
    ``machine`` -- translated by a program -- unless told otherwise), its glossary under
    ``@glossary``, and its texts in the template's order. A language with problems
    other than missing texts (or with missing texts, unless ``allow_missing``) is not
    written."""
    out, into = Path(out), Path(into)
    keys = template_keys()
    done = []
    for folder in sorted(p for p in out.iterdir() if p.is_dir()):
        code = folder.name
        if codes and code not in codes:
            continue
        if not _CODE.match(code):
            done.append(Imported(code, None, 0, [Problem("invalid", code, "not a language code")]))
            continue
        meta = _read(folder / "meta.json") or {}
        glossary = _read(folder / "glossary.json") or {}
        strings: dict[str, Any] = {}
        for path in sorted(folder.glob("*.json")):
            if path.name not in ("meta.json", "glossary.json"):
                strings.update(_read(path) or {})
        problems = check(code, strings, keys)
        if not meta.get("name"):
            problems.append(Problem("invalid", "meta.json", "needs a name"))
        blocking = [p for p in problems if p.kind != "missing" or not allow_missing]
        translated = sum(1 for k in keys if strings.get(k) not in (None, "", {}))
        if blocking:
            done.append(Imported(code, None, translated, problems))
            continue
        data = {
            "@meta": {
                "name": meta.get("name", code),
                "english": meta.get("english", code),
                "dir": "rtl" if meta.get("dir") == "rtl" else "ltr",
                "machine": machine,
            },
            "@glossary": glossary,
            **{k: strings[k] for k in keys if strings.get(k) not in (None, "", {})},
        }
        into.mkdir(parents=True, exist_ok=True)
        path = into / f"{code}.json"
        _write(path, data)
        done.append(Imported(code, path, translated, problems))
    return done


def _read(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding=ENCODING))
