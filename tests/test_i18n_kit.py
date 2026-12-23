"""A translation kit: every text in a part with its context, a checker that runs on its
own, and an import that writes a checked language file.

A made-up translation -- each text with a marker before it, plural forms as Russian
needs them -- goes through the kit's own check.py and back in through the import, and
the app then reads it.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from boorulab import i18n
from boorulab.i18n.kit import PARTS, import_kit, make_kit


@pytest.fixture(scope="module")
def kit(tmp_path_factory):
    dest = tmp_path_factory.mktemp("kit")
    make_kit(dest)
    return dest


def translate_all(kit, code, *, spoil=None):
    """A complete translation into out/<code>/, each part in its own file."""
    folder = kit / "out" / code
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(
        json.dumps({"name": "Тест", "english": "Test", "dir": "ltr"}), encoding="utf-8"
    )
    terms = json.loads((kit / "glossary.json").read_text(encoding="utf-8"))["terms"]
    (folder / "glossary.json").write_text(
        json.dumps({t["term"]: t["term"] for t in terms}), encoding="utf-8"
    )
    for name, _ in PARTS:
        entries = json.loads((kit / "parts" / f"{name}.json").read_text(encoding="utf-8"))[
            "entries"
        ]
        out = {}
        for e in entries:
            text = i18n.display(e["text"])
            out[e["text"]] = (
                {f: f"Ж {text}" for f in ("one", "few", "many", "other")}
                if e["plural"]
                else f"Ж {text}"
            )
        if spoil:
            spoil(name, out)
        (folder / f"{name}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return folder


def run_check(kit, code, *extra):
    return subprocess.run(
        [sys.executable, str(kit / "check.py"), code, *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=kit,
    )


def test_the_kit_holds_every_text_once_with_its_context(kit):
    keys = set(i18n.template_keys())
    seen = []
    for name, _ in PARTS:
        data = json.loads((kit / "parts" / f"{name}.json").read_text(encoding="utf-8"))
        assert name in data["@about"]
        for e in data["entries"]:
            assert set(e) == {"text", "plural", "one", "placeholders", "short", "where", "places"}
            assert e["where"] and e["places"] and e["places"][0]["source"]
            seen.append(e["text"])
    assert len(seen) == len(set(seen)) and set(seen) == keys
    assert {p.name for p in kit.iterdir()} == {
        "README.md",
        "check.py",
        "glossary.json",
        "plurals.json",
        "texts.json",
        "parts",
        "out",
    }
    assert not any((kit / "out").iterdir())
    plural = next(
        e
        for e in json.loads((kit / "parts" / "01-app-shell.json").read_text(encoding="utf-8"))[
            "entries"
        ]
        if e["text"] == "Leave these {n} posts out"
    )
    assert (
        plural["plural"]
        and plural["one"] == "Leave this post out"
        and plural["placeholders"] == ["n"]
    )


def test_the_checker_passes_a_whole_translation_and_names_what_is_wrong(kit):
    translate_all(kit, "ru")
    done = run_check(kit, "ru")
    assert done.returncode == 0, done.stdout[-2000:]
    assert "0 errors" in done.stdout

    def spoil(name, out):
        if name == "01-app-shell":
            out["Saved as “{name}”."] = "Ж сохранено как «{nam}»"
            out["Leave these {n} posts out"] = {"one": "Ж {n}", "other": "Ж {n}"}
            out["Nothing at all, made up"] = "Ж"
            del out["File"]

    translate_all(kit, "ru", spoil=spoil)
    done = run_check(kit, "ru", "--part", "01")
    assert done.returncode == 1
    for said in (
        "invents ['nam']",
        "drops ['name']",
        "plural forms missing: few, many",
        "not in the kit",
        "'File': missing",
    ):
        assert said in done.stdout, said


def test_the_glossary_check_allows_endings_and_skips_syntax(kit):
    """A Russian term changes its ending (папка, папку); a term in search syntax
    (rating:safe) or in a placeholder is not prose; two senses of one word both count."""

    def spoil(name, out):
        if name == "01-app-shell":
            out["Change the folder…"] = "Изменить папку…"  # folder = папка
            out["Copy the folder's path"] = "Копировать путь каталога"  # neither папк…

    translate_all(kit, "ru", spoil=spoil)
    folder = kit / "out" / "ru"
    (folder / "glossary.json").write_text(
        json.dumps(
            {
                "folder": "папка",
                "layout (folder)": "структура",
                "layout (screen)": "макет",
                "rating": "рейтинг",
            }
        ),
        encoding="utf-8",
    )
    said = run_check(kit, "ru", "--part", "01", "--show", "5000").stdout
    assert """"Copy the folder's path": glossary: 'folder' is 'папка'""" in said
    assert "'Change the folder…': glossary" not in said
    assert "'-myblacklist -type:swf -rating:e': glossary" not in said


def test_a_checked_translation_is_imported_and_read(kit, tmp_path):
    translate_all(kit, "ru")
    (r,) = import_kit(kit / "out", tmp_path / "locales", codes=["ru"])
    assert r.path is not None and r.problems == []
    data = json.loads(r.path.read_text(encoding="utf-8"))
    assert data["@meta"] == {"name": "Тест", "english": "Test", "dir": "ltr", "machine": True}
    assert data["@glossary"]["post"] == "post"
    assert list(k for k in data if not k.startswith("@")) == list(i18n.template_keys())
    i18n.set_user_folder(tmp_path / "locales")
    try:
        assert i18n.translate(i18n.msgn("{n} post", "{n} posts", 5), "ru") == "Ж {n} posts".replace(
            "{n}", "5"
        )
        assert {x["code"]: x["coverage"] for x in i18n.languages()}["ru"] == 1.0
    finally:
        i18n.set_user_folder(None)


def test_a_translation_saved_with_a_byte_order_mark_is_checked_and_imported(kit, tmp_path):
    """A translator's editor may begin each file with the mark (Notepad's "UTF-8 with
    BOM"): the kit's checker and the import read past it."""
    folder = translate_all(kit, "ru")
    for path in folder.glob("*.json"):
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    done = run_check(kit, "ru")
    assert done.returncode == 0, done.stdout[-2000:]
    (r,) = import_kit(kit / "out", tmp_path / "locales", codes=["ru"])
    assert r.path is not None and r.problems == []
    assert not r.path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_an_import_with_problems_is_refused_unless_only_texts_are_missing(kit, tmp_path):
    def missing(name, out):
        if name == "05-messages":
            out.clear()

    translate_all(kit, "ru", spoil=missing)
    (refused,) = import_kit(kit / "out", tmp_path, codes=["ru"])
    assert refused.path is None and {p.kind for p in refused.problems} == {"missing"}
    (taken,) = import_kit(kit / "out", tmp_path, codes=["ru"], allow_missing=True, machine=False)
    assert taken.path is not None
    assert json.loads(taken.path.read_text(encoding="utf-8"))["@meta"]["machine"] is False


def test_the_commands(tmp_path, capsys, monkeypatch):
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    assert main(["--no-extensions", "locale", "kit", str(tmp_path / "kit")]) == 0
    assert "1-app-shell" in capsys.readouterr().out
    translate_all(tmp_path / "kit", "ru")
    assert main(["--no-extensions", "locale", "import", str(tmp_path / "kit")]) == 0
    assert (tmp_path / "config" / "locales" / "ru.json").is_file()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "x.txt").write_text("mine", encoding="utf-8")
    assert main(["--no-extensions", "locale", "kit", str(tmp_path / "other")]) == 1
