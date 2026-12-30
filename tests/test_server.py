"""The web app's server: the security rules, the routes, and the websocket.

The server can read and write the user's files, so the rules that keep other pages out
are checked here as behaviour: a foreign Host (DNS rebinding), a missing or wrong token,
a foreign Origin, and paths that try to climb out of the folders it serves.
"""

from __future__ import annotations

import asyncio
import os
import json
import sys
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSCloseCode, WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from boorulab.db import build_database
from boorulab.extensions import load_extensions
from boorulab.gui.server import CSP, SERVICE, create_app
from boorulab.service import Service

from . import fixtures

TOKEN = "test-token"


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("srv")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


def run(root, tmp_path, scenario, *, extensions=(), origins=()):
    """Serve the app on a loopback port and run ``scenario(client)`` against it."""

    async def main():
        service = Service(
            {"main": root}, config_dir=tmp_path / "config", extensions=list(extensions)
        )
        app = create_app(service, token=TOKEN, origins=origins)
        async with TestClient(TestServer(app, host="127.0.0.1")) as client:
            try:
                return await scenario(client)
            finally:
                service.close()

    return asyncio.run(main())


def call(client, name, payload=None, **headers):
    return client.post(
        f"/api/op/{name}", json=payload or {}, headers={"X-BooruLab-Token": TOKEN, **headers}
    )


def test_the_page_carries_the_token_and_a_strict_policy(root, tmp_path):
    async def scenario(client):
        response = await client.get("/")
        text = await response.text()
        assert response.status == 200
        assert f'content="{TOKEN}"' in text and "{{TOKEN}}" not in text
        assert response.headers["Content-Security-Policy"] == CSP.format(frames="'none'")
        assert "script-src 'self'" in CSP and "unsafe" not in CSP
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    run(root, tmp_path, scenario)


def test_operations_need_the_token(root, tmp_path):
    async def scenario(client):
        ok = await call(client, "count", {"query": {"require": "cat"}})
        assert ok.status == 200 and (await ok.json())["count"] >= 1
        assert ok.headers["Cache-Control"] == "no-store"
        missing = await client.post("/api/op/count", json={})
        assert missing.status == 403
        wrong = await client.post("/api/op/count", json={}, headers={"X-BooruLab-Token": "x"})
        assert wrong.status == 403

    run(root, tmp_path, scenario)


def test_a_foreign_host_is_refused_even_for_the_page(root, tmp_path):
    async def scenario(client):
        port = client.server.port
        rebound = await client.get("/", headers={"Host": f"attacker.example:{port}"})
        assert rebound.status == 403
        other_port = await client.get("/", headers={"Host": f"127.0.0.1:{port + 1}"})
        assert other_port.status == 403
        local = await client.get("/", headers={"Host": f"localhost:{port}"})
        assert local.status == 200

    run(root, tmp_path, scenario)


def test_refusals_and_not_found_carry_the_security_headers_too(root, tmp_path):
    """The headers are set as each response is sent, so the guard's own refusals and a
    404 raised by a handler -- neither of which returns through the middleware -- have
    them as well as a page does."""

    async def scenario(client):
        port = client.server.port
        answers = [
            await client.post("/api/op/count", json={}),  # no token
            await client.get("/", headers={"Host": f"attacker.example:{port}"}),
            await client.get("/static/..%2f..%2fserver.py"),
            await client.get("/thumb/main/not-an-md5"),
            await client.get("/no/such/route"),
        ]
        assert [a.status for a in answers] == [403, 403, 404, 404, 404]
        for answer in answers:
            assert answer.headers["Content-Security-Policy"] == CSP.format(frames="'none'")
            assert answer.headers["X-Content-Type-Options"] == "nosniff"
            assert answer.headers["Cross-Origin-Opener-Policy"] == "same-origin"
            assert answer.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert answers[0].headers["Cache-Control"] == "no-store"

    run(root, tmp_path, scenario)


def test_a_foreign_origin_is_refused_unless_allowed(root, tmp_path):
    async def scenario(client):
        foreign = await call(client, "info", Origin="https://attacker.example")
        assert foreign.status == 403
        same = await call(client, "info", Origin=f"http://127.0.0.1:{client.server.port}")
        assert same.status == 200
        allowed = await call(client, "info", Origin="http://127.0.0.1:8188")
        assert allowed.status == 200

    run(root, tmp_path, scenario, origins=["http://127.0.0.1:8188"])


