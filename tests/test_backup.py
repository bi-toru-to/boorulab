"""What the README's "Backing up" says to keep is enough: a workspace's own records and the
config folder, copied somewhere new, come back whole once the database is built again
from the exports -- which are not part of the backup."""

from __future__ import annotations

import shutil

import polars as pl

from boorulab import Query, Workspace
from boorulab.db import build_database
from boorulab.lists import PostLists
from boorulab.searches import SavedSearch, SavedSearches
from boorulab.service import Service

from . import fixtures

#: What the README says to back up, relative to the workspace.
KEPT_IN_WORKSPACE = ("searches.json", "profiles", "db/history")


def test_a_backup_of_what_the_readme_names_restores_everything(tmp_path, monkeypatch):
    old_config = tmp_path / "old-config"
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(old_config))
    old = tmp_path / "old"
    fixtures.write_all(old / "samples")
    build_database(old)
    ws = Workspace(old).load_db()

    # The user's own records: a saved search, a collection, a ledger, a list, a setting.
    SavedSearches(old).save(SavedSearch(name="cats", query={"require": "cat"}, text="cat"))
    svc = Service({"main": old}, config_dir=old_config)
    svc.call("profile_new", {"template": "empty", "name": "mine"})
    svc.call("profile_add_batch", {"profile": "mine", "batch": "cats", "query": {"require": "cat"}})
    svc.call("settings_update", {"patch": {"thumbnail_cache_mb": 2048}})
    svc.close()
    posts = ws.collect(Query(require="cat"))
    ws.history().record(posts.df.select("id", "md5"), status="ok")
    PostLists().add("seen", posts.df["id"].to_list())

    # The backup: the config folder, and the workspace's records -- not db/, not exports.
    backup = tmp_path / "backup"
    shutil.copytree(old_config, backup / "config")
    for name in KEPT_IN_WORKSPACE:
        source = old / name
        if source.is_dir():
            shutil.copytree(source, backup / "workspace" / name)
        else:
            (backup / "workspace").mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup / "workspace" / name)

    # A new computer: the backup restored, the exports downloaded again, the database built.
    new_config, new = tmp_path / "new-config", tmp_path / "new"
    shutil.copytree(backup / "config", new_config)
    shutil.copytree(backup / "workspace", new)
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(new_config))
    fixtures.write_all(new / "samples")
    build_database(new)
    restored = Workspace(new).load_db()

    assert [s.name for s in SavedSearches(new).list()] == ["cats"]
    svc = Service({"main": new}, config_dir=new_config)
    try:
        assert list(svc.call("profile", {"name": "mine"})["profile"]["batches"]) == ["cats"]
        assert svc.call("settings", {})["settings"]["thumbnail_cache_mb"] == 2048
    finally:
        svc.close()
    assert restored.histories() == ["default"]
    assert len(restored.history()) == posts.df.height
    seen = PostLists().names()
    assert [entry["name"] for entry in seen] == ["seen"]
    assert restored.count(Query(not_in_lists=("seen",))) == restored.total_posts() - posts.df.height
    assert isinstance(
        pl.read_parquet(next((new / "db" / "history").glob("*.parquet"))), pl.DataFrame
    )
