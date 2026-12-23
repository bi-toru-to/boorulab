"""Live search: a site searched page by page through its API, as on the site itself,
with nothing written -- run for real against the loopback stand-in for the three sites.

What matters: pages continue from the cursor each one returns, newest first or oldest
first, with no depth limit; what the site cannot filter is checked on each page; the
service offers a site as a live source the Workbench searches like a database; and
two clients of one site share its pace.
"""

from __future__ import annotations

import os
import time

import pytest

from boorulab import Query
from boorulab.api.live import live_page
from boorulab.credentials import Credentials
from boorulab.service import Service, ServiceError
from boorulab.sites import DANBOORU, E621, GELBOORU

from .fake_api import (
    ApiServer,
    FakeApi,
    local_site,
    make_posts,
    web_request_by_offset,
    web_site,
)

FAST = {"backoff_base": 0.01, "backoff_max": 0.05}


@pytest.fixture
def server():
    with ApiServer(FakeApi()) as api:
        api.posts = make_posts(450)
        yield api


@pytest.fixture(autouse=True)
def private_config(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)
    import boorulab.credentials as credentials

    monkeypatch.setattr(credentials, "_keyring", lambda: None)


def sites(api):
    return {
        "e621": local_site(E621, api.base),
        "danbooru": local_site(DANBOORU, api.base + "/d"),
        "gelbooru": local_site(GELBOORU, api.base + "/g"),
    }


def creds(api, name):
    return Credentials(str(api.user_id) if name == "gelbooru" else api.login, api.api_key)


@pytest.mark.parametrize("name", ["e621", "danbooru", "gelbooru"])
def test_pages_continue_from_the_cursor_either_way(server, name):
    site = sites(server)[name]
    first = live_page(site, size=60, credentials=creds(server, name), client_options=FAST)
    assert first.posts["id"].to_list() == list(range(1449, 1389, -1))
    second = live_page(
        site, size=60, cursor=first.cursor, credentials=creds(server, name), client_options=FAST
    )
    assert second.posts["id"][0] == 1389
    oldest = live_page(
        site, order="oldest", size=60, credentials=creds(server, name), client_options=FAST
    )
    assert oldest.posts["id"].to_list() == list(range(1000, 1060))
    then = live_page(
        site,
        order="oldest",
        size=60,
        cursor=oldest.cursor,
        credentials=creds(server, name),
        client_options=FAST,
    )
    assert then.posts["id"][0] == 1060


def test_the_last_page_says_there_is_no_more(server):
    site = sites(server)["e621"]
    page = live_page(site, order="oldest", cursor=1440, size=60, client_options=FAST)
    assert page.posts["id"].to_list() == list(range(1441, 1450))
    assert page.cursor is None


def test_what_the_site_is_not_asked_is_checked_on_each_page(server):
    site = sites(server)["danbooru"]
    query = Query(require="forest", min_tags=4)  # min_tags is checked here
    page = live_page(
        site, query, size=20, credentials=creds(server, "danbooru"), client_options=FAST
    )
    assert page.posts.height == 20
    assert all("forest" in tags and len(tags) >= 4 for tags in page.posts["tags"].to_list())
    assert "min_tags" in page.plan.checked_here and page.plan.search.startswith("forest")


@pytest.fixture
def testbooru(server):
    from boorulab.sites import SITES, register_site

    register_site(
        local_site(E621, server.base).replace(name="testbooru", title="Testbooru"), replace=True
    )
    yield
    SITES.discard("testbooru")