def test_a_program_with_the_token_lets_a_local_page_in(root, tmp_path):
    """ComfyUI's node pack: its page may then call the app and frame it. A page cannot
    ask, and only pages on this computer can be let in."""
    comfy = "http://127.0.0.1:8188"

    async def scenario(client):
        before = await call(client, "info", Origin=comfy)
        assert before.status == 403
        headers = {"X-BooruLab-Token": TOKEN}
        by_page = await client.post(
            "/api/allow-origin", json={"origin": comfy}, headers={**headers, "Origin": comfy}
        )
        assert by_page.status == 403
        no_token = await client.post("/api/allow-origin", json={"origin": comfy})
        assert no_token.status == 403
        remote = await client.post(
            "/api/allow-origin", json={"origin": "https://attacker.example"}, headers=headers
        )
        assert remote.status == 400
        ok = await client.post("/api/allow-origin", json={"origin": comfy}, headers=headers)
        assert ok.status == 200 and comfy in (await ok.json())["origins"]
        after = await call(client, "info", Origin=comfy)
        assert after.status == 200
        page = await client.get("/")
        assert f"frame-ancestors {comfy};" in page.headers["Content-Security-Policy"]
        # Nor may a page stop the server: only the program that started it.
        stop = await client.post("/api/shutdown", headers={**headers, "Origin": comfy})
        assert stop.status == 403

    run(root, tmp_path, scenario)


def test_the_runtime_file_says_where_and_goes_with_the_server(root, tmp_path):
    from boorulab.gui.runtime import read_runtime, remove_runtime, write_runtime

    config = tmp_path / "config"
    write_runtime(config, 8999, "secret")
    data = read_runtime(config, 8999)
    assert data["url"] == "http://127.0.0.1:8999/" and data["token"] == "secret"
    assert data["pid"] == os.getpid()
    remove_runtime(config, 8999)
    assert read_runtime(config, 8999) is None


def test_an_idle_server_stops_and_a_busy_one_does_not(root, tmp_path):
    from boorulab.gui.server import HUB, _until_idle

    async def main():
        service = Service({"main": root}, config_dir=tmp_path / "config")
        app = create_app(service, token=TOKEN)
        try:
            async with TestClient(TestServer(app, host="127.0.0.1")):
                app[HUB].queues.add(object())  # a page connected
                waiting = asyncio.ensure_future(_until_idle(app, service, 0.5))
                await asyncio.sleep(1.5)
                assert not waiting.done()
                app[HUB].queues.clear()
                await asyncio.wait_for(waiting, 5)
        finally:
            service.close()

    asyncio.run(main())


def test_errors_keep_their_status_and_field_path(root, tmp_path):
    async def scenario(client):
        bad = await call(client, "count", {"query": {"min_score": "lots"}})
        assert bad.status == 400
        assert (await bad.json())["errors"][0]["field_path"] == ["min_score"]
        unknown = await call(client, "nope")
        assert unknown.status == 404
        not_json = await client.post(
            "/api/op/info",
            data=b"{oops",
            headers={"X-BooruLab-Token": TOKEN, "Content-Type": "application/json"},
        )
        assert not_json.status == 400

    run(root, tmp_path, scenario)


def test_a_superseded_scan_is_dropped_before_it_runs(root, tmp_path):
    async def scenario(client):
        # The server numbers a channel's requests as they arrive, and the newest wins. Three
        # sent at once on three connections can arrive in any order (Windows' runners showed
        # it), so the first two go first, and the third once they are in.
        channel = {"X-BooruLab-Channel": "count"}
        first = asyncio.ensure_future(
            call(client, "count", {"query": {"require": "cat"}}, **channel)
        )
        second = asyncio.ensure_future(
            call(client, "count", {"query": {"require": "dog"}}, **channel)
        )
        await asyncio.sleep(0.3)
        third = await call(client, "count", {"query": {"require": "solo"}}, **channel)
        statuses = [r.status for r in await asyncio.gather(first, second)] + [third.status]
        assert statuses[-1] == 200
        assert set(statuses) <= {200, 409}

    run(root, tmp_path, scenario)


def test_each_app_makes_its_own_token(tmp_path):
    """Without one given, a token of at least 128 bits, new for every app."""
    from boorulab.gui.server import TOKEN as KEY

    service = Service(config_dir=tmp_path / "config")
    try:
        tokens = {create_app(service)[KEY] for _ in range(3)}
    finally:
        service.close()
    assert len(tokens) == 3 and all(len(t) >= 32 for t in tokens)


