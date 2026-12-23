"""Sources: the databases the app opens, building them, fetching one through a site's
API, and the accounts those requests use.

What matters: the app remembers its databases (so ``--db`` is needed once), can start
with none, closes a database while it is rebuilt, and never hands a key back.
"""

from __future__ import annotations

import os
import shutil
import time

import pytest

from boorulab.service import Service, ServiceError

from . import fixtures


@pytest.fixture()
def config(tmp_path, monkeypatch):
    """A private config folder, no stored keys, no keychain."""
    folder = tmp_path / "config"
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(folder))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)
    import boorulab.credentials as credentials

    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    return folder


@pytest.fixture(scope="module")
def exports(tmp_path_factory):
    """A folder holding the fixture site's exports, not built."""
    root = tmp_path_factory.mktemp("exports_only")
    fixtures.write_all(root / "samples")
    return root


def wait(svc, job, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = svc.jobs.get(job["id"]).state
        if state not in ("queued", "running"):
            return svc.jobs.get(job["id"])
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_the_app_can_start_with_no_database(config):
    svc = Service(config_dir=config, remembered=True)
    try:
        assert svc.call("info")["default_db"] is None
        assert svc.call("databases")["databases"] == []
        with pytest.raises(ServiceError, match="no database yet"):
            svc.call("count", {"query": {}})
    finally:
        svc.close()


def test_databases_are_remembered_and_forgotten(config, exports, tmp_path):
    first = Service({"here": exports}, config_dir=config, remembered=True)
    first.close()
    again = Service(config_dir=config, remembered=True)
    try:
        assert [d["name"] for d in again.databases()] == ["here"]
        assert again.call("database_forget", {"name": "here"})["default_db"] is None
        assert exports.exists() and any(exports.iterdir()), "forgetting deletes nothing"
    finally:
        again.close()
    assert Service(config_dir=config, remembered=True).databases() == []
    # A library user's service sees only what it is given.
    Service({"here": exports}, config_dir=config, remembered=True).close()
    assert Service(config_dir=config).databases() == []


def test_a_folder_is_checked_added_and_built(config, exports, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(exports, root)
    svc = Service(config_dir=config, remembered=True)
    try:
        check = svc.call("database_check", {"path": str(root)})
        assert check["status"]["exports"]["posts"] and check["status"]["ready"] is not None
        assert check["name"] == "copy"
        added = svc.call("database_add", {"path": str(root), "name": "fixture"})
        assert added["name"] == "fixture" and svc.default_db == "fixture"
        assert not svc.databases()[0]["built"]
        with pytest.raises(ServiceError, match="open already"):
            svc.call("database_add", {"path": str(root), "name": "other"})

        job = wait(svc, svc.call("database_build", {"db": "fixture"}))
        assert job.state == "done", job.error
        assert job.folder == str(root.resolve())
        assert svc.databases()[0]["built"]
        assert svc.call("count", {"db": "fixture", "query": {}})["count"] > 0
    finally:
        svc.close()


def test_a_busy_database_does_not_open(config, exports):
    svc = Service({"x": exports}, config_dir=config)
    try:
        with svc.busy("x", "building"):
            with pytest.raises(ServiceError, match="busy"):
                svc.call("count", {"db": "x", "query": {}})
            assert svc.databases()[0]["busy"] == "building"
        assert svc.databases()[0]["busy"] is None
    finally:
        svc.close()


def test_bad_names_and_missing_folders_are_refused(config, tmp_path):
    svc = Service(config_dir=config)
    try:
        with pytest.raises(ServiceError, match="no folder"):
            svc.call("database_add", {"path": str(tmp_path / "nowhere")})
        with pytest.raises(ServiceError, match="usable database name"):
            svc.call("database_add", {"path": str(tmp_path), "name": "../up"})
    finally:
        svc.close()


def test_a_key_goes_in_and_never_comes_back(config):
    svc = Service(config_dir=config)
    secret = "sources-test-key-4242"
    try:
        answer = svc.call(
            "account_set", {"site": "e621", "login": "someone", "api_key": secret, "store": "file"}
        )
        assert secret not in repr(answer)
        row = next(s for s in svc.call("sites") if s["name"] == "e621")
        assert any(a["used"] and a["source"] == "file" for a in row["accounts"])
        assert secret not in repr(svc.call("sites"))
        # A refused request does not echo the key in its error.
        with pytest.raises(ServiceError) as caught:
            svc.call(
                "account_set",
                {"site": "e621", "login": "someone", "api_key": secret, "store": "nowhere"},
            )
        assert secret not in repr(caught.value.payload)
        cleared = svc.call("account_clear", {"site": "e621"})
        assert cleared["removed_from"]
    finally:
        svc.close()


def test_a_site_row_says_where_a_key_goes_and_when_a_file_moved_it(config):
    """The key dialog names the address, and warns when a site file moved a built-in."""
    from boorulab.sites import E621, register_site

    svc = Service(config_dir=config)
    try:
        row = next(s for s in svc.call("sites") if s["name"] == "e621")
        assert (row["api_host"], row["moved_from"]) == ("https://e621.net", "")
        register_site(
            E621.replace(api=E621.api.model_copy(update={"base_url": "https://elsewhere.example"})),
            replace=True,
        )
        row = next(s for s in svc.call("sites") if s["name"] == "e621")
        assert (row["api_host"], row["moved_from"]) == (
            "https://elsewhere.example",
            "https://e621.net",
        )
    finally:
        register_site(E621, replace=True)
        svc.close()


def test_a_site_row_says_when_the_key_in_use_is_not_sent(config):
    """The card says a key is in use; it also says when that key is held to another
    address than the site's API, or kept with one that is no address, so the app can
    say why it is not sent before Test or a search finds out."""
    from boorulab.credentials import credentials_file, save_credentials
    from boorulab.sites import E621, register_site

    def e621_row() -> dict:
        return next(s for s in svc.call("sites") if s["name"] == "e621")

    save_credentials("e621", "someone", "card-key-0024", store="file", host=E621.api.base_url)
    svc = Service(config_dir=config)
    try:
        assert (e621_row()["key_for"], e621_row()["key_bad_host"]) == ("", "")
        register_site(
            E621.replace(api=E621.api.model_copy(update={"base_url": "https://elsewhere.example"})),
            replace=True,
        )
        assert (e621_row()["key_for"], e621_row()["key_bad_host"]) == ("https://e621.net", "")
        register_site(E621, replace=True)
        text = credentials_file().read_text(encoding="utf-8")
        credentials_file().write_text(
            text.replace('api_host = "https://e621.net"', 'api_host = "e621.net"'), encoding="utf-8"
        )
        row = e621_row()  # the list of sites still comes
        assert (row["key_for"], row["key_bad_host"]) == ("", "e621.net")
        assert "card-key-0024" not in repr(row)
    finally:
        register_site(E621, replace=True)
        svc.close()


def test_a_database_is_fetched_through_an_api(config, tmp_path, monkeypatch):
    from boorulab.sites import E621, SITES, register_site

    from .fake_api import ApiServer, FakeApi, local_site

    with ApiServer(FakeApi()) as api:
        register_site(local_site(E621, api.base).replace(name="testbooru"), replace=True)
        monkeypatch.setenv("BOORULAB_TESTBOORU_LOGIN", api.login)
        monkeypatch.setenv("BOORULAB_TESTBOORU_API_KEY", api.api_key)
        svc = Service(config_dir=config, remembered=True)
        try:
            job = wait(
                svc,
                svc.call(
                    "database_fetch",
                    {
                        "site": "testbooru",
                        "path": str(tmp_path / "fetched"),
                        "search": "river",
                        "limit": 4,
                        "tag_counts": "local",
                    },
                ),
            )
            assert job.state == "done", job.error
            assert job.result["name"] == "testbooru"
            assert svc.call("count", {"db": "testbooru", "query": {}})["count"] == 4
            assert svc.call("account_test", {"site": "testbooru"})["source"] == "environment"
            # The folder holds a database now: a second fetch into it is refused.
            with pytest.raises(ServiceError, match="holds a database"):
                svc.call(
                    "database_fetch",
                    {"site": "testbooru", "path": str(tmp_path / "fetched"), "name": "again"},
                )
        finally:
            svc.close()
            SITES.discard("testbooru")


def test_the_sync_operation_builds_what_was_fetched_and_not_built(config, tmp_path, monkeypatch):
    """The operation the app called before Update: it rebuilds when an earlier fetch into
    the database's export was not followed by its rebuild, with nothing new on the site."""
    from boorulab.api import sync
    from boorulab.sites import E621, SITES, register_site

    from .fake_api import ApiServer, FakeApi, local_site, make_posts

    with ApiServer(FakeApi()) as api:
        register_site(local_site(E621, api.base).replace(name="testbooru"), replace=True)
        monkeypatch.setenv("BOORULAB_TESTBOORU_LOGIN", api.login)
        monkeypatch.setenv("BOORULAB_TESTBOORU_API_KEY", api.api_key)
        svc = Service(config_dir=config, remembered=True)
        try:
            args = {"site": "testbooru", "path": str(tmp_path / "f"), "search": "forest"}
            job = wait(svc, svc.call("database_fetch", args))
            assert job.state == "done", job.error
            held = svc.call("count", {"db": "testbooru", "query": {}})["count"]
            api.posts += make_posts(12, start_id=5000)
            export = svc.call("databases")["databases"][0]["status"]["source"]
            assert sync(export).posts == 4  # fetched, and the rebuild never ran

            job = wait(svc, svc.call("database_sync", {"db": "testbooru"}))
            assert job.state == "done", job.error
            assert job.result["fetch"]["posts"] == 0
            assert svc.call("count", {"db": "testbooru", "query": {}})["count"] == held + 4
        finally:
            svc.close()
            SITES.discard("testbooru")


def test_the_app_command_opens_remembered_databases(config, tmp_path, monkeypatch):
    import argparse

    from boorulab.cli_app import _databases

    monkeypatch.chdir(tmp_path)
    plain = argparse.Namespace(db=None, root=None)
    assert _databases(plain) == {}, "a folder without a database is not opened"
    assert _databases(argparse.Namespace(db=None, root=str(tmp_path))) == {
        tmp_path.name: str(tmp_path)
    }


def test_the_thread_setting_is_read_before_polars(config):
    import json

    from boorulab._threads import app_setting

    (config / "app").mkdir(parents=True)
    (config / "app" / "settings.json").write_text(json.dumps({"threads": 3}), encoding="utf-8")
    assert app_setting("threads") == 3
    assert app_setting("nothing") is None


# ------------------------------------------- a site's export files, and an update


@pytest.fixture()
def listed_site(config):
    """A stand-in site that lists its export files and has an API, with the stand-ins
    for both: ``(api, files, site)``."""
    import boorulab.service.sources as sources
    from boorulab.sites import E621, SITES, register_site

    from .fake_api import ApiServer, FakeApi, local_site
    from .fake_cdn import CdnServer, FakeCdn

    sources._LISTINGS.clear()
    with ApiServer(FakeApi()) as api, CdnServer(FakeCdn()) as files:
        site = local_site(E621, api.base).replace(name="listbooru", title="Listbooru")
        register_site(site, replace=True)
        try:
            yield api, files, site
        finally:
            SITES.discard("listbooru")
            sources._LISTINGS.clear()


def list_requests(api) -> int:
    return sum(path == "/db_exports.json" for _, path, _, _ in api.requests)


def test_a_sites_export_files_are_described_before_anything_is_downloaded(
    config, listed_site, tmp_path
):
    from .test_export_download import exports as bodies
    from .test_export_download import listed

    api, files, _ = listed_site
    api.answer_next.append(listed(files, bodies()))
    svc = Service(config_dir=config)
    try:
        row = next(s for s in svc.call("sites") if s["name"] == "listbooru")
        assert row["export_list"] is True
        # A site chosen, no folder yet: the files and their size, and no word of room.
        first = svc.call("database_exports", {"site": "listbooru"})
        plan = first["plan"]
        assert [f["table"] for f in plan["files"]] == ["posts", "tags", "pools"]
        assert all(f["target"] is None and not f["present"] for f in plan["files"])
        assert plan["download_bytes"] == sum(len(b) for b in bodies().values())
        assert plan["free"] is None and plan["root"] is None and plan["date"] == "2026-12-17"
        assert "no images or videos" in plan["holds"]
        assert first["steps"] == ["exports", "posts"] and first["api"] is True
        # Then a folder: the room there, and the site is not asked a second time.
        (tmp_path / "ws").mkdir()
        (tmp_path / "ws" / "tags-2026-12-17.csv.gz").write_bytes(bodies()["tags"])
        second = svc.call("database_exports", {"site": "listbooru", "path": str(tmp_path / "ws")})
        assert second["plan"]["free"] > 0 and second["plan"]["enough_space"] is True
        assert [f["present"] for f in second["plan"]["files"]] == [False, True, False]
        assert list_requests(api) == 1 and files.requests == {}
        with pytest.raises(ServiceError, match="lists no export files"):
            svc.call("database_exports", {"site": "danbooru"})
        with pytest.raises(ServiceError, match="name a database or a site"):
            svc.call("database_exports", {})
    finally:
        svc.close()


def test_a_database_is_built_from_a_sites_export_files(config, listed_site, tmp_path):
    from .test_export_download import exports as bodies
    from .test_export_download import listed

    api, files, _ = listed_site
    svc = Service(config_dir=config, remembered=True)
    args = {"site": "listbooru", "path": str(tmp_path / "new" / "folder")}
    try:
        # A file the site cannot give: the job fails, and the folder stays open as a
        # database with nothing built, for the same work to be run again.
        entries = listed(files, bodies())
        files.gone.add("posts.csv.gz")
        api.answer_next.append(entries)
        job = wait(svc, svc.call("database_download", args))
        assert job.state == "failed" and "could not be downloaded" in job.error["message"]
        assert [(d["name"], d["built"], d["busy"]) for d in svc.databases()] == [
            ("listbooru", False, None)
        ]

        files.gone.clear()
        api.answer_next.append(listed(files, bodies()))
        job = wait(svc, svc.call("database_download", args))
        assert job.state == "done", job.error
        assert job.result["name"] == "listbooru" and job.folder == str(tmp_path / "new" / "folder")
        assert job.title == "Build listbooru's database from its exports"
        # Built from the exports, and the posts since added through the API.
        assert job.result["added"] == len(api.posts) and not job.result["posts_error"]
        assert [d["name"] for d in svc.databases()] == ["listbooru"]
        status = svc.call("databases")["databases"][0]["status"]
        assert status["ready"] and status["topped_up"].startswith("20")
        assert svc.call("count", {"db": "listbooru", "query": {}})["count"] > len(api.posts)
        # No image was asked for: only the list's three files.
        assert set(files.requests) == {"posts.csv.gz", "tags.csv.gz", "pools.csv.gz"}

        with pytest.raises(ServiceError, match="holds a database already"):
            svc.call("database_download", args)
        with pytest.raises(ServiceError, match="lists no export files"):
            svc.call("database_download", {"site": "danbooru", "path": str(tmp_path / "d")})
        with pytest.raises(ServiceError, match="named listbooru is open already"):
            svc.call(
                "database_download",
                {"site": "listbooru", "path": str(tmp_path / "other"), "name": "listbooru"},
            )
    finally:
        svc.close()


def test_a_download_stopped_after_the_build_is_carried_on(
    config, listed_site, tmp_path, monkeypatch
):
    """Stopped while the newer posts are being added, the database is built already.
    Resume runs the same work again: it is not refused for the database it made, it
    downloads nothing again and adds the posts. Once the work is done, the same call
    is refused as before."""
    import boorulab.api.account as account
    from boorulab.errors import Cancelled

    from .test_export_download import exports as bodies
    from .test_export_download import listed

    api, files, _ = listed_site
    svc = Service(config_dir=config)
    args = {"site": "listbooru", "path": str(tmp_path / "ws")}
    real = account.topup

    def stopped(*a, **kw):
        raise Cancelled("stopped")

    try:
        api.answer_next.append(listed(files, bodies()))
        monkeypatch.setattr(account, "topup", stopped)
        job = wait(svc, svc.call("database_download", args))
        assert job.state == "cancelled"
        assert [(d["name"], d["built"]) for d in svc.databases()] == [("listbooru", True)]

        monkeypatch.setattr(account, "topup", real)
        api.answer_next.append(listed(files, bodies()))
        asked = dict(files.requests)
        again = wait(svc, svc.jobs.get(job.id).rerun().as_dict())
        assert again.state == "done", again.error
        assert again.run == 2 and again.result["added"] == len(api.posts)
        assert files.requests == asked  # no export file was downloaded a second time

        with pytest.raises(ServiceError, match="holds a database already"):
            svc.call("database_download", args)
    finally:
        svc.close()


def test_a_download_stopped_during_the_build_is_carried_on(
    config, listed_site, tmp_path, monkeypatch
):
    """Stopped in the build after the posts table is written: a build is put in place
    whole or not at all, so no database is left, and Resume builds it."""
    import boorulab.db as db
    from boorulab.errors import Cancelled

    from .test_export_download import exports as bodies
    from .test_export_download import listed

    api, files, _ = listed_site
    svc = Service(config_dir=config)
    args = {"site": "listbooru", "path": str(tmp_path / "ws")}
    real = db.build_pools_parquet

    def stopped(*a, **kw):
        raise Cancelled("stopped")

    try:
        api.answer_next.append(listed(files, bodies()))
        monkeypatch.setattr(db, "build_pools_parquet", stopped)
        job = wait(svc, svc.call("database_download", args))
        assert job.state == "cancelled"
        assert [(d["name"], d["built"]) for d in svc.databases()] == [("listbooru", False)]

        monkeypatch.setattr(db, "build_pools_parquet", real)
        api.answer_next.append(listed(files, bodies()))
        again = wait(svc, svc.jobs.get(job.id).rerun().as_dict())
        assert again.state == "done", again.error
        assert svc.call("databases")["databases"][0]["status"]["ready"]
    finally:
        svc.close()


def test_only_the_tables_chosen_are_downloaded_and_never_without_posts_and_tags(
    config, listed_site, tmp_path
):
    from .test_export_download import exports as bodies
    from .test_export_download import listed

    api, files, _ = listed_site
    api.answer_next.append(listed(files, bodies()))
    svc = Service(config_dir=config)
    try:
        job = wait(
            svc,
            svc.call(
                "database_download",
                {"site": "listbooru", "path": str(tmp_path / "ws"), "tables": [], "topup": False},
            ),
        )
        assert job.state == "done", job.error
        assert set(files.requests) == {"posts.csv.gz", "tags.csv.gz"}
        assert job.result["fetch"] is None and job.result["added"] == 0
    finally:
        svc.close()


def test_a_database_is_updated_by_what_its_site_offers(config, listed_site, tmp_path):
    from boorulab.db import build_database
    from boorulab.sites import SITES, register_site

    from .test_export_download import built_from_exports, listed
    from .test_export_download import exports as bodies

    api, files, site = listed_site
    built_from_exports(tmp_path / "ws", "listbooru")
    register_site(site.replace(name="handbooru", export_list=None, api=None), replace=True)
    fixtures.write_all(tmp_path / "hand")
    build_database(tmp_path / "hand", site="handbooru")
    svc = Service({"mine": tmp_path / "ws", "hand": tmp_path / "hand"}, config_dir=config)
    try:
        api.answer_next.append(listed(files, bodies()))
        told = svc.call("database_exports", {"db": "mine"})
        assert told["steps"] == ["exports", "posts"] and told["site"] == "listbooru"
        assert len(told["plan"]["files"]) == 3 and told["plan"]["date"] == "2026-12-17"
        assert files.requests == {}

        api.answer_next.append(listed(files, bodies()))
        job = wait(svc, svc.call("database_update", {"db": "mine"}))
        assert job.state == "done", job.error
        assert job.title == "Update mine" and job.result["steps"] == ["exports", "posts"]
        assert set(job.result["rebuilt"]) >= {"posts", "tags"}
        assert job.result["added"] == len(api.posts)
        assert svc.databases()[0]["busy"] is None

        # Only the posts since: nothing is asked of the list or the file host.
        before = (list_requests(api), dict(files.requests))
        job = wait(svc, svc.call("database_update", {"db": "mine", "exports": False}))
        assert job.state == "done" and job.result["steps"] == ["posts"]
        assert (list_requests(api), dict(files.requests)) == before

        # A site with no list and no API: said at once, and in the dialog's answer.
        none = svc.call("database_exports", {"db": "hand"})
        assert none["steps"] == [] and "by hand" in none["why_not"] and none["plan"] is None
        with pytest.raises(ServiceError, match="lists no export files and has no API"):
            svc.call("database_update", {"db": "hand"})
        with pytest.raises(ServiceError, match="nothing to update"):
            svc.call("database_update", {"db": "mine", "exports": False, "posts": False})
    finally:
        svc.close()
        SITES.discard("handbooru")


def test_nothing_about_exports_or_an_update_names_a_site():
    """Which site lists its exports, and which has an API, is each site's profile. The
    code that downloads, updates and offers both reads the profile and names no site,
    so a site added tomorrow is served by it as it is."""
    from pathlib import Path

    from boorulab.sites import listed_sites

    repo = Path(__file__).resolve().parent.parent
    names = [site.name.lower() for site in listed_sites()]
    # Said as an example in a comment or a placeholder, not acted on.
    examples = {
        "boorulab/api/site_exports.py": ("e621's is", "e621 lists one of 10 GB"),
        "boorulab/service/sources.py": ("Gelbooru: its user id",),
        "boorulab/gui/static/js/sources.js": ('placeholder: "D:/boorus/e621"',),
    }
    named = []
    for path in (
        "boorulab/api/site_exports.py",
        "boorulab/api/update.py",
        "boorulab/download/single.py",
        "boorulab/service/sources.py",
        "boorulab/gui/static/js/sources.js",
    ):
        for number, line in enumerate((repo / path).read_text(encoding="utf-8").splitlines(), 1):
            if any(example in line for example in examples.get(path, ())):
                continue
            named += [f"{path}:{number}: {name}" for name in names if name in line.lower()]
    assert named == []


def test_the_app_calls_the_database_operations_with_arguments_they_take():
    """The Sources page's calls, read from its script: each operation exists and is
    given only arguments its input has."""
    import re
    from pathlib import Path

    from boorulab.operations import OPERATIONS

    script = Path(__file__).resolve().parent.parent / "boorulab/gui/static/js/sources.js"
    text = script.read_text(encoding="utf-8")
    seen = set()
    for match in re.finditer(r'api\.op\("(database_\w+)",\s*\{', text):
        name, start = match.group(1), match.end()
        depth, end = 1, start
        while depth:  # to the brace that closes the arguments
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        body = re.sub(r"//[^\n]*", "", text[start : end - 1])  # comments
        for nested in (r"\"[^\"]*\"", r"\([^()]*\)", r"\{[^{}]*\}", r"\([^()]*\)"):
            body = re.sub(nested, "", body)
        given = set(re.findall(r"(?:^|,)\s*(\w+)\s*:", body))
        given |= set(re.findall(r"(?:^|,)\s*(\w+)\s*(?=,|$)", body))  # shorthand: { path }
        fields = set(OPERATIONS.lookup(name).input.model_fields)
        assert given <= fields, f"{name}: {sorted(given - fields)} not in {sorted(fields)}"
        seen.add(name)
    assert {"database_exports", "database_download", "database_update"} <= seen
