"""The ComfyUI pack's routes, served from stub ComfyUI modules: settings that name a program
change only from this computer and only to a Python, and a search field's suggestions
leave the choice of database to BooruLab."""

from __future__ import annotations

import asyncio
import json
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from .comfy_stubs import load_pack, route


def serve(routes, scenario):
    async def main():
        app = web.Application()
        app.add_routes(routes)
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            return await scenario(client)

    return asyncio.run(main())


def test_settings_change_only_from_this_computer_and_only_to_a_python(tmp_path, monkeypatch):
    pack, routes = load_pack(tmp_path, monkeypatch)
    python = tmp_path / "python.exe"
    python.write_text("")

    async def scenario(client):
        ok = await client.post(
            "/boorulab/settings", json={"python": str(python), "idle_minutes": 5}
        )
        assert ok.status == 200, await ok.text()
        not_python = await client.post(
            "/boorulab/settings", json={"python": str(tmp_path / "evil.bat")}
        )
        assert not_python.status == 400
        assert "not a Python" in (await not_python.json())["message"]
        other_page = await client.post(
            "/boorulab/settings",
            json={"python": str(python)},
            headers={"Origin": "http://example.test"},
        )
        assert other_page.status == 403

    serve(routes, scenario)
    saved = json.loads((tmp_path / "boorulab.json").read_text(encoding="utf-8"))
    assert saved["python"] == str(python) and saved["idle_minutes"] == 5
    assert not list(tmp_path.glob("*.tmp"))

    # From another computer: refused before the body is read, whatever it says.
    transport = mock.Mock()
    transport.get_extra_info.side_effect = lambda key, default=None: (
        ("192.168.1.9", 50000) if key == "peername" else default
    )
    request = make_mocked_request("POST", "/boorulab/settings", transport=transport)
    answer = asyncio.run(route(routes, "POST", "/boorulab/settings")(request))
    assert answer.status == 403


def test_suggestions_leave_the_database_to_boorulab(tmp_path, monkeypatch):
    pack, routes = load_pack(tmp_path, monkeypatch)
    asked = []

    class Bridge:
        def call(self, name, payload=None, timeout=None):
            asked.append((name, payload))
            return [{"name": "forest"}]

    monkeypatch.setattr(pack.bridge, "shared", Bridge)

    async def scenario(client):
        by_site = await client.get("/boorulab/suggest", params={"q": "for", "site": "e621"})
        assert await by_site.json() == [{"name": "forest"}]
        await client.get("/boorulab/suggest", params={"q": "for", "db": "mine", "site": "e621"})
        empty = await client.get("/boorulab/suggest", params={"q": " "})
        assert await empty.json() == []

    serve(routes, scenario)
    assert [(p["db"], p["site"]) for _, p in asked] == [(None, "e621"), ("mine", None)]


def test_connecting_is_a_post_from_this_computer(tmp_path, monkeypatch):
    """Connecting lets a page frame the app and may start a server: never a GET, never
    from another computer, and only for a page on this one."""
    pack, routes = load_pack(tmp_path, monkeypatch)

    class Server:
        url, started_here = "http://127.0.0.1:8621/", False

    class Bridge:
        origins: list = []

        def server(self):
            return Server()

    shared = Bridge()
    monkeypatch.setattr(pack.bridge, "shared", lambda: shared)

    async def scenario(client):
        assert (await client.get("/boorulab/connect", params={"origin": "x"})).status == 405
        ok = await client.post("/boorulab/connect", json={"origin": "http://127.0.0.1:8188"})
        assert ok.status == 200 and (await ok.json())["url"] == Server.url
        away = await client.post("/boorulab/connect", json={"origin": "http://example.test"})
        assert away.status == 400

    serve(routes, scenario)
    assert shared.origins == ["http://127.0.0.1:8188"]