def test_the_app_listens_on_loopback_only(tmp_path, monkeypatch):
    """run_app binds 127.0.0.1, never every interface: the network cannot reach it."""
    from aiohttp import web

    from boorulab.gui import server

    bound = []

    class Site:
        def __init__(self, runner, host, port):
            bound.append((host, port))

        async def start(self):
            raise OSError("taken")  # stop here: the bind was asked for, nothing serves

    monkeypatch.setattr(web, "TCPSite", Site)
    service = Service(config_dir=tmp_path / "config")
    try:
        with pytest.raises(SystemExit, match="port 8999"):
            server.run_app(service, port=8999, open_browser=False)
    finally:
        service.close()
    assert bound == [("127.0.0.1", 8999)]


def test_files_outside_the_served_folders_are_unreachable(root, tmp_path):
    async def scenario(client):
        assert (await client.get("/static/js/main.js")).status == 200
        assert (
            (await client.get("/static/js/main.js"))
            .headers["Content-Type"]
            .startswith("text/javascript")
        )
        for path in (
            "/static/../server.py",
            "/static/..%2f..%2fservice%2fops.py",
            "/user-themes/..%2f..%2fsettings.json",
            "/ext/nobody/index.js",
            "/thumb/main/not-an-md5",
        ):
            assert (await client.get(path)).status in (403, 404), path

    run(root, tmp_path, scenario)


@pytest.mark.parametrize(
    "name",
    [
        r"\\192.0.2.7\share\x.css",
        "//192.0.2.7/share/x.css",
        r"fonts\..\\192.0.2.7\share\x.css",
        r"\\?\UNC\192.0.2.7\share\x.css",
        "C:/elsewhere/x.css",
        "C:x.css",
        "/elsewhere/x.css",
        "../x.css",
        "fonts/../../x.css",
        r"..\x.css",
        "./x.css",
        "fonts//x.css",
        "x.css:hidden.css",
        "x.txt\0.css",
        "",
    ],
)
def test_a_name_that_leaves_the_folder_is_refused_before_the_disk_is_asked(
    tmp_path, monkeypatch, name
):
    """On Windows a name can be another machine's: only looking it up would call that machine,
    and could sign in to it. Any web page open beside the app can ask for a name."""
    from boorulab.gui import server

    (tmp_path / "fonts").mkdir()
    (tmp_path / "x.css").write_text("body {}", encoding="utf-8")
    assert server._file_under(tmp_path, "x.css", {".css"}).name == "x.css"
    monkeypatch.setattr(server, "_NOT_IN_A_NAME", frozenset("\\:\0"))  # as on Windows
    asked = []

    def noted(self, *args, **kwargs):
        asked.append(self)
        return self

    monkeypatch.setattr(Path, "resolve", noted)
    monkeypatch.setattr(Path, "is_file", noted)
    with pytest.raises(web.HTTPNotFound):
        server._file_under(tmp_path, name, {".css"})
    assert asked == []


@pytest.mark.skipif(os.name == "nt", reason="Windows allows no such file name")
def test_a_theme_named_with_a_colon_is_served_where_files_can_be(tmp_path):
    from boorulab.gui import server

    for name in ("Dark: blue.css", "back\\slash.css"):
        (tmp_path / name).write_text("body {}", encoding="utf-8")
        assert server._file_under(tmp_path, name, {".css"}).name == name


def test_a_theme_is_served_whatever_its_file_is_named(root, tmp_path):
    names = ["50% grey #2.css", "a+b & c.css", "\u6d77.css"]
    names += [] if os.name == "nt" else ["Dark: blue.css", "back\\slash.css", "what?.css"]
    (tmp_path / "config" / "themes").mkdir(parents=True)
    for name in names:
        (tmp_path / "config" / "themes" / name).write_text("body {}", encoding="utf-8")

    async def scenario(client):
        listed = [t for t in client.server.app[SERVICE].themes() if t["source"] != "built-in"]
        assert sorted(t["name"] for t in listed) == sorted(f"user-{Path(n).stem}" for n in names)
        for theme in listed:
            # As a browser asks: what follows a # or a ? is no part of the path.
            assert not set(theme["href"]) & set("#?\\ "), theme["href"]
            answer = await client.get(URL(theme["href"], encoded=True))
            assert answer.status == 200 and await answer.text() == "body {}", theme["href"]

    run(root, tmp_path, scenario)