def test_the_service_searches_a_site_live(server, testbooru, tmp_path):
    svc = Service(config_dir=tmp_path / "config")
    try:
        assert "live:testbooru" in {s["name"] for s in svc.call("info")["live"]}
        parsed = svc.call("parse", {"db": "live:testbooru", "text": "forest order:id_asc"})
        page = svc.call("live_page", {"db": "live:testbooru", "query": parsed["query"], "size": 10})
        assert page["order"] == "oldest" and page["posts"][0]["id"] == 1000
        assert page["posts"][0]["thumbnail"].startswith("http")
        post = svc.call("post", {"db": "live:testbooru", "id": page["posts"][0]["id"]})
        assert post["live"] and any("forest" in group["tags"] for group in post["tags"])
        # The posts list their tags without categories: the site's tags route says them.
        by = svc.call("parse", {"db": "live:testbooru", "text": "painter_a"})["query"]
        painted = svc.call("live_page", {"db": "live:testbooru", "query": by, "size": 1})
        painted = painted["posts"][0]["id"]
        groups = {
            g["category"]: g["tags"]
            for g in svc.call("post", {"db": "live:testbooru", "id": painted})["tags"]
        }
        assert "painter_a" in groups["artist"] and "painter_a" not in groups.get("general", [])
        asked = len(server.requests)
        svc.call("post", {"db": "live:testbooru", "id": painted})
        assert len(server.requests) == asked  # asked once, then kept
        assert svc.call("catalog", {"db": "live:testbooru"})["total"] is None
        with pytest.raises(ServiceError, match="live search"):
            svc.call("count", {"db": "live:testbooru", "query": {}})
        scored = svc.call("parse", {"db": "live:testbooru", "text": "forest order:score"})
        notes = svc.call(
            "live_page", {"db": "live:testbooru", "query": scored["query"], "size": 5}
        )["notes"]
        assert any("needs a database" in n for n in notes)
        assert svc.thumbnail_folder("live:testbooru") == (
            tmp_path / "config" / "cache" / "thumbnails" / "testbooru"
        )
    finally:
        svc.close()


def test_a_live_post_no_search_showed_is_asked_of_the_site(server, testbooru, tmp_path):
    """A post id a user pasted into a chat was refused "no longer at hand: search again",
    and a post that does not exist got the same words (the MCP check of 2026-12-15)."""
    from boorulab.service.agent import ToolError, run_tool

    svc = Service(config_dir=tmp_path / "config")
    try:
        asked = len(server.requests)
        post = run_tool(svc, "get_post", {"db": "live:testbooru", "id": 1234})
        assert post["id"] == 1234 and post["tags"]["artist"]
        # One page of one post, from just above it (the tags route says the categories).
        pages = [r for r in server.requests[asked:] if r[1] == "/posts.json"]
        assert [(p[2]["limit"], p[2]["page"]) for p in pages] == [("1", "b1235")]
        asked = len(server.requests)
        assert run_tool(svc, "get_post", {"db": "live:testbooru", "id": 1234}) == post
        assert len(server.requests) == asked  # kept, as a search's posts are
        for missing in (999, 5000):  # below the oldest, above the newest
            with pytest.raises(
                ToolError, match=f"Testbooru shows no post {missing}: there is none"
            ):
                run_tool(svc, "get_post", {"db": "live:testbooru", "id": missing})
    finally:
        svc.close()


def test_a_live_post_is_asked_after_the_accounts_term_limit(server, tmp_path, monkeypatch):
    """With a key, a process's first request to a site asks the account's term limit:
    a lookup allowed one request then had none left for the post, and said the real
    Danbooru post 12767907 was not there (found trying the fix on the site)."""
    from boorulab.service.agent import run_tool
    from boorulab.sites import SITES, register_site

    register_site(
        local_site(DANBOORU, server.base + "/d").replace(name="keyedbooru", title="Keyedbooru"),
        replace=True,
    )
    monkeypatch.setenv("BOORULAB_KEYEDBOORU_LOGIN", server.login)
    monkeypatch.setenv("BOORULAB_KEYEDBOORU_API_KEY", server.api_key)
    svc = Service(config_dir=tmp_path / "config")
    try:
        assert run_tool(svc, "get_post", {"db": "live:keyedbooru", "id": 1234})["id"] == 1234
        assert any(r[1] == "/d/profile.json" for r in server.requests)
    finally:
        svc.close()
        SITES.discard("keyedbooru")


