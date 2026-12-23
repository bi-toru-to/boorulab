"""BooruLab knows no site in particular: with e621, Danbooru and Gelbooru unregistered,
a made-up booru defined only as a profile goes through everything -- built from its
exports without being named, searched, described, planned for saving -- from the
library, the app's operations and the command line. With no site at all, the app and the
commands still start and say what is missing.
"""

from __future__ import annotations

import pytest

from boorulab import Query, Workspace
from boorulab.__main__ import main
from boorulab.db import build_database
from boorulab.options import DownloadOptions
from boorulab.service import Service
from boorulab.sites import SITES

from .test_sites import TESTBOORU, write_testbooru

BUILT_IN = ("e621", "danbooru", "gelbooru")


@pytest.fixture()
def only():
    """Registers exactly the sites given, for one test; the built-in ones come back."""
    saved = {entity: dict(bucket) for entity, bucket in SITES._items.items()}

    def keep(*sites):
        SITES._items.clear()
        for site in sites:
            SITES.add(site)

    yield keep
    SITES._items.clear()
    SITES._items.update(saved)


@pytest.fixture()
def root(tmp_path, only):
    only(TESTBOORU)
    assert not any(name in SITES for name in BUILT_IN)
    root = tmp_path / "tb"
    write_testbooru(root / "samples")
    build_database(root)  # recognised from its header, nothing named
    return root


def test_the_library_needs_no_built_in_site(root):
    ws = Workspace(root).load_db()
    assert ws.site.name == "testbooru"
    query = Query(require="river", ratings=["general"])
    assert ws.count(query) == 1
    assert ws.explain(query)[-1]["rows"] == 1
    plan = ws.plan_download(
        ws.collect(Query()), root / "out", DownloadOptions(filename="{artist|slug}/{id}")
    )
    assert plan.height == 4
    assert all(url.startswith("https://cdn.testbooru.example/") for url in plan["url"])


def test_the_apps_operations_need_no_built_in_site(root, tmp_path):
    svc = Service({"main": root}, config_dir=tmp_path / "config")
    try:
        assert [s["name"] for s in svc.call("sites")] == ["testbooru"]
        assert svc.call("databases")["databases"][0]["site"] == "testbooru"
        catalog = svc.call("catalog")
        assert catalog["site"]["name"] == "testbooru"
        assert catalog["site"]["ratings"][0]["name"] == "general"
        parsed = svc.call("parse", {"text": "painter_ann rating:g"})
        assert parsed["query"] == {"ratings": ["general"], "require": "painter_ann"}
        query = {"query": parsed["query"]}
        assert svc.call("count", query)["count"] == 1
        assert [p["id"] for p in svc.call("page", {**query, "limit": 10})["posts"]] == [1]
        assert svc.call("post", {"id": 1})["rating"] == "general"
        assert svc.call("suggest", {"needle": "paint"})[0]["category"] == "artist"
        assert svc.call("tags", {"query": {}})["tags"]
        assert svc.call("stats", {"query": {}})["posts"] == 4
        assert svc.call("tag", {"name": "river"})["category"] == "general"
        assert svc.call("prompt_check", {"text": "river, sunsett"})
        assert svc.call("post_texts", {"ids": [1]})
        plan = svc.call(
            "save_plan",
            {
                "query": {},
                "dest": str(tmp_path / "saved"),
                "filename": "{artist|slug}/{id}",
                "tag_files": True,
            },
        )
        assert plan["posts"] == 4
        assert svc.call("profile_new", {"name": "x", "template": "starter"})["name"] == "x"
    finally:
        svc.close()


def test_the_commands_need_no_built_in_site(root, tmp_path, capsys):
    assert main(["db", "status", "--root", str(root)]) == 0
    assert "testbooru" in capsys.readouterr().out
    assert main(["query", "--root", str(root), "--require", "river"]) == 0
    assert (
        main(
            [
                "get",
                "--root",
                str(root),
                "--require",
                "river",
                "--out",
                str(tmp_path / "saved"),
                "--tag-files",
                "--dry-run",
            ]
        )
        == 0
    )
    assert main(["site", "testbooru"]) == 0


def test_with_no_site_at_all_it_starts_and_says_so(only, tmp_path, capsys):
    only()
    svc = Service({}, config_dir=tmp_path / "config")
    try:
        assert svc.call("info")["databases"] == []
        assert svc.call("sites") == [] and svc.call("live_sources") == []
    finally:
        svc.close()
    write_testbooru(tmp_path / "ws" / "samples")
    with pytest.raises(Exception, match="no sites are registered"):
        build_database(tmp_path / "ws")
    main(["db", "build", "--root", str(tmp_path / "ws")])
    assert "Traceback" not in capsys.readouterr().err