def test_a_users_theme_can_bring_its_fonts_and_pictures(root, tmp_path):
    themes = tmp_path / "config" / "themes"
    (themes / "fonts").mkdir(parents=True)
    (themes / "paper.css").write_text(
        '@font-face { src: url("fonts/face.woff2"); }', encoding="utf-8"
    )
    (themes / "fonts" / "face.woff2").write_bytes(b"wOF2 stand-in")
    (themes / "grain.PNG").write_bytes(b"\x89PNG stand-in")
    (themes / "notes.txt").write_text("not a theme's file", encoding="utf-8")

    async def scenario(client):
        assert (await client.get("/user-themes/paper.css")).status == 200
        assert (await client.get("/user-themes/fonts/face.woff2")).status == 200
        assert (await client.get("/user-themes/grain.PNG")).status == 200
        for path in (
            "/user-themes/notes.txt",
            "/user-themes/fonts/../../settings.json",
            "/user-themes/fonts%2f..%2f..%2fsettings.json",
        ):
            assert (await client.get(path)).status in (403, 404), path

    run(root, tmp_path, scenario)


def test_job_messages_reach_the_websocket(root, tmp_path):
    async def scenario(client):
        refused = await client.get("/api/events")
        assert refused.status == 403
        socket = await client.ws_connect(f"/api/events?token={TOKEN}")
        service = client.server.app[__import__("boorulab.gui.server", fromlist=["SERVICE"]).SERVICE]
        service.jobs.start("demo", "A demonstration", lambda reporter, cancel: {"ok": True})
        states = []
        while "done" not in states:
            message = json.loads((await asyncio.wait_for(socket.receive(), 5)).data)
            if message["type"] == "job":
                states.append(message["job"]["state"])
        await socket.close()
        assert states[-1] == "done"

    run(root, tmp_path, scenario)


