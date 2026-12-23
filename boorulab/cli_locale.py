"""``boorulab locale``: the languages BooruLab speaks, and adding one.

``list`` shows them with how much each translates; ``new CODE`` starts a file in the
config folder's ``locales`` to fill in; ``check`` says what a file lacks or gets wrong;
``kit DIR`` writes a translation kit to hand to a translator, and ``import DIR`` reads
its finished translations back; ``update`` writes the template of every text (for
BooruLab's own development). With ``--extension DIR``, ``update``, ``new`` and
``check`` work on an extension's own texts and its ``locales`` folder instead.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from . import i18n
from .i18n import tools
from .text_input import ENCODING


def _user_folder() -> Path:
    from .credentials import config_dir

    return config_dir() / "locales"


def _cmd_list(args: argparse.Namespace) -> int:
    i18n.set_user_folder(_user_folder())
    rows = i18n.languages()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for row in rows:
        note = " (translated by a program)" if row["machine"] else ""
        print(f"{row['code']:<10} {row['name']} — {row['english']}: {row['coverage']:.0%}{note}")
        for path in row["files"]:
            print(f"{'':<10} {path}")
    return 0


def _extension_keys(folder: str) -> dict:
    """An extension's template keys (``locale update --extension`` writes them)."""
    path = Path(folder) / "locales" / "template.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding=ENCODING))
    return {k: v for k, v in data.items() if not k.startswith("@")}


def _cmd_new(args: argparse.Namespace) -> int:
    if not i18n._CODE.match(args.code) or args.code in (i18n.ENGLISH, "template", i18n.PSEUDO):
        print(f"{args.code!r} is not a language code to add (e.g. ko, pt-BR, zh-Hant)")
        return 2
    folder = (
        Path(args.out)
        if args.out
        else Path(args.extension) / "locales"
        if args.extension
        else _user_folder()
    )
    keys = _extension_keys(args.extension) if args.extension else i18n.template_keys()
    path = folder / f"{args.code}.json"
    if path.exists() and not args.force:
        print(f"{path} exists already; --force replaces it")
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    data = tools.new_file(args.code, keys, name=args.name, english=args.english)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(
        f"wrote {path}: {len(data) - 1} texts to translate. Put each translation in place "
        "of its empty value; one left empty shows in English."
    )
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    i18n.set_user_folder(_user_folder())
    keys = i18n.template_keys()
    targets = args.targets or [x["code"] for x in i18n.languages() if x["code"] != i18n.ENGLISH]
    if args.extension:
        keys = _extension_keys(args.extension)
        folder = Path(args.extension) / "locales"
        targets = [
            str(folder / f"{t}.json") if not t.endswith(".json") else t for t in args.targets
        ] or [str(p) for p in sorted(folder.glob("*.json")) if p.stem != "template"]
    worst = 0
    for target in targets:
        path = Path(target)
        if path.suffix == ".json" and path.is_file():
            lang, data = path.stem, json.loads(path.read_text(encoding=ENCODING))
        else:
            lang, data = target, i18n.catalog(target).strings
        others = set() if args.extension else i18n.extension_keys(lang)
        problems = tools.check(lang, data, keys, others)
        counts = Counter(p.kind for p in problems)
        failing = [p for p in problems if p.kind != "missing" or not args.allow_missing]
        worst = max(worst, 1 if failing else 0)
        done = len(keys) - counts.get("missing", 0)
        print(
            f"{target}: {done} of {len(keys)} texts translated ({done / max(1, len(keys)):.0%})"
            + "".join(f"; {n} {kind}" for kind, n in sorted(counts.items()) if kind != "missing")
        )
        for problem in failing[: args.show]:
            print(f"  {problem.kind}: {problem.key!r} {problem.detail}".rstrip())
        if len(failing) > args.show:
            print(f"  … and {len(failing) - args.show} more (--show N)")
    return worst


def _cmd_update(args: argparse.Namespace) -> int:
    if args.extension:
        count = tools.write_extension_template(Path(args.extension))
        print(f"wrote {Path(args.extension) / 'locales' / 'template.json'}: {count} texts")
        return 0
    count = tools.write_template()
    print(f"wrote {i18n.BUILT_IN / 'template.json'}: {count} texts")
    return 0


