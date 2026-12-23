"""Check a translation in out/<code>/ against this kit: python check.py ja [--part 01].

Needs only Python 3.9 or newer. Reads texts.json, plurals.json and glossary.json beside
it, and every .json in out/<code>/ (meta.json and glossary.json apart). Errors are what
must be fixed; warnings are worth a look.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLACEHOLDER = re.compile(r"\{(\w+)(?:![rsa])?(?::[^{}]*)?\}")
CONTEXT = re.compile(r"^\[[^\]\n]{1,40}\] ")
CODE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


def load(path: Path) -> dict:
    try:
        # utf-8-sig: an editor may have saved the file with a byte-order mark.
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        sys.exit(f"cannot read {path}: {exc}")


def placeholders(text: str) -> set:
    return set(PLACEHOLDER.findall(text.replace("{{", "").replace("}}", "")))


def options(text: str) -> set:
    """A command's options, such as --site: typed as written, never translated."""
    return set(re.findall(r"(?<![\w-])--[a-z][\w-]*", text))


def stem(word: str) -> str:
    """A word less an inflected ending (папка, папки, папку), for finding a glossary term."""
    if not word.isalpha() or any("　" <= c <= "鿿" for c in word):
        return word  # CJK, or a word with digits or marks in it: matched whole
    return word[:-2] if len(word) >= 6 else word[:-1] if len(word) >= 4 else word


def family(code: str, plurals: dict) -> str:
    base = code.split("-")[0].lower()
    for name, langs in plurals["families"].items():
        if base in langs:
            return name
    return plurals["default"]


