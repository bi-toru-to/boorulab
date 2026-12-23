"""The ComfyUI node pack's bridge (``comfyui/bridge.py``), driven for real: it starts a
BooruLab server, finds it again through its runtime file, calls it, and stops it. The
bridge is loaded on its own -- the pack's ``__init__`` needs ComfyUI.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load_bridge():
    spec = importlib.util.spec_from_file_location(
        "boorulab_comfy_bridge", ROOT / "comfyui" / "bridge.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bridge = load_bridge()


def test_settings_come_from_the_file_and_the_environment(tmp_path, monkeypatch):
    path = tmp_path / "boorulab.json"
    path.write_text('{"python": "C:/py/python.exe", "idle_minutes": 5, "unknown": 1}')
    monkeypatch.delenv("BOORULAB_PYTHON", raising=False)
    monkeypatch.delenv("BOORULAB_URL", raising=False)
    settings = bridge.Settings.load(path)
    assert settings.python == "C:/py/python.exe" and settings.idle_minutes == 5
    monkeypatch.setenv("BOORULAB_URL", "http://127.0.0.1:9000/")
    assert bridge.Settings.load(path).url == "http://127.0.0.1:9000/"
    assert bridge.Settings.load(tmp_path / "none.json").python == ""


def test_a_missing_python_or_server_is_said_plainly(tmp_path):
    missing = bridge.Bridge(bridge.Settings(python=str(tmp_path / "python.exe")), config=tmp_path)
    with pytest.raises(bridge.BridgeError, match="not there"):
        missing.command()
    # The pack starts what the setting names, so it must be a Python.
    other = bridge.Bridge(bridge.Settings(python=str(tmp_path / "nope.exe")), config=tmp_path)
    with pytest.raises(bridge.BridgeError, match="not a Python interpreter"):
        other.command()
    attach = bridge.Bridge(bridge.Settings(url="http://127.0.0.1:8999/"), config=tmp_path)
    with pytest.raises(bridge.BridgeError, match="no BooruLab server is running"):
        attach.server()


def test_it_starts_a_server_finds_it_again_and_stops_it(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(config))
    origin = "http://127.0.0.1:8188"
    first = bridge.Bridge(
        bridge.Settings(python=sys.executable, idle_minutes=5), origins=[origin], config=config
    )
    try:
        server = first.server()
        assert server.started_here and server.token
        assert first.call("databases")["databases"] == []
        # Another ComfyUI process (or a restart) finds it through the runtime file.
        second = bridge.Bridge(config=config)
        assert second.server().url == server.url
        assert second.call("live_sources")
        # BooruLab's errors arrive as they were: the message and the field.
        with pytest.raises(bridge.BridgeError, match="no database named 'nothing'") as caught:
            second.call("select", {"db": "nothing"})
        assert caught.value.field_path == ["db"]
    finally:
        first.stop()
    assert not (config / "app" / "servers" / f"{server.port}.json").exists()


def test_the_library_is_looked_for_where_the_server_would_run(tmp_path):
    """Asked in a process of its own: a folder that only happens to be called boorulab
    (ComfyUI puts such folders on its path) is not the library."""
    assert bridge._has_library(sys.executable, tmp_path / "config")
    impostor = tmp_path / "impostor"
    (impostor / "boorulab").mkdir(parents=True)
    (impostor / "boorulab" / "__init__.py").write_text("")
    assert not bridge._has_library(sys.executable, impostor)
    lacking = bridge.Bridge(bridge.Settings(python=sys.executable), config=impostor)
    with pytest.raises(bridge.BridgeError, match="not installed in"):
        lacking.command()


def test_the_settings_file_says_its_format(tmp_path, monkeypatch, caplog):
    import json

    monkeypatch.delenv("BOORULAB_PYTHON", raising=False)
    path = tmp_path / "boorulab.json"
    bridge.save_settings(path, {"idle_minutes": 7})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved[bridge.FORMAT_KEY] == 1 and saved["idle_minutes"] == 7

    # One from before formats were kept reads as format 1.
    path.write_text('{"idle_minutes": 9}', encoding="utf-8")
    assert bridge.Settings.load(path).idle_minutes == 9

    # A newer pack's: not misread, and never overwritten.
    newer = '{"format_version": 99, "idle_minutes": 3}'
    path.write_text(newer, encoding="utf-8")
    with caplog.at_level("WARNING", logger="boorulab"):
        assert bridge.Settings.load(path).idle_minutes == bridge.IDLE_MINUTES
    assert "newer BooruLab pack" in caplog.text
    with pytest.raises(bridge.BridgeError, match="newer BooruLab pack"):
        bridge.save_settings(path, {"idle_minutes": 4})
    assert path.read_text(encoding="utf-8") == newer

    # A damaged one is moved aside before new settings are saved.
    path.write_text('{"idle_min', encoding="utf-8")
    bridge.save_settings(path, {"idle_minutes": 4})
    assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("boorulab.json.*.bad")] == [
        '{"idle_min'
    ]
    assert bridge.Settings.load(path).idle_minutes == 4


def test_only_a_web_address_is_called(tmp_path):
    shared = bridge.Bridge(bridge.Settings(), config=tmp_path)
    server = bridge.Server(url="file:///etc/passwd/", token="t", port=0)
    with pytest.raises(bridge.BridgeError, match="not a web address"):
        shared._post(server, "api/call", {}, timeout=1)
