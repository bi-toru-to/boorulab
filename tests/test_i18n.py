"""Languages: texts keyed by their English, files merged built-in < extension < yours,
plurals by each language's rules, and translation only at the service's boundary.

A test language's files are written to temporary folders; nothing here depends on the
translations BooruLab ships, only on the machinery, the template being current, and
every shipped file passing the checker.
"""

from __future__ import annotations

import json
import pickle
import re

import pytest

from boorulab import i18n
from boorulab.errors import ConfigError
from boorulab.i18n import tools

from . import fixtures


@pytest.fixture()
def folders(tmp_path):
    """An extension's folder and the user's, for one test."""
    ext, user = tmp_path / "ext", tmp_path / "user"
    ext.mkdir()
    user.mkdir()
    i18n.add_folder(ext)
    i18n.set_user_folder(user)
    yield ext, user
    i18n.remove_folder(ext)
    i18n.set_user_folder(None)


def write(folder, lang, data):
    (folder / f"{lang}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_a_message_is_its_english_and_remembers_its_template():
    m = i18n.msg("no folder at {path!r}", path="C:/x")
    assert m == "no folder at 'C:/x'" and isinstance(m, str)
    assert (m.template, m.params) == ("no folder at {path!r}", {"path": "C:/x"})
    assert pickle.loads(pickle.dumps(m)).template == m.template
    assert i18n.msgn("{n} post", "{n} posts", 1) == "1 post"
    assert i18n.msgn("{n} post", "{n} posts", 3) == "3 posts"
    assert i18n.msg("[layout] Save") == "Save"
    # A placeholder the values lack stays as it is, never an error.
    assert i18n.msg("hello {who}") == "hello {who}"


def test_plural_categories():
    assert [i18n.plural_category("ru", n) for n in (1, 2, 5, 11, 21, 22, 25, 112)] == [
        "one",
        "few",
        "many",
        "many",
        "one",
        "few",
        "many",
        "many",
    ]
    assert {i18n.plural_category("ja", n) for n in (0, 1, 2, 100)} == {"other"}
    assert [i18n.plural_category("en", n) for n in (0, 1, 2)] == ["other", "one", "other"]
    assert i18n.plural_category("ru", None) == "other"


def test_files_merge_built_in_then_extension_then_yours(folders):
    ext, user = folders
    write(
        ext,
        "xx",
        {
            "@meta": {"name": "Xish", "machine": True},
            "Save posts…": "ext save",
            "Cancel": "ext cancel",
            "Empty": "",
        },
    )
    write(
        user,
        "xx",
        {"Save posts…": "my save", "{n} posts": {"one": "{n} thing", "other": "{n} things"}},
    )
    cat = i18n.catalog("xx")
    assert cat.strings == {
        "Save posts…": "my save",
        "Cancel": "ext cancel",
        "{n} posts": {"one": "{n} thing", "other": "{n} things"},
    }
    assert cat.meta == {"name": "Xish", "machine": True}
    assert i18n.translate("Save posts…", "xx") == "my save"
    assert i18n.translate("Not there", "xx") == "Not there"
    assert i18n.translate(i18n.msgn("{n} post", "{n} posts", 1), "xx") == "1 thing"
    langs = {lang["code"]: lang for lang in i18n.languages()}
    assert langs["en"]["coverage"] == 1.0
    assert langs["xx"]["name"] == "Xish" and langs["xx"]["machine"] is True
    assert 0 < langs["xx"]["coverage"] < 1


def test_a_broken_file_is_reported_and_skipped(folders):
    ext, user = folders
    write(ext, "xx", {"Cancel": "ext cancel"})
    (user / "xx.json").write_text("{ not json", encoding="utf-8")
    cat = i18n.catalog("xx")
    assert cat.strings == {"Cancel": "ext cancel"}
    assert cat.problems and "xx.json" in cat.problems[0]


def test_resolving_the_language(folders):
    ext, _ = folders
    for code in ("ja", "zh-Hans"):
        write(ext, code, {"Cancel": "x"})
    assert i18n.resolve("system", ["ja-JP", "en"]) == "ja"
    assert i18n.resolve("system", ["zh-CN"]) == "zh-Hans"
    assert i18n.resolve("system", ["zh-TW", "fr"]) == "en"
    assert i18n.resolve("ja", ["zh-CN"]) == "ja"
    assert i18n.resolve("ko", ["ja"]) == "en"
    assert i18n.resolve("qps") == "qps"
    assert i18n.request_language("ja") == "ja"
    assert i18n.request_language("ko", "zh-CN,zh;q=0.9") == "zh-Hans"
    assert i18n.request_language(None, "") == "en"


def test_the_pseudo_language_marks_every_text_and_keeps_placeholders():
    out = i18n.translate(i18n.msg("Saved {n} files to {folder}", n=2, folder="out"), "qps")
    assert out.startswith("⟦Šåvéd 2 fîléš tö out") and out.endswith("⟧")
    assert i18n.translate("Cancel", "qps").startswith("⟦Çåñçél")


def test_the_checker_finds_what_is_wrong():
    keys = {"Cancel": {}, "Saved {name}": {}, "{n} posts": {"plural": True, "one": "{n} post"}}
    problems = tools.check(
        "ru",
        {
            "Cancel": "Отмена",
            "Saved {name}": "Сохранено {nam}",
            "{n} posts": {"one": "{n} пост", "other": "{n} поста"},
            "Gone": "x",
        },
        keys,
    )
    kinds = {(p.kind, p.key) for p in problems}
    assert ("placeholders", "Saved {name}") in kinds
    assert ("plural", "{n} posts") in kinds  # few and many are missing
    assert ("stale", "Gone") in kinds
    assert ("missing", "Cancel") not in kinds
    # A command option is copied as it is: a dash in its place breaks the command.
    flag = {"Rebuild with --site {name}": {}}
    assert [
        p.kind for p in tools.check("ja", {next(iter(flag)): "——site {name} で再ビルド"}, flag)
    ] == ["options"]
    assert tools.check("ja", {next(iter(flag)): "--site {name} で再ビルド"}, flag) == []
    assert (
        tools.check(
            "ja",
            {
                "Cancel": "キャンセル",
                "Saved {name}": "{name} を保存しました",
                "{n} posts": {"other": "{n} 件"},
            },
            keys,
        )
        == []
    )


def test_the_template_is_current():
    """Every text the code shows is in the template: run `boorulab locale update`. The
    texts are collected in a fresh process, as the command does: other tests register
    steps and filters of their own."""
    current = set(tools.fresh_texts())
    template = set(i18n.template_keys())
    assert not current - template, f"not in the template: {sorted(current - template)[:10]}"
    assert not template - current, f"no longer shown: {sorted(template - current)[:10]}"


def test_every_shipped_language_passes_the_checker():
    keys = i18n.template_keys()
    for path in sorted(i18n.BUILT_IN.glob("*.json")):
        if path.stem == "template":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        bad = [p for p in tools.check(path.stem, data, keys) if p.kind != "missing"]
        assert not bad, f"{path.name}: {bad[:5]}"


def test_a_new_file_holds_every_text_empty():
    data = tools.new_file("ko", i18n.template_keys(), name="한국어", english="Korean")
    assert data["@meta"]["name"] == "한국어"
    assert set(data) - {"@meta"} == set(i18n.template_keys())
    assert all(value == "" for key, value in data.items() if key != "@meta")


def test_the_service_translates_at_its_boundary(folders, tmp_path):
    from boorulab.db import build_database
    from boorulab.service import Service, ServiceError
    from boorulab.service.ops import operation
    from boorulab.service.ops.args import NoArgs

    ext, _ = folders
    write(
        ext,
        "xx",
        {
            "no folder at {path}": "pas de dossier à {path}",
            "Keep posts with at least this score.": "XX score help",
        },
    )

    @operation("test_i18n_fail", NoArgs, light=True)
    def fail(svc, args):
        raise ConfigError(i18n.msg("no folder at {path}", path="C:/x"), field_path=("path",))

    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    svc = Service({"main": root}, config_dir=tmp_path / "config")
    try:
        with pytest.raises(ServiceError) as caught, i18n.using("xx"):
            svc.call("test_i18n_fail")
        assert caught.value.payload["message"] == "pas de dossier à C:/x"
        with pytest.raises(ServiceError) as caught:
            svc.call("test_i18n_fail")
        assert caught.value.payload["message"] == "no folder at C:/x"
        with i18n.using("qps"):
            catalog = svc.call("catalog")
        assert all(f["label"].startswith("⟦") for f in catalog["filters"] if f.get("label"))
        locale = svc.call("locale", {"want": "xx"})
        assert locale["lang"] == "xx" and locale["strings"]["no folder at {path}"]
        assert svc.call("locale", {"accept": ["xx-YY"]})["lang"] == "xx"
        assert svc.call("locale", {"accept": ["fr"]}) == {
            "lang": "en",
            "dir": "ltr",
            "name": "English",
            "machine": False,
            "strings": {},
        }
        assert (
            svc.call("settings_update", {"patch": {"language": "xx"}})["settings"]["language"]
            == "xx"
        )
        assert svc.call("locale")["lang"] == "xx"
        with pytest.raises(ServiceError):
            svc.call("settings_update", {"patch": {"language": "../evil"}})
    finally:
        svc.close()
        from boorulab.operations import OPERATIONS

        OPERATIONS.discard("test_i18n_fail")


def test_a_job_speaks_the_language_it_was_started_in(folders):
    import contextvars
    import threading

    seen = []
    with i18n.using("xx"):
        ctx = contextvars.copy_context()
    thread = threading.Thread(target=ctx.run, args=(lambda: seen.append(i18n.current()),))
    thread.start()
    thread.join()
    assert seen == ["xx"] and i18n.current() == "en"


def test_an_extensions_locales_are_read_while_it_is_loaded(tmp_path):
    from boorulab.extensions import load_extensions

    folder = tmp_path / "extensions" / "words"
    (folder / "locales").mkdir(parents=True)
    (folder / "__init__.py").write_text(
        'BOORULAB_EXTENSION = {"name": "Words"}\n', encoding="utf-8"
    )
    write(folder / "locales", "xx", {"Cancel": "ext cancel"})
    (ext,) = load_extensions(directory=tmp_path / "extensions", entry_points=False)
    try:
        assert ext.loaded and ext.as_dict()["locales"] is True
        assert i18n.translate("Cancel", "xx") == "ext cancel"
    finally:
        i18n.remove_folder(ext.locales)


def test_the_locale_commands(tmp_path, capsys, monkeypatch):
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    assert (
        main(
            [
                "locale",
                "new",
                "ko",
                "--name",
                "한국어",
                "--english",
                "Korean",
                "--out",
                str(tmp_path / "out"),
            ]
        )
        == 0
    )
    made = json.loads((tmp_path / "out" / "ko.json").read_text(encoding="utf-8"))
    assert made["@meta"]["english"] == "Korean"
    assert main(["locale", "check", str(tmp_path / "out" / "ko.json")]) == 1
    assert main(["locale", "check", "--allow-missing", str(tmp_path / "out" / "ko.json")]) == 0
    assert "0 of" in capsys.readouterr().out
    assert main(["locale", "new", "../x"]) == 2
    assert main(["locale", "list"]) == 0


def test_checking_a_language_leaves_out_the_extensions_texts(
    folders, tmp_path, capsys, monkeypatch
):
    """An extension's texts are in the merged files, and in none of BooruLab's template:
    they are not stale. A key no one has is, in a file or in the merged language."""
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    ext, yours = folders[0], tmp_path / "config" / "locales"
    yours.mkdir(parents=True)
    write(ext, "template", {"@about": "", "A text of the extension": {}, "Another of it": {}})
    write(ext, "xx", {"A text of the extension": "ext"})
    write(yours, "xx", {"Cancel": "c", "Another of it": "mine", "A text no one has": "n"})
    check = ["locale", "check", "--allow-missing"]
    assert main([*check, "xx"]) == 1
    said = capsys.readouterr().out
    assert "1 stale" in said and "stale: 'A text no one has'" in said and "of it" not in said
    assert main([*check, str(yours / "xx.json")]) == 1
    assert "1 stale" in capsys.readouterr().out
    write(yours, "xx", {"Cancel": "c", "Another of it": "mine"})
    i18n._cache.clear()  # rewritten within the clock's tick
    assert main([*check, "xx"]) == 0
    assert "stale" not in capsys.readouterr().out


def test_every_text_in_the_app_goes_through_t():
    """A literal that reads as words is a text to translate: t("…"), tn() or N_(). Code
    that only looks like words says so with `// i18n: code` on its line."""
    from boorulab.i18n.scan import untranslated

    assert untranslated(tools.SCRIPTS) == []
    # A stylesheet shows no words of its own: content: attr(data-…) set through t().
    styles = tools.SCRIPTS.parent / "css"
    worded = [
        (p.name, m.group(0))
        for p in sorted(styles.rglob("*.css"))
        for m in re.finditer(
            r"""content:\s*(["'])[^"']*[A-Za-z]{2}[^"']*\1""", p.read_text(encoding="utf-8")
        )
    ]
    assert worded == []


def test_the_scanner_sees_texts_and_skips_code(tmp_path):
    from boorulab.i18n.scan import literals, untranslated

    found = [
        x.text
        for x in literals('h("p", `Saved ${n} files`); /* "not this" */ x = /"re"/; y = "Done."')
    ]
    assert found == ["p", "Saved   files", "Done."]
    # A string inside ${…} is one of its own; a plural made by hand is words, however short.
    assert [x.text for x in literals('`${a}${b ? " (needs a key)" : ""}`')] == [
        " (needs a key)",
        "",
        "  ",
    ]
    (tmp_path / "x.js").write_text(
        'a = `${n} ${n === 1 ? "job" : "jobs"} running`;\n'
        'b = `${x}${y ? " (needs a key)" : ""}`;\n'
        'c = n === 1 ? "is-one" : "is-many"; // i18n: code\n'
        "d = `${n} saved, last ${when}`;\n"
        "e = `tile ${kind}`; f = `${n}px`; g = `${base}/static`;\n"
        "h = `${n} of ${total}`;\n",
        encoding="utf-8",
    )
    assert [(line, text) for _, line, text in untranslated(tmp_path)] == [
        (1, "    running"),
        (2, " (needs a key)"),
        (4, "  saved, last  "),
        (6, "  of  "),
        (1, '=== 1 ? "job" : "jobs"'),
    ]


def test_every_library_message_goes_through_msg():
    """An error the library makes with words uses msg(), so the app can show it in the
    user's language (UsageError, a programmer's mistake, stays English)."""
    from boorulab.i18n.scan import untranslated_py

    assert untranslated_py(tools.PACKAGE) == []


def test_a_message_inside_a_message_is_translated_too(folders):
    ext, _ = folders
    write(
        ext,
        "xx",
        {
            "cannot read {path}: {error}": "illisible {path} : {error}",
            "expected one of {choices}": "attendu : {choices}",
        },
    )
    inner = ConfigError(i18n.msg("expected one of {choices}", choices="a, b"))
    outer = i18n.msg("cannot read {path}: {error}", path="p", error=inner)
    assert outer == "cannot read p: expected one of a, b"
    assert i18n.translate(outer, "xx") == "illisible p : attendu : a, b"


def test_the_apps_words_come_back_translated_and_its_data_does_not(tmp_path):
    """In the made-up language every word the app shows is marked -- the catalogue's
    labels and help, a step of the funnel, a problem in the search, a save's steps, an
    error, a site's own texts, a theme -- while posts and tags come back as they are."""
    from boorulab.db import build_database
    from boorulab.service import Service, ServiceError

    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    svc = Service({"main": root}, config_dir=tmp_path / "config")
    marked = lambda text: text.startswith("⟦")  # noqa: E731
    try:
        with i18n.using("qps"):
            catalog = svc.call("catalog")
            labelled = [f for f in catalog["filters"] if f.get("label")]
            assert labelled and all(marked(f["label"]) for f in labelled)
            assert all(marked(f["unit"]) for f in catalog["filters"] if f.get("unit"))
            tag = svc.call("tags", {"query": {}})["tags"][0]["name"]
            steps = svc.call("explain", {"query": {"require": tag, "min_score": 5}})
            assert all(marked(s["description"]) for s in steps["steps"][1:])
            parsed = svc.call("parse", {"text": f"{tag} sort:nope"})
            assert parsed["problems"] and all(marked(p["message"]) for p in parsed["problems"])
            plan = svc.call(
                "save_plan", {"query": {}, "dest": str(tmp_path / "out"), "tag_files": True}
            )
            assert all(marked(s["summary"]) for s in plan["stages"])
            with pytest.raises(ServiceError) as caught:
                svc.call("count", {"query": {"require": "landscap"}})
            assert marked(caught.value.payload["message"])
            site = next(s for s in svc.call("sites") if s["name"] == "e621")
            assert marked(site["description"])
            assert all(marked(t["label"]) for t in svc.call("themes"))
            page = svc.call("page", {"query": {"require": tag}, "limit": 5})
            assert page["posts"] and not any(
                marked(str(v)) for p in page["posts"] for v in p.values()
            )
            assert not any(marked(t["name"]) for t in svc.call("tags", {"query": {}})["tags"])
    finally:
        svc.close()


def test_a_jobs_words_are_in_the_language_asked(tmp_path):
    from boorulab.service.jobs import Job

    job = Job(id=1, operation="save", title=i18n.msg("Save to {dest}", dest="out"), folder=None)
    job.progress = {"stage": "download", "unit": i18n.msg("files"), "done": 1, "total": 2}
    with i18n.using("qps"):
        row = job.as_dict()
    assert row["title"].startswith("⟦Šåvé tö out") and row["progress"]["unit"].startswith("⟦")
    assert row["progress"]["stage"] == "download"
    assert job.as_dict()["title"] == "Save to out"


def test_every_kind_an_extension_adds_has_a_name_in_settings():
    """Settings > Extensions says what each adds, by kind: every registry the library
    has, and every kind the app takes, is named there in the user's language. A point an
    extension opened (one may be installed here) goes by the label it gives itself."""
    from boorulab.contribution_points import POINTS
    from boorulab.extensions import registries

    source = (tools.SCRIPTS / "dialogs.js").read_text(encoding="utf-8")
    labels = source[source.index("const KIND_LABELS") : source.index("}; // i18n: code")]
    named = set(re.findall(r'(?:"([^"]+)"|(\w+)):\s*N_\(', labels))
    named = {a or b for a, b in named}
    app = (tools.SCRIPTS / "core" / "app.js").read_text(encoding="utf-8")
    kinds = set(
        re.findall(
            r'"(\w+)"', app[app.index("const KINDS") : app.index("];", app.index("const KINDS"))]
        )
    )
    assert (set(registries()) - set(POINTS)) | kinds <= named


def test_an_error_raised_again_keeps_its_message(tmp_path):
    """str(exc) as a new error's message flattens a msg() -- the scanner says so -- and
    message_arg keeps it, still translatable."""
    from boorulab.errors import message_arg
    from boorulab.i18n.scan import untranslated_py

    (tmp_path / "m.py").write_text(
        "from boorulab.errors import ConfigError\n"
        "try:\n    pass\nexcept ConfigError as exc:\n"
        "    raise ConfigError(str(exc))\n",
        encoding="utf-8",
    )
    assert untranslated_py(tmp_path) == [("m.py", 5, "Call")]
    # So does the caught error in an f-string, raised again through any helper.
    (tmp_path / "m.py").write_text(
        "try:\n    pass\nexcept ValueError as exc:\n    raise wrap(exc, f'stage x: {exc}')\n",
        encoding="utf-8",
    )
    assert untranslated_py(tmp_path) == [("m.py", 4, "JoinedStr")]
    made = ConfigError(i18n.msg("no folder at {path}", path="x"))
    again = ConfigError(message_arg(made), field_path=("a",))
    assert isinstance(again.args[0], i18n.Message) and str(again) == "no folder at x"