def main() -> int:  # noqa: C901 -- the translators' standalone checker, one file they run as it is
    # Translations are printed as they are, whatever the console's own encoding.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Check a translation against the kit.")
    parser.add_argument(
        "code", help="the language's code, as its folder in out/ is named: ja, zh-Hans, ru"
    )
    parser.add_argument("--part", help="only this part: its number (01) or file name")
    parser.add_argument(
        "--show", type=int, default=25, help="problems listed per part (default 25)"
    )
    args = parser.parse_args()
    if not CODE.match(args.code):
        sys.exit(f"{args.code!r} is not a language code")

    texts = load(HERE / "texts.json")["texts"]
    plurals = load(HERE / "plurals.json")
    terms = [t["term"] for t in load(HERE / "glossary.json")["terms"]]
    folder = HERE / "out" / args.code
    if not folder.is_dir():
        sys.exit(f"no folder {folder}: make it and put the translation there (see README.md)")
    forms = plurals["forms"][family(args.code, plurals)]

    errors, warnings = [], []
    meta = folder / "meta.json"
    if not meta.is_file():
        errors.append(("meta", "meta.json", 'missing: {"name": ..., "english": ..., "dir": "ltr"}'))
    else:
        m = load(meta)
        for key in ("name", "english"):
            if not isinstance(m.get(key), str) or not m.get(key):
                errors.append(("meta", "meta.json", f"needs {key!r}"))
    glossary = {}
    if (folder / "glossary.json").is_file():
        glossary = load(folder / "glossary.json")
        lacking = [t for t in terms if not glossary.get(t)]
        if lacking:
            warnings.append(
                (
                    "glossary",
                    "glossary.json",
                    f"{len(lacking)} terms untranslated, e.g. {lacking[:3]}",
                )
            )
    else:
        warnings.append(
            ("glossary", "glossary.json", "missing: translate glossary.json first (README step 3)")
        )

    done = {}
    for path in sorted(folder.glob("*.json")):
        if path.name in ("meta.json", "glossary.json"):
            continue
        data = load(path)
        if not isinstance(data, dict):
            errors.append((path.stem, path.name, "must be one JSON object of English: translation"))
            continue
        for key, value in data.items():
            if key not in texts:
                errors.append(
                    (path.stem, key, "not in the kit: copy the English exactly (or it was removed)")
                )
            done[key] = value

    parts = sorted({t["part"] for t in texts.values()})
    if args.part:
        parts = [
            p
            for p in parts
            if p == args.part or p.startswith(args.part + "-") or p.startswith(args.part)
        ]
        if not parts:
            sys.exit(f"no part {args.part!r}")
    # Terms by their word: "layout (folder)" and "layout (screen)" are both "layout".
    by_word: dict = {}
    for term, word in glossary.items():
        plain = term.lower().split(" (")[0]
        if isinstance(word, str) and word and len(plain) > 3:
            by_word.setdefault(plain, []).append(word)
    for part in parts:
        mine = {k: t for k, t in texts.items() if t["part"] == part}
        translated = 0
        for key, about in mine.items():
            value = done.get(key)
            english = CONTEXT.sub("", key, count=1)
            want = placeholders(key) | placeholders(about.get("one") or "")
            if value in (None, "", {}):
                errors.append((part, key, "missing"))
                continue
            translated += 1
            if isinstance(value, dict):
                bad = [
                    k for k, v in value.items() if k not in forms or not isinstance(v, str) or not v
                ]
                if bad:
                    errors.append(
                        (part, key, f"plural forms {bad} -- {args.code} uses {', '.join(forms)}")
                    )
                if about.get("plural"):
                    lacking = [f for f in forms if f not in value]
                    if lacking:
                        errors.append((part, key, f"plural forms missing: {', '.join(lacking)}"))
                values = [v for v in value.values() if isinstance(v, str)]
            elif isinstance(value, str):
                if about.get("plural") and len(forms) > 1:
                    errors.append((part, key, f"needs plural forms: {', '.join(forms)}"))
                values = [value]
            else:
                errors.append((part, key, "neither a text nor plural forms"))
                continue
            for v in values:
                have = placeholders(v)
                if have - want:
                    errors.append((part, key, f"invents {sorted(have - want)}"))
                lost = want - have - ({"n"} if about.get("plural") else set())
                if lost:
                    errors.append((part, key, f"drops {sorted(lost)}"))
                if options(english) - options(v):
                    errors.append((part, key, f"drops {sorted(options(english) - options(v))}"))
                if CONTEXT.match(v):
                    errors.append((part, key, "the [context] hint is in the translation"))
                if v == english and len(english.split()) > 2:
                    warnings.append((part, key, "same as the English"))
                if about.get("short") and len(v) > max(12, 2 * len(english)):
                    warnings.append((part, key, "long for a button or menu entry"))
            # A glossary term in the English (not as search syntax, rating:safe) whose
            # translation, give or take an inflected ending, is nowhere in the text.
            joined = " ".join(values).lower()
            prose = re.sub(
                r"\{[^{}]*\}|`[^`]*`|\b\w+\.\w+\b", " ", english
            )  # not placeholders or code
            for plain, words in by_word.items():
                if re.search(
                    rf"(?<![:_~-])\b{re.escape(plain)}s?\b(?![:_])", prose, re.I
                ) and not any(
                    all(stem(w) in joined for w in word.lower().split()) for word in words
                ):
                    warnings.append(
                        (part, key, f"glossary: {plain!r} is {' or '.join(map(repr, words))}")
                    )
                    break
        print(f"{part}: {translated} of {len(mine)} translated")
    every_part = {t["part"] for t in texts.values()}
    # The parts asked for, the language's own files, and any file not named as a part.
    shown_e = [e for e in errors if e[0] in parts or e[0] == "meta" or e[0] not in every_part]
    shown_w = [w for w in warnings if w[0] in parts or w[0] == "glossary"]
    print(f"\n{len(shown_e)} errors, {len(shown_w)} warnings")
    for kind, rows in (("error", shown_e), ("warning", shown_w)):
        for where, key, what in rows[: args.show]:
            print(f"  {kind} [{where}] {key[:70]!r}: {what}")
        if len(rows) > args.show:
            print(f"  ... and {len(rows) - args.show} more {kind}s (--show N)")
    return 1 if shown_e else 0


if __name__ == "__main__":
    sys.exit(main())
