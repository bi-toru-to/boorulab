"""Write the docs site's generated reference pages from the code, so they can't drift:

- reference/cli.md: every command, its help and its options (argparse);
- reference/query-syntax.md: every search word (the search box's own catalogue) and every
  filter a query takes;
- reference/settings.md: every option of a save and a collection, by section;
- reference/site-profiles.md: every field of a site profile;
- reference/python/: every name the library gives, with its signature and docstring
  (docs_python.py, beside this script).

    py -3.14 scripts/docs_reference.py           # write them
    py -3.14 scripts/docs_reference.py --check   # exit 1 if any is out of date

tests/test_docs_site.py runs the check. Extensions are left out: each page says what
BooruLab itself has, and an extension's README says what it adds.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOCS = ROOT / "docs" / "reference"


def front(kind: str, title: str, lead: str) -> str:
    from boorulab._version import __version__

    return (
        f"---\ntype: {kind}\nversion: {__version__}\nowner: bi-toru-to\n---\n\n"
        f"# {title}\n\n{lead}\n\n"
        "<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->\n"
    )


def cell(text: Any) -> str:
    """Text for one table cell: one line, its pipes escaped."""
    return " ".join(str(text or "").split()).replace("|", "\\|")


# -- the command line ---------------------------------------------------------------------------


def _commands(
    parser: argparse.ArgumentParser, prefix: str = "boorulab"
) -> Iterator[tuple[str, argparse.ArgumentParser, str]]:
    for action in parser._actions:  # noqa: SLF001
        if isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            helps = {c.dest: c.help for c in action._choices_actions}  # noqa: SLF001
            for name, sub in action.choices.items():
                yield f"{prefix} {name}", sub, helps.get(name) or ""
                yield from _commands(sub, f"{prefix} {name}")


def _options(parser: argparse.ArgumentParser) -> list[str]:
    rows = []
    for action in parser._actions:  # noqa: SLF001
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):  # noqa: SLF001
            continue
        if action.help == argparse.SUPPRESS:
            continue
        names = ", ".join(f"`{n}`" for n in action.option_strings) or f"`{action.dest}`"
        if action.option_strings and action.nargs != 0:
            names += f" `{action.metavar or action.dest.upper()}`"
        default = action.default
        shown = (
            ""
            if default in (None, False, argparse.SUPPRESS) or action.nargs == 0
            else f" Default: `{default}`."
        )
        said = cell((action.help or "").replace("%%", "%"))  # as argparse prints it
        if "(default " in said or "(default:" in said:
            shown = ""  # the help already says it: "(default 4)", "(default: no limit)"
        if said and shown and not said.endswith((".", ")")):
            said += "."
        rows.append(f"| {cell(names)} | {said}{shown} |")
    return rows


def cli_page() -> str:
    from boorulab.__main__ import build_parser

    parser = build_parser()
    out = [
        front(
            "reference",
            "Command line",
            "Every `boorulab` command and its options. `boorulab COMMAND --help` says the same "
            "in the terminal. `-v`, `--debug` and `--log FILE` go anywhere in a command.",
        )
    ]
    out.append("\n## `boorulab`\n\nWhat every command takes.\n")
    out.append("\n| Option | What it does |\n|---|---|\n" + "\n".join(_options(parser)) + "\n")
    for name, sub, help_text in _commands(parser):
        out.append(f"\n## `{name}`\n\n")
        if help_text:
            text = help_text[0].upper() + help_text[1:]
            out.append((text if text.endswith(".") else text + ".") + "\n")
        if sub.description and sub.description != help_text:
            out.append(f"\n{' '.join(sub.description.split())}\n")
        rows = _options(sub)
        if rows:
            out.append("\n| Option | What it does |\n|---|---|\n" + "\n".join(rows) + "\n")
    return "".join(out)


# -- search syntax ------------------------------------------------------------------------------


def syntax_page() -> str:
    from boorulab import syntax
    from boorulab.registry import POST, REGISTRY

    out = [
        front(
            "reference",
            "Search syntax",
            "What the search box reads, as Help > Search syntax shows it in the app. Tags are "
            "written as on the site: `forest river` needs both, `-night` leaves one out, "
            "`forest | river` takes either, and `*` matches any run of letters. Words with a "
            "colon are search terms; the second table lists every filter, as a query's file "
            "and the library name them.",
        ),
        "\n## Search terms\n\n| Term | Also written | What it does |\n|---|---|---|\n",
    ]
    for term in syntax.catalog():
        aliases = ", ".join(f"`{a}:`" for a in term.get("aliases") or [])
        out.append(f"| `{term['name']}:` | {aliases} | {cell(term.get('help'))} |\n")
    out.append("\n## Filters\n\n| Filter | What it does |\n|---|---|\n")
    for spec in REGISTRY.for_entity(POST):
        label = spec.field.label or spec.name
        out.append(f"| `{spec.name}` | {cell(label)}. {cell(spec.field.help)} |\n")
    return "".join(out)


# -- options --------------------------------------------------------------------------------


#: Where an option that is a section of its own is described.
NESTED = {
    "download": "See [Downloading](#downloading).",
    "tag_files": "See [Tag files](#tag-files).",
    "images": "See [Images](#images).",
    "reports": "See [Reports](#reports).",
    "history": "See [The folder's record](#the-folders-record).",
}


def _fields(model: Any) -> list[str]:
    from boorulab.field_titles import written_title

    rows = []
    schema = model.model_json_schema()
    for name, prop in schema.get("properties", {}).items():
        field = model.model_fields[name]
        default = field.default
        if field.is_required():
            shown = "required"
        elif field.default_factory is not None or default in (None, (), {}, [], ""):
            shown = ""
        else:
            shown = f"`{default}`"
        said = prop.get("description") or NESTED.get(name, "")
        title = field.title or written_title(name, field)
        rows.append(f"| `{name}` | {cell(title)} | {shown} | {cell(said)} |")
    return rows


def settings_page() -> str:
    from boorulab.options import (
        DownloadOptions,
        HistoryOptions,
        ImagePolicy,
        ReportOptions,
        TagFileOptions,
    )
    from boorulab.options.profile import Batch, Profile

    sections = [
        (
            "A collection",
            "The collection file itself: `boorulab schema --of collection` prints all of it.",
            Profile,
        ),
        ("A batch", "One search in a collection, under `batches`.", Batch),
        (
            "Downloading",
            "Under `download`: the Save dialog's file names and Downloading options.",
            DownloadOptions,
        ),
        ("Tag files", "Under `tag_files`: the Save dialog's tag file options.", TagFileOptions),
        ("Images", "Under `images`: resizing and converting.", ImagePolicy),
        ("Reports", "Under `reports`: what a save writes about itself.", ReportOptions),
        (
            "The folder's record",
            "Under `history`: what was saved into which folder, so a later save can leave it out.",
            HistoryOptions,
        ),
    ]
    out = [
        front(
            "reference",
            "Save and collection options",
            "Every option of a save and a collection, as a collection's JSON file names it. "
            "The Save dialog shows the ones most saves need; any other set in a file shows "
            "under its Also set.",
        )
    ]
    for title, lead, model in sections:
        out.append(
            f"\n## {title}\n\n{lead}\n\n| Option | Title | Default | What it does |\n|---|---|---|---|\n"
        )
        out.append("\n".join(_fields(model)) + "\n")
    return "".join(out)


def sites_page() -> str:
    from boorulab.sites.base import Site

    out = [
        front(
            "reference",
            "Site profiles",
            "A site profile is a JSON file in the config folder's `sites` folder that tells "
            "BooruLab about a booru: its address, ratings, tag categories, the columns of its "
            "exports and its API. It is data, not code. `boorulab sites` lists the ones known; "
            "`boorulab site NAME` shows one; `boorulab schema --of site` prints every field. "
            "[Add a site](../sites/add-a-site.md) shows how to write one. "
            "The fields at the top level:",
        ),
        "\n| Field | Default | What it is |\n|---|---|---|\n",
    ]
    schema = Site.model_json_schema()
    for name, prop in schema.get("properties", {}).items():
        field = Site.model_fields[name]
        default = field.default
        shown = (
            f"`{default}`"
            if isinstance(default, (str, int, float, bool)) and default not in ("",)
            else ""
        )
        out.append(f"| `{name}` | {shown} | {cell(prop.get('description'))} |\n")
    return "".join(out)


PAGES = {
    "cli.md": cli_page,
    "query-syntax.md": syntax_page,
    "settings.md": settings_page,
    "site-profiles.md": sites_page,
}


def main() -> int:
    import docs_python  # beside this script

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a page is out of date")
    args = parser.parse_args()
    stale = []
    for name, make in {**PAGES, **docs_python.pages(front, _fields)}.items():
        path = DOCS / name
        text = make()
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(name)
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(ROOT)}")
    wrong = docs_python.problems()
    if wrong:
        print("the Python reference is not complete:\n  " + "\n  ".join(wrong))
        return 1
    if stale:
        print("out of date: " + ", ".join(stale) + "; run scripts/docs_reference.py")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
