"""Text a person gives BooruLab may begin with a byte-order mark (BOM), as Notepad's
"UTF-8 with BOM", Windows PowerShell's ``Set-Content -Encoding utf8`` and its pipe into
a program write it. The mark is dropped wherever such text is read: from stdin, and from
the files a person writes by hand."""

from __future__ import annotations

import io
import json

BOM = b"\xef\xbb\xbf"


def _stdin(monkeypatch, data: bytes, encoding: str = "cp1252") -> None:
    """A piped stdin: the bytes the other program wrote, in a stream Python would have
    decoded in the system's code page."""
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), encoding=encoding))


def test_stdin_is_read_as_utf8_with_its_mark_dropped(monkeypatch):
    from boorulab.text_input import read_stdin

    _stdin(monkeypatch, BOM + '{"batch": "湖"}'.encode("utf-8"))
    assert read_stdin() == '{"batch": "湖"}'
    _stdin(monkeypatch, '{"batch": "湖"}'.encode("utf-8"))
    assert read_stdin() == '{"batch": "湖"}'


def test_stdin_lines_end_as_python_reads_them(monkeypatch):
    """Windows shells end a piped line with \\r\\n; sys.stdin.read() gave \\n, and so
    does this: a prompt's term that runs over a line break carries no \\r."""
    from boorulab.text_input import read_stdin

    _stdin(monkeypatch, BOM + b"cat,\r\nblue\r\nsky\rdog\n")
    assert read_stdin() == "cat,\nblue\nsky\ndog\n"


def test_stdin_that_is_not_utf8_is_read_in_the_systems_code_page(monkeypatch):
    import locale

    from boorulab.text_input import read_stdin

    text = "café, naïve"
    data = text.encode("cp1252")
    _stdin(monkeypatch, data)
    assert read_stdin() == data.decode(locale.getpreferredencoding(False), errors="replace")


def test_stdin_given_as_text_has_its_mark_dropped(monkeypatch):
    from boorulab.text_input import read_stdin

    monkeypatch.setattr("sys.stdin", io.StringIO('\ufeff{"name": "pipe"}'))
    assert read_stdin() == '{"name": "pipe"}'


def test_call_takes_json_piped_from_windows_powershell(monkeypatch):
    from boorulab.cli_call import _payload

    piped = '{"profile": "review", "batch": "湖", "dest": "sub"}\r\n'
    _stdin(monkeypatch, BOM + piped.encode("utf-8"))
    assert _payload("-") == {"profile": "review", "batch": "湖", "dest": "sub"}


def test_prompt_check_reads_a_piped_prompt_without_the_mark(monkeypatch):
    import argparse

    import boorulab.cli_tags as cli_tags
    from boorulab.errors import BooruLabError

    seen = {}

    def check_prompt(text, vocab, **_):
        seen["text"] = text
        raise BooruLabError("seen; no vocabulary needed")

    monkeypatch.setattr("boorulab.prompts.check_prompt", check_prompt)
    monkeypatch.setattr(cli_tags, "_workspace", lambda args: argparse.Namespace(vocab=None))
    _stdin(monkeypatch, BOM + "cat, 湖".encode("utf-8"))
    args = argparse.Namespace(text="-", syntax="plain", rare_below=None, json=False)
    assert cli_tags._cmd_prompt_check(args) != 0
    assert seen["text"] == "cat, 湖"


def test_a_collection_saved_with_the_mark_opens(tmp_path):
    from boorulab.options.profile import Profile

    path = tmp_path / "bom.json"
    text = '{"name": "bom", "batches": {"out": {"query": "min_score=0", "dest": "sub"}}}'
    path.write_bytes(BOM + text.encode("utf-8"))
    profile = Profile.load(path)
    assert profile.name == "bom" and profile.batches["out"].dest == "sub"


def test_a_site_file_saved_with_the_mark_loads(tmp_path):
    from boorulab.sites import E621, SITES, get_site, load_site_folder

    folder = tmp_path / "sites"
    folder.mkdir()
    site = E621.replace(name="bombooru", title="Bombooru")
    (folder / "bombooru.json").write_bytes(BOM + site.to_json().encode("utf-8"))
    try:
        report = load_site_folder(folder)
        assert report[0]["error"] is None and report[0]["sites"] == ["bombooru"]
        assert get_site("bombooru").title == "Bombooru"
    finally:
        SITES.discard("bombooru")


def test_a_credentials_file_saved_with_the_mark_is_read(monkeypatch, tmp_path):
    from boorulab.credentials import credentials_file, find_credentials, save_credentials

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    save_credentials("e621", "bom_user", "bom-key-0001", store="file")
    path = credentials_file()
    path.write_bytes(BOM + path.read_bytes())
    found = find_credentials("e621")
    assert (found.login, found.source) == ("bom_user", "file")


