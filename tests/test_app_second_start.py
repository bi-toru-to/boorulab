"""Starting the app again while it runs -- start.bat double-clicked twice -- opens the one
running instead of failing on its port."""

from __future__ import annotations

import http.server
import os
import threading

import pytest

from boorulab.gui.runtime import write_runtime


class Page(http.server.BaseHTTPRequestHandler):
    body = b"<title>BooruLab</title>"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.body)


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], tmp_path / "config"
    server.shutdown()


def test_a_second_start_opens_the_running_app(served, monkeypatch, capsys):
    from boorulab.__main__ import main

    port, config = served
    write_runtime(config, port, "token")  # this process stands in for the running app
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert main(["app", "--port", str(port)]) == 0
    assert "already running" in capsys.readouterr().out
    assert opened == [f"http://127.0.0.1:{port}/"]


def test_only_a_live_booru_lab_counts_as_running(served, monkeypatch):
    from boorulab.cli_app import _running_app

    port, config = served
    assert _running_app(port) is None  # no record
    write_runtime(config, port, "token")
    assert _running_app(port) == f"http://127.0.0.1:{port}/"
    monkeypatch.setattr(Page, "body", b"<title>Something else</title>")
    assert _running_app(port) is None  # the port is another program's
    monkeypatch.setattr("boorulab.gui.runtime.process_alive", lambda pid: pid != os.getpid())
    monkeypatch.setattr(Page, "body", b"<title>BooruLab</title>")
    assert _running_app(port) is None  # its process ended: a stale record