def test_keeping_a_live_search_fetches_it_in_its_order(server, testbooru, tmp_path):
    svc = Service(config_dir=tmp_path / "config")
    try:
        parsed = svc.call("parse", {"db": "live:testbooru", "text": "forest"})
        job = svc.call(
            "database_fetch",
            {
                "site": "testbooru",
                "path": str(tmp_path / "kept"),
                "query": parsed["query"],
                "order": "oldest",
                "limit": 5,
                "tag_counts": "local",
            },
        )
        for _ in range(400):
            done = svc.jobs.get(job["id"])
            if done.state not in ("queued", "running"):
                break
            time.sleep(0.02)
        assert done.state == "done", done.error
        ids = svc.call("page", {"db": "testbooru", "query": {"sort_by": "id_asc"}})["posts"]
        assert [p["id"] for p in ids][:2] == [1000, 1004]  # forest: posts 0 and 4 of each six
    finally:
        svc.close()


def test_clients_of_one_site_share_its_pace(server):
    import asyncio

    from boorulab.api.client import ApiClient

    site = sites(server)["e621"]  # 10 requests a second

    async def two():
        async with ApiClient(site) as a, ApiClient(site) as b:
            await a.items(site.api.posts, {"limit": 1})
            started = time.monotonic()
            await b.items(site.api.posts, {"limit": 1})
            return time.monotonic() - started, b.waited

    elapsed, waited = asyncio.run(two())
    assert waited > 0.05 and elapsed >= 0.05


def test_live_thumbnails_come_through_the_local_cache(server, tmp_path):
    """For a site whose thumbnails a page may not show itself (Gelbooru), the app
    fetches them into its cache, from the posts the live search showed."""
    from boorulab.sites import SITES, register_site

    from .fake_cdn import CdnServer, FakeCdn

    cdn = FakeCdn()
    for post in server.posts[-3:]:
        cdn.add(f"{post['md5']}.webp", f"thumb-{post['id']}".encode())
    with CdnServer(cdn) as live:
        site = local_site(E621, server.base)
        register_site(
            site.replace(
                name="cdnbooru",
                cdn=site.cdn.model_copy(update={"base_url": live.base_url}).model_dump(),
            ),
            replace=True,
        )
        svc = Service(config_dir=tmp_path / "config")
        try:
            page = svc.call("live_page", {"db": "live:cdnbooru", "query": {}, "size": 3})
            md5s = [p["md5"] for p in page["posts"]]
            svc.fetch_thumbnails("live:cdnbooru", md5s)
            folder = svc.thumbnail_folder("live:cdnbooru")
            assert (
                folder / md5s[0][:2] / f"{md5s[0]}.webp"
            ).read_bytes() == f"thumb-{page['posts'][0]['id']}".encode()
        finally:
            svc.close()
            SITES.discard("cdnbooru")


@pytest.fixture
def own_order(server):
    """The stand-in's web booru, paged by an offset its answers give, in an order that is
    not its ids': a site that lists its posts in an order of its own."""
    from boorulab.sites import SITES, register_site
    from boorulab.sites.api import Paging

    paging = Paging(kind="cursor", param="offset", next="next", more="more")
    register_site(web_site(server.base, web_request_by_offset, paging), replace=True)
    yield "live:webbooru"
    SITES.discard("webbooru")


def _live(svc: Service, db: str, text: str = "", size: int = 10) -> dict:
    parsed = svc.call("parse", {"db": db, "text": text})
    return svc.call("live_page", {"db": db, "query": parsed["query"], "size": size})


def test_a_post_of_a_site_in_its_own_order_is_not_asked_for_by_its_number(
    server, own_order, tmp_path
):
    """Its post's number plus one was sent as the site's own cursor, an offset: another
    post came back, and a post that is there was "none" (the check of 2026-12-17)."""
    from boorulab.service.agent import ToolError, run_tool

    svc = Service(config_dir=tmp_path / "config")
    try:
        page = _live(svc, own_order)
        shown = page["posts"][3]["id"]
        assert svc.call("post", {"db": own_order, "id": shown})["id"] == shown
        unseen = max(p["id"] for p in server.posts)
        assert unseen not in {p["id"] for p in page["posts"]}
        asked = len(server.requests)
        with pytest.raises(
            ToolError, match=f"order of its own, so post {unseen} can't be asked of it"
        ):
            run_tool(svc, "get_post", {"db": own_order, "id": unseen})
        assert len(server.requests) == asked  # nothing sent that would answer wrongly
    finally:
        svc.close()