def _cmd_kit(args: argparse.Namespace) -> int:
    from .i18n.kit import make_kit

    try:
        parts = make_kit(args.dir, force=args.force)
    except FileExistsError as exc:
        print(exc)
        return 1
    for name, count in parts.items():
        print(f"{name}: {count} texts")
    print(
        f"wrote the kit in {args.dir}: {sum(parts.values())} texts. Its README.md is the whole brief; "
        f"translations go in {Path(args.dir) / 'out'}."
    )
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    from .i18n.kit import import_kit

    into = i18n.BUILT_IN if args.built_in else Path(args.into) if args.into else _user_folder()
    out = Path(args.dir) / "out" if (Path(args.dir) / "out").is_dir() else Path(args.dir)
    results = import_kit(
        out,
        into,
        codes=args.codes or None,
        allow_missing=args.allow_missing,
        machine=not args.reviewed,
    )
    if not results:
        print(f"no language folders in {out}")
        return 1
    worst = 0
    for r in results:
        counts = Counter(p.kind for p in r.problems)
        said = "".join(f"; {n} {kind}" for kind, n in sorted(counts.items()))
        if r.path is None:
            worst = 1
            print(
                f"{r.code}: not imported ({r.translated} texts translated{said}); "
                f"`python check.py {r.code}` in the kit lists them"
            )
        else:
            print(f"{r.code}: {r.translated} texts translated{said} -> {r.path}")
    return worst


def add_locale_parser(subparsers: argparse._SubParsersAction) -> None:
    """``boorulab locale ...``."""
    parser = subparsers.add_parser("locale", help="the languages of the app, and adding one")
    subs = parser.add_subparsers(dest="locale_command", required=True)

    listing = subs.add_parser(
        "list", help="the languages there are files of, and how much each translates"
    )
    listing.add_argument("--json", action="store_true", help="machine-readable output")
    listing.set_defaults(func=_cmd_list)

    new = subs.add_parser(
        "new", help="start a language file to fill in, in the config folder's locales"
    )
    new.add_argument("code", help="the language's code: ko, pt-BR, zh-Hant, ...")
    new.add_argument("--name", default="", help="the language's name in itself, e.g. 한국어")
    new.add_argument("--english", default="", help="its name in English, e.g. Korean")
    new.add_argument("--out", default=None, metavar="DIR", help="write it here instead")
    new.add_argument("--force", action="store_true", help="replace a file already there")
    new.add_argument(
        "--extension",
        default=None,
        metavar="DIR",
        help="start it in this extension's locales, with its texts",
    )
    new.set_defaults(func=_cmd_new)

    check = subs.add_parser("check", help="what a language file lacks or gets wrong")
    check.add_argument(
        "targets",
        nargs="*",
        metavar="CODE_OR_FILE",
        help="language codes (their files merged) or .json files; every language by default",
    )
    check.add_argument(
        "--allow-missing", action="store_true", help="succeed while texts are still untranslated"
    )
    check.add_argument(
        "--show",
        type=int,
        default=20,
        metavar="N",
        help="how many problems to list for each (default 20)",
    )
    check.add_argument(
        "--extension",
        default=None,
        metavar="DIR",
        help="check this extension's language files against its texts",
    )
    check.set_defaults(func=_cmd_check)

    kit = subs.add_parser(
        "kit",
        help="write a translation kit: the brief, the glossary, every "
        "text in parts with its context, a checker and an empty out/ folder",
    )
    kit.add_argument("dir", help="the kit's folder (kept translations in its out/ stay)")
    kit.add_argument("--force", action="store_true", help="write into a folder holding other files")
    kit.set_defaults(func=_cmd_kit)

    imp = subs.add_parser(
        "import", help="read a kit's finished translations and write each language's file"
    )
    imp.add_argument("dir", help="the kit's folder, or its out/ folder")
    imp.add_argument(
        "codes", nargs="*", metavar="CODE", help="only these languages (default every one)"
    )
    imp.add_argument(
        "--into",
        default=None,
        metavar="DIR",
        help="write the files here (default the config folder's locales)",
    )
    imp.add_argument(
        "--built-in",
        action="store_true",
        help="write them into BooruLab's own locales (for its development)",
    )
    imp.add_argument(
        "--allow-missing",
        action="store_true",
        help="import a language some of whose texts are still untranslated",
    )
    imp.add_argument(
        "--reviewed",
        action="store_true",
        help="a person has read the translation: do not mark it as translated by a program",
    )
    imp.set_defaults(func=_cmd_import)

    update = subs.add_parser(
        "update",
        help="write the template of every text BooruLab "
        "shows (for its development), or an extension's",
    )
    update.add_argument(
        "--extension",
        default=None,
        metavar="DIR",
        help="the extension's folder: write its locales/template.json",
    )
    update.set_defaults(func=_cmd_update)