def test_stopping_the_server_doesnt_wait_for_an_open_page(root, tmp_path):
    """Ctrl+C with the app's tab open: the page's socket is told the server is going
    and closed, so stopping takes a moment, not the minute a server gives an open
    connection (a second Ctrl+C in that minute printed a traceback)."""

    async def main():
        service = Service({"main": root}, config_dir=tmp_path / "config", extensions=[])
        runner = web.AppRunner(create_app(service, token=TOKEN), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        try:
            async with ClientSession() as session:
                url = f"http://127.0.0.1:{port}/api/events?token={TOKEN}"
                first, second = await session.ws_connect(url), await session.ws_connect(url)
                started = time.monotonic()
                await asyncio.wait_for(runner.cleanup(), 10)
                took = time.monotonic() - started
                for socket in (first, second):
                    message = await socket.receive(timeout=2)
                    assert message.type == WSMsgType.CLOSE
                    assert message.data == WSCloseCode.GOING_AWAY
                return took
        finally:
            service.close()

    assert asyncio.run(main()) < 2


def test_stopping_the_server_doesnt_wait_for_the_calls_still_running(root, tmp_path, monkeypatch):
    """Ctrl+C while a search runs and more wait behind it: the calls get a moment to
    answer, then the server stops. It waited for every one of them, up to a minute."""
    import threading

    from boorulab.gui import server

    monkeypatch.setattr(server, "STOP_WAIT", 0.5, raising=False)
    release = threading.Event()

    async def main():
        service = Service({"main": root}, config_dir=tmp_path / "config", extensions=[])
        answer = service.call

        def slow(name, payload):
            if name == "count":
                release.wait(8)  # a scan of a large database
            return answer(name, payload)

        monkeypatch.setattr(service, "call", slow)
        runner = getattr(server, "app_runner", lambda app: web.AppRunner(app, access_log=None))(
            create_app(service, token=TOKEN)
        )
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        try:
            async with ClientSession() as session:
                calls = [
                    asyncio.ensure_future(
                        session.post(
                            f"http://127.0.0.1:{port}/api/op/count",
                            json={},
                            headers={"X-BooruLab-Token": TOKEN},
                        )
                    )
                    for _ in range(3)
                ]
                await asyncio.sleep(0.3)  # one is running, two wait their turn
                started = time.monotonic()
                await asyncio.wait_for(runner.cleanup(), 12)
                took = time.monotonic() - started
                for sent in calls:
                    sent.cancel()
                await asyncio.gather(*calls, return_exceptions=True)
                return took
        finally:
            release.set()
            service.close()

    assert asyncio.run(main()) < 3


def test_stopping_the_server_closes_a_dialog_still_open(root, tmp_path, monkeypatch):
    """Ctrl+C with a folder dialog open (perhaps behind other windows): the dialog is
    closed as the stop begins, so its call answers "no folder" at once, and the stop
    doesn't wait out the time the server gives calls still running."""
    from boorulab.gui.server import app_runner
    from boorulab.service import pick

    late = "import sys, time; time.sleep(60); sys.stdout.write('C:/late')"
    monkeypatch.setattr(pick, "_dialogs", lambda title, kind: [[sys.executable, "-c", late]])

    async def main():
        service = Service({"main": root}, config_dir=tmp_path / "config", extensions=[])
        runner = app_runner(create_app(service, token=TOKEN))
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        try:
            async with ClientSession() as session:
                call = asyncio.ensure_future(
                    session.post(
                        f"http://127.0.0.1:{port}/api/op/pick_folder",
                        json={"title": "test"},
                        headers={"X-BooruLab-Token": TOKEN},
                    )
                )
                deadline = time.monotonic() + 15
                while pick._Open.process is None and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
                assert pick._Open.process is not None, "the stand-in dialog did not start"
                started = time.monotonic()
                await asyncio.wait_for(runner.cleanup(), 12)
                took = time.monotonic() - started
                answer = await asyncio.wait_for(call, 5)
                return took, answer.status, await answer.json()
        finally:
            service.close()

    took, status, body = asyncio.run(main())
    assert (status, body) == (200, {"path": None})
    assert took < 1.5  # not the server's wait for calls still running (STOP_WAIT, 3 s)


@pytest.mark.skipif(os.name == "nt", reason="SIGINT and SIGTERM as signals are Linux's and macOS's")
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM"])
def test_a_signal_stops_the_app_and_takes_its_file_with_it(root, tmp_path, name):
    """Started in the background by a script, the app has SIGINT ignored, and Python
    keeps it so: ``kill -INT`` did nothing, twice in 75 seconds. SIGTERM stopped it
    abruptly, leaving its runtime file. Both now stop it as being asked to does."""
    import signal
    import socket
    import subprocess
    import sys

    from boorulab.gui.runtime import read_runtime

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = tmp_path / "config"
    env = {**os.environ, "BOORULAB_CONFIG_DIR": str(config)}
    command = [sys.executable, "-m", "boorulab", "app", "--no-browser", "--port", str(port)]
    app = subprocess.Popen(  # noqa: S603 -- this Python, running BooruLab
        [*command, "--db", f"main={root}"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # As a non-interactive shell starts a job with &.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),  # noqa: PLW1509 -- before exec, nothing else runs
    )
    try:
        deadline = time.monotonic() + 60
        while read_runtime(config, port) is None and app.poll() is None:
            assert time.monotonic() < deadline, "the app did not start"
            time.sleep(0.2)
        app.send_signal(getattr(signal, name))
        out, _ = app.communicate(timeout=15)
    finally:
        if app.poll() is None:
            app.kill()
            app.communicate()
    assert app.returncode == 0, out.decode(errors="replace")
    assert b"BooruLab stopped" in out
    assert read_runtime(config, port) is None


def test_ctrl_c_where_it_is_no_signal_says_the_app_stopped(root, tmp_path, monkeypatch):
    """On Windows Ctrl+C reaches the app as KeyboardInterrupt, not as a signal its loop
    hears: it ends with the same last line Linux and macOS print."""
    from boorulab.gui import server

    def interrupted(coroutine):
        coroutine.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(server.asyncio, "run", interrupted)
    said: list[str] = []
    service = Service({"main": root}, config_dir=tmp_path / "config")
    server.run_app(service, port=0, open_browser=False, announce=said.append)
    assert said == ["BooruLab stopped: asked to"]


def test_an_extensions_web_folder_is_served(root, tmp_path):
    folder = tmp_path / "exts"
    (folder / "hello" / "web").mkdir(parents=True)
    (folder / "hello" / "__init__.py").write_text(
        'BOORULAB_EXTENSION = {"name": "Hello"}\n', encoding="utf-8"
    )
    (folder / "hello" / "web" / "index.js").write_text(
        "export default { setup(app) {} };\n", encoding="utf-8"
    )
    exts = load_extensions(directory=folder, entry_points=False)

    async def scenario(client):
        info = await (await call(client, "info")).json()
        hello = next(e for e in info["extensions"] if e["id"] == "hello")
        assert hello["web"] is True
        served = await client.get("/ext/hello/index.js")
        assert served.status == 200 and "setup" in await served.text()
        assert (await client.get("/ext/hello/../__init__.py")).status == 404

    run(root, tmp_path, scenario, extensions=exts)


def test_a_server_stops_with_the_process_that_started_it():
    """ComfyUI's window closed: its server notices the process gone and stops."""
    import subprocess
    import sys

    from boorulab.gui.runtime import process_alive
    from boorulab.gui.server import _until_gone

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    assert process_alive(child.pid)
    asyncio.run(asyncio.wait_for(_until_gone(child.pid, every=0.1), 15))
    child.wait()
    assert not process_alive(child.pid)


def test_another_sites_page_cannot_make_the_app_fetch_a_thumbnail(root, tmp_path, monkeypatch):
    """A thumbnail not in the cache is fetched from the site: the one thing a plain GET
    makes the app do. A browser says where a request comes from (Sec-Fetch-Site); one
    made by another site's page is refused before anything is fetched. The app's own
    page, an address typed in, and a program (which sends no such header) are served."""
    md5 = "0123456789abcdef0123456789abcdef"
    asked = []
    monkeypatch.setattr(Service, "fetch_thumbnails", lambda self, db, md5s: asked.append(md5s))

    async def scenario(client):
        for site in ("cross-site", "same-site"):
            refused = await client.get(f"/thumb/main/{md5}", headers={"Sec-Fetch-Site": site})
            assert refused.status == 403, site
            assert refused.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert asked == []
        for headers in ({"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}, {}):
            asked.clear()
            served = await client.get(f"/thumb/main/{md5}", headers=headers)
            assert served.status == 404  # the stand-in fetched nothing
            assert asked == [[md5]], headers
        # Nothing else a page can GET is refused this way: only a thumbnail is fetched.
        page = await client.get("/", headers={"Sec-Fetch-Site": "cross-site"})
        assert page.status == 200

    run(root, tmp_path, scenario)


def test_a_thumbnail_already_here_is_shown_while_others_are_fetched(root, tmp_path, monkeypatch):
    """A site that wants a rest holds its fetch up for as long. The thumbnails in the cache
    waited behind it, this database's and every other's."""
    import threading

    here, wanted = "0" * 32, "1" * 32
    fetching, rested = threading.Event(), threading.Event()
    at_once = []

    def slow(self, db, md5s):
        at_once.append(md5s)
        fetching.set()
        rested.wait(20)
        at_once.pop()

    monkeypatch.setattr(Service, "fetch_thumbnails", slow)
    folder = tmp_path / "thumbs"
    (folder / here[:2]).mkdir(parents=True)
    (folder / here[:2] / f"{here}.webp").write_bytes(b"thumb")
    monkeypatch.setattr(Service, "thumbnail_folder", lambda self, db: folder)

    async def scenario(client):
        first = asyncio.ensure_future(client.get(f"/thumb/main/{wanted}"))
        try:
            await asyncio.get_running_loop().run_in_executor(None, fetching.wait, 10)
            second = asyncio.ensure_future(client.get(f"/thumb/main/{'2' * 32}"))
            await asyncio.sleep(0.3)
            assert at_once == [[wanted]], "one fetch at a time"
            shown = await asyncio.wait_for(client.get(f"/thumb/main/{here}"), 5)
            assert shown.status == 200 and await shown.read() == b"thumb"
            assert not first.done()
        finally:
            rested.set()
        assert (await first).status == 404 and (await second).status == 404

    run(root, tmp_path, scenario)


def test_other_sites_can_neither_read_nor_open_the_app(root, tmp_path):
    """Cross-origin isolation on every answer -- the page, an operation's JSON, a static
    file -- so another site's page cannot embed a response or hold a window on the app."""

    async def scenario(client):
        for response in (
            await client.get("/"),
            await call(client, "info"),
            await client.get("/static/css/app.css"),
        ):
            assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
            assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"

    run(root, tmp_path, scenario)


def test_an_unexpected_error_answers_without_its_traceback(root, tmp_path, monkeypatch):
    from dataclasses import replace

    from boorulab.operations import OPERATIONS

    def broken(service, args):
        raise RuntimeError("something inside went wrong")

    info = OPERATIONS.get("info")
    monkeypatch.setitem(OPERATIONS._items[None], "info", replace(info, run=broken))

    async def scenario(client):
        response = await call(client, "info")
        body = await response.text()
        assert response.status == 500
        assert json.loads(body)["type"] == "RuntimeError"
        assert "Traceback" not in body and 'File "' not in body and ".py" not in body

    run(root, tmp_path, scenario)