@pytest.fixture
def term_alone(server, monkeypatch):
    """A site paged by an ``id:`` search term whose profile names no term that orders
    its list oldest first: it can be listed newest first only."""
    from boorulab.sites import SITES, register_site

    site = sites(server)["gelbooru"].replace(name="termbooru", title="Termbooru")
    api = site.api.model_dump()
    api["posts"]["paging"]["ascending"] = ""
    register_site(site.replace(api=api), replace=True)
    monkeypatch.setenv("BOORULAB_TERMBOORU_LOGIN", str(server.user_id))
    monkeypatch.setenv("BOORULAB_TERMBOORU_API_KEY", server.api_key)
    yield "live:termbooru"
    SITES.discard("termbooru")


def test_a_live_search_of_a_site_with_no_oldest_first_says_so(server, term_alone, tmp_path):
    """order:id_asc on such a site ended in the refusal of oldest first. It is a search
    like any other whose order the site can't keep: shown newest first, with the reason."""
    svc = Service(config_dir=tmp_path / "config")
    try:
        plain = _live(svc, term_alone)
        assert plain["order"] == "newest" and plain["notes"] == []
        assert _live(svc, term_alone, "order:id_desc")["notes"] == []
        for text, sort in (("order:id_asc", "id_asc"), ("order:date_asc", "date_asc")):
            page = _live(svc, term_alone, text)
            ids = [p["id"] for p in page["posts"]]
            assert page["order"] == "newest" and ids == sorted(ids, reverse=True)
            assert page["notes"] == [
                f"order:{sort} needs a database: Termbooru can't list its posts oldest "
                "first, so these come newest first. Keep them to sort them so."
            ]
            assert f"sort_by {sort}" in page["plan"]["later"]
        # The chat tools' search of the site says the same.
        found = svc.call("select", {"db": term_alone, "text": "order:id_asc", "limit": 5})
        assert any("can't list its posts oldest first" in n for n in found["notes"])
        # Oldest first asked for outright is still refused: there is no such page to give.
        query = svc.call("parse", {"db": term_alone, "text": ""})["query"]
        with pytest.raises(ServiceError, match="oldest first"):
            svc.call("live_page", {"db": term_alone, "query": query, "order": "oldest"})
    finally:
        svc.close()


def test_a_fetch_oldest_first_is_refused_before_its_job_starts(server, term_alone, tmp_path):
    """The job started, and failed at the fetch's own refusal."""
    svc = Service(config_dir=tmp_path / "config")
    try:
        args = {"site": "termbooru", "path": str(tmp_path / "f"), "order": "oldest"}
        with pytest.raises(ServiceError, match="oldest first"):
            svc.call("database_fetch", args)
        assert not svc.call("jobs") and not (tmp_path / "f").exists()
    finally:
        svc.close()


def test_a_live_search_of_a_site_in_its_own_order_keeps_no_order(server, own_order, tmp_path):
    """order:id_desc was said to be kept and order:score to come newest first, and the
    app said "newest first" of every page: the site lists in its own order."""
    svc = Service(config_dir=tmp_path / "config")
    try:
        plain = _live(svc, own_order)
        ids = [p["id"] for p in plain["posts"]]
        assert plain["order"] == "site" and plain["notes"] == []
        assert ids != sorted(ids, reverse=True)  # neither newest nor oldest first
        for text, sort in (
            ("order:id_desc", "id_desc"),
            ("order:score", "score_desc"),
            ("order:id_asc", "id_asc"),  # said, not refused: no direction was asked
        ):
            page = _live(svc, own_order, text)
            assert page["order"] == "site"
            assert page["notes"] == [
                f"order:{sort} needs a database: Web booru lists its posts in an order of "
                "its own. Keep them to sort them so."
            ]
            assert f"sort_by {sort}" in page["plan"]["later"]
        # The chat tools' search of the site says the same.
        found = svc.call("select", {"db": own_order, "text": "order:score", "limit": 5})
        assert any("Web booru lists its posts in an order of its own" in n for n in found["notes"])
    finally:
        svc.close()
