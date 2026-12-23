"""What BooruLab keeps on disk says its format and is written whole or not at all.

A file from a newer BooruLab is refused in words -- never misread, never overwritten -- one
from before formats were kept still reads, and an interrupted write leaves the old file.
"""

from __future__ import annotations

import json
import os

import polars as pl
import pytest

from boorulab import formats, paths
from boorulab.errors import MalformedExportError, NewerFormatError


def from_a_newer_boorulab(path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data[formats.KEY] = 99
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_collection(tmp_path):
    from boorulab.options import Profile

    profile = Profile(name="pets", batches={"cats": "require=cat"})
    path = profile.save(tmp_path / "pets.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[formats.KEY] == 1 and Profile.load(path) == profile
    del data[formats.KEY]  # written before formats were kept
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Profile.load(path) == profile
    from_a_newer_boorulab(path)
    with pytest.raises(NewerFormatError, match="newer BooruLab"):
        Profile.load(path)


def test_app_settings(tmp_path):
    from boorulab.service.settings import SettingsStore

    store = SettingsStore(tmp_path / "settings.json")
    store.update({"theme": "dark"})
    assert json.loads(store.path.read_text(encoding="utf-8"))[formats.KEY] == 1
    assert store.load().theme == "dark"
    from_a_newer_boorulab(store.path)
    with pytest.raises(NewerFormatError):
        store.load()
    with pytest.raises(NewerFormatError):
        store.update({"theme": "light"})
    assert json.loads(store.path.read_text(encoding="utf-8"))[formats.KEY] == 99


def test_saved_searches(tmp_path):
    from boorulab.searches import SavedSearch, SavedSearches

    searches = SavedSearches(tmp_path)
    searches.save(SavedSearch(name="cats", query={"require": "cat"}))
    assert json.loads(searches.path.read_text(encoding="utf-8"))[formats.KEY] == 1
    assert [s.name for s in searches.list()] == ["cats"]
    from_a_newer_boorulab(searches.path)
    with pytest.raises(NewerFormatError):
        searches.list()


def test_the_list_of_databases(tmp_path):
    from boorulab.service.databases import DatabaseList

    path = tmp_path / "databases.json"
    path.write_text(json.dumps([{"name": "e621", "root": str(tmp_path)}]), encoding="utf-8")
    known = DatabaseList(path)
    assert known.load() == {"e621": tmp_path}  # the bare list from before formats
    known.remember("other", tmp_path / "other")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[formats.KEY] == 1
    assert {d["name"] for d in data["databases"]} == {"e621", "other"}
    from_a_newer_boorulab(path)
    with pytest.raises(NewerFormatError):
        known.load()


def test_a_ledger(tmp_path):
    from boorulab.history import History

    ledger = History(tmp_path / "ledger.parquet")
    ledger.record(pl.DataFrame({"id": [1, 2], "md5": ["a" * 32, "b" * 32]}), status="ok")
    assert pl.read_parquet_metadata(ledger.path)[formats.KEY] == "1"
    assert len(ledger) == 2
    pl.read_parquet(ledger.path).write_parquet(ledger.path, metadata={formats.KEY: "99"})
    with pytest.raises(NewerFormatError):
        ledger.frame()


def test_a_build_record(tmp_path):
    from boorulab.db.common import BuildReport

    path = tmp_path / "build_meta.json"
    BuildReport(source="posts.csv", rows=3).save(path)
    assert json.loads(path.read_text(encoding="utf-8"))[formats.KEY] == 1
    assert BuildReport.load(path).rows == 3
    from_a_newer_boorulab(path)
    with pytest.raises(NewerFormatError):
        BuildReport.load(path)


def test_a_running_servers_file(tmp_path):
    from boorulab.gui.runtime import read_runtime, write_runtime

    path = write_runtime(tmp_path, 8621, "token-0001")
    data = read_runtime(tmp_path, 8621)
    assert data[formats.KEY] == 1 and data["token"] == "token-0001"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    from_a_newer_boorulab(path)
    assert read_runtime(tmp_path, 8621) is None  # a newer server: not one to speak to


def test_an_export_manifest(tmp_path):
    from boorulab.exchange import Manifest, read_manifest

    Manifest(site="e621").save(tmp_path)
    assert read_manifest(tmp_path).site == "e621"
    path = tmp_path / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(MalformedExportError, match="update boorulab"):
        read_manifest(tmp_path)


def test_an_interrupted_write_leaves_the_old_file(tmp_path, monkeypatch):
    from boorulab.options import Profile

    path = Profile(name="pets").save(tmp_path / "pets.json")
    before = path.read_text(encoding="utf-8")

    def full_disk(src, dst):
        raise OSError("no space left on the device")

    monkeypatch.setattr(paths.os, "replace", full_disk)
    with pytest.raises(OSError, match="no space"):
        Profile(name="pets", description="changed").save(path)
    with pytest.raises(OSError, match="no space"):
        paths.write_parquet_atomic(pl.DataFrame({"a": [1]}), tmp_path / "table.parquet")
    assert path.read_text(encoding="utf-8") == before
    assert not (tmp_path / "table.parquet").exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_a_version_must_be_a_whole_number():
    assert formats.check({}, 1, "f") == 1
    assert formats.check({formats.KEY: "1"}, 1, "f") == 1
    for bad in (0, -1, "x", 1.5, True):
        with pytest.raises(NewerFormatError, match="whole number"):
            formats.check({formats.KEY: bad}, 1, "f")


def test_a_damaged_list_of_databases_is_kept_not_overwritten(tmp_path, caplog):
    from boorulab.service.databases import DatabaseList

    path = tmp_path / "databases.json"
    damaged = '{"format_version": 1, "databases": [{"name": "e621", "ro'
    path.write_text(damaged, encoding="utf-8")
    known = DatabaseList(path)

    with caplog.at_level("WARNING", logger="boorulab.service.databases"):
        assert known.load() == {}
    assert "cannot read the database list" in caplog.text
    assert path.read_text(encoding="utf-8") == damaged  # reading changes nothing

    known.remember("other", tmp_path / "other")

    aside = list(tmp_path.glob("databases.json.*.bad"))
    assert [p.read_text(encoding="utf-8") for p in aside] == [damaged]
    assert known.load() == {"other": (tmp_path / "other").resolve()}


def test_no_test_reaches_this_computers_keychain():
    """Storing a key in the file removes the keychain's copy, as BooruLab does, and a key
    is read from the keychain first: a test that reached this computer's would delete or
    find the developer's own keys. The keychain is unavailable to every test, in this
    process and in any it starts, unless a test sets a stand-in."""
    import subprocess
    import sys

    from boorulab.credentials import keyring_available

    assert not keyring_available()
    started = subprocess.run(
        [
            sys.executable,
            "-c",
            "from boorulab.credentials import keyring_available as k; print(k())",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert started.stdout.strip() == "False"


def test_the_credentials_file(tmp_path, monkeypatch):
    from boorulab.credentials import credentials_file, find_credentials, save_credentials

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))  # never the user's
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)
    save_credentials("gelbooru", "12345", "key-0001", store="file")
    path = credentials_file()
    assert "format_version = 1" in path.read_text(encoding="utf-8")
    assert find_credentials("gelbooru").login == "12345"
    # One from before formats were kept reads as format 1.
    path.write_text('[gelbooru]\nlogin = "1"\napi_key = "k"\n', encoding="utf-8")
    assert find_credentials("gelbooru").login == "1"
    # A newer BooruLab's: refused, and a change never overwrites it.
    newer = 'format_version = 99\n[gelbooru]\nlogin = "1"\napi_key = "k"\n'
    path.write_text(newer, encoding="utf-8")
    with pytest.raises(NewerFormatError):
        find_credentials("gelbooru")
    with pytest.raises(NewerFormatError):
        save_credentials("danbooru", "2", "k2", store="file")
    assert path.read_text(encoding="utf-8") == newer