def test_lists_saved_with_the_mark_match_their_first_line(tmp_path):
    from boorulab.filters.ids import load_id_file
    from boorulab.lists import read_list
    from boorulab.options.stage_options import _tag_file
    from boorulab.tagfiles.ops import read_rename_file, read_tag_list

    ids = tmp_path / "ids.txt"
    ids.write_bytes(BOM + b"101\r\n202\r\n")
    assert load_id_file(ids) == ("101", "202")
    assert read_list(str(ids)) == ("101", "202")
    tags = tmp_path / "tags.txt"
    tags.write_bytes(BOM + b"cat\r\n# a comment\r\ndog\r\n")
    assert _tag_file(str(tags)) == ("cat", "dog")
    assert read_tag_list(tags) == ("cat", "dog")
    renames = tmp_path / "renames.txt"
    renames.write_bytes(BOM + b"cat,feline\r\n")
    assert read_rename_file(renames) == {"cat": "feline"}


def test_a_theme_saved_with_the_mark_keeps_its_label(tmp_path):
    from boorulab.service.themes import _theme_label

    path = tmp_path / "dusk.css"
    path.write_bytes(BOM + b"/* Theme: Late Dusk */\r\n:root { --bg: #112; }\r\n")
    assert _theme_label(path) == "Late Dusk"


def test_a_language_file_saved_with_the_mark_is_read(tmp_path, capsys, monkeypatch):
    from boorulab import i18n
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    yours = tmp_path / "config" / "locales"
    yours.mkdir(parents=True)
    path = yours / "xx.json"
    path.write_bytes(BOM + json.dumps({"Cancel": "湖"}, ensure_ascii=False).encode("utf-8"))
    i18n.set_user_folder(yours)
    try:
        held = i18n.catalog("xx")
        assert held.problems == [] and held.strings["Cancel"] == "湖"
        # by its code (the merged language) and by its file
        for target in ("xx", str(path)):
            assert main(["--no-extensions", "locale", "check", "--allow-missing", target]) == 0
            assert "1 of " in capsys.readouterr().out
    finally:
        i18n.set_user_folder(None)


def test_settings_saved_with_the_mark_are_read_and_kept(tmp_path):
    """Read as the defaults, they would be written over at the next change."""
    from boorulab.service.settings import SettingsStore

    path = tmp_path / "settings.json"
    path.write_bytes(BOM + json.dumps({"theme": "dark", "tile_size": 240}).encode("utf-8"))
    store = SettingsStore(path)
    assert store.load().theme == "dark" and store.problem is None
    store.update({"tile_size": 210})
    kept = json.loads(path.read_text(encoding="utf-8"))
    assert (kept["theme"], kept["tile_size"]) == ("dark", 210)
    assert not path.read_bytes().startswith(BOM)


def test_the_thread_setting_is_read_past_the_mark(monkeypatch, tmp_path):
    """Settings showed the number in the file while the app started with its own."""
    from boorulab._threads import app_setting

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path))
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "settings.json").write_bytes(BOM + b'{"threads": 3}')
    assert app_setting("threads") == 3


def test_saved_searches_and_the_database_list_saved_with_the_mark_are_read(tmp_path):
    from boorulab.searches import SavedSearches
    from boorulab.service.databases import DatabaseList

    searches = {"format_version": 1, "searches": [{"name": "湖", "text": "lake"}]}
    path = tmp_path / SavedSearches.FILE
    path.write_bytes(BOM + json.dumps(searches, ensure_ascii=False).encode("utf-8"))
    assert [(s.name, s.text) for s in SavedSearches(tmp_path).list()] == [("湖", "lake")]
    databases = {"format_version": 1, "databases": [{"name": "boards", "root": str(tmp_path)}]}
    path = tmp_path / "databases.json"
    path.write_bytes(BOM + json.dumps(databases).encode("utf-8"))
    assert DatabaseList(path).load() == {"boards": tmp_path}


def test_no_source_file_holds_the_mark_itself():
    """In source the mark is written "\\ufeff": the character itself cannot be seen, and
    an editor that drops it leaves code and a test that still run and check nothing."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    files = [*(root / "boorulab").rglob("*.py"), *(root / "tests").rglob("*.py")]
    marked = [str(p.relative_to(root)) for p in files if BOM in p.read_bytes()]
    assert len(files) > 100 and not marked, marked


def test_booru_labs_own_files_are_written_without_the_mark(tmp_path):
    from boorulab.options.profile import Profile

    batches = {"out": {"query": "min_score=0", "dest": "sub"}}
    profile = Profile.from_json(json.dumps({"name": "plain", "batches": batches}))
    path = tmp_path / "plain.json"
    profile.save(path)
    assert not path.read_bytes().startswith(BOM)
    assert Profile.load(path).name == "plain"
