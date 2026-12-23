"""Updating BooruLab (:mod:`boorulab.updates`): asking for the latest release, getting
the portable zip ready -- checked against the release's SHA256SUMS, unpacked only inside
its folder -- and update.bat putting it in place, or putting the old one back. A local
server stands in for GitHub; nothing here reaches the network."""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from boorulab import updates
from boorulab.errors import BooruLabError

WINDOWS = sys.platform == "win32"


def portable_zip(*, extra: dict[str, bytes] | None = None, top: str = "BooruLab") -> bytes:
    """A portable zip's shape, its Python a stand-in."""
    files = {
        "python/python.exe": b"new python",
        "python/Lib/site-packages/marker.txt": b"new",
        "start.bat": b"@echo new start\r\n",
        "update.bat": b"@echo new update\r\n",
        "LICENSE": b"licence",
        **(extra or {}),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, data in files.items():
            zipped.writestr(f"{top}/{name}" if not name.startswith("/") else name, data)
    return buffer.getvalue()


class Releases:
    """GitHub's latest-release page and its two files, served on 127.0.0.1."""

    def __init__(self) -> None:
        self.version = "9.9.9"
        self.zip = portable_zip()
        self.sums: str | None = None
        self.assets = True
        self.redirect: str | None = None
        #: The address whose answer breaks off once begun.
        self.breaks: str | None = None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def _handler(self):
        releases = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def do_GET(self):
                if self.path == releases.breaks:
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.write(b"not a chunk\r\n")
                    return
                if self.path == "/latest":
                    assets = (
                        [
                            {"name": updates.ASSET, "browser_download_url": f"{releases.base}/zip"},
                            {"name": updates.SUMS, "browser_download_url": f"{releases.base}/sums"},
                        ]
                        if releases.assets
                        else []
                    )
                    body = json.dumps(
                        {
                            "tag_name": f"v{releases.version}",
                            "html_url": f"{releases.base}/page",
                            "assets": assets,
                        }
                    ).encode()
                elif self.path == "/zip" and releases.redirect:
                    self.send_response(302)
                    self.send_header("Location", releases.redirect)
                    self.end_headers()
                    return
                elif self.path == "/zip":
                    body = releases.zip
                elif self.path == "/sums":
                    digest = hashlib.sha256(releases.zip).hexdigest()
                    body = (
                        releases.sums or f"{digest}  {updates.ASSET}\nabc  other.zip\n"
                    ).encode()
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def __enter__(self) -> Releases:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()


@pytest.fixture
def releases(monkeypatch):
    with Releases() as served:
        monkeypatch.setenv("BOORULAB_UPDATE_URL", f"{served.base}/latest")
        yield served


def portable(folder: Path) -> Path:
    """A portable folder, as the zip unpacks: its Python beside start.bat."""
    (folder / "python").mkdir(parents=True)
    (folder / "python" / "python.exe").write_bytes(b"old python")
    (folder / "start.bat").write_text("@echo old start\r\n", encoding="utf-8")
    (folder / "update.bat").write_text(updates.UPDATE_BAT, encoding="utf-8", newline="\r\n")
    return folder


@pytest.fixture
def root(tmp_path) -> Path:
    return portable(tmp_path / "BooruLab")


def test_the_portable_folder_is_known_by_its_python_beside_start_bat(root, tmp_path):
    assert updates.portable_root(str(root / "python" / "python.exe")) == root.resolve()
    assert updates.portable_root(str(tmp_path / "venv" / "Scripts" / "python.exe")) is None


def test_the_check_says_whether_the_latest_is_newer(releases, monkeypatch, root):
    monkeypatch.setattr(updates, "portable_root", lambda executable=None: root)
    found = updates.check()
    assert (found["current"], found["latest"], found["newer"]) == (
        updates.__version__,
        "9.9.9",
        True,
    )
    assert found["portable"] and found["can_update"] and found["staged"] is None
    releases.version = updates.__version__
    assert not updates.check()["newer"]
    monkeypatch.setattr(updates, "portable_root", lambda executable=None: None)
    releases.version = "9.9.9"
    other = updates.check()
    assert other["newer"] and not other["portable"] and not other["can_update"]


def test_stage_checks_the_zip_and_unpacks_it_beside_this_one(releases, root):
    seen = []
    got = updates.stage(root, progress=lambda done, total: seen.append((done, total)))
    new = root / ".update" / "new"
    assert got["version"] == "9.9.9" and updates.staged(root) == "9.9.9"
    assert (new / "python" / "python.exe").read_bytes() == b"new python"
    assert (new / "update.bat").is_file() and not (root / ".update" / updates.ASSET).exists()
    assert seen and seen[-1] == (len(releases.zip), len(releases.zip))
    # Nothing of the running copy changed.
    assert (root / "python" / "python.exe").read_bytes() == b"old python"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ("sums", "isn't the one the release lists"),
        ("unlisted", "doesn't list"),
        ("escape", "outside its folder"),
        ("two_tops", "isn't one folder"),
        ("no_python", "has no python/python.exe"),
        ("no_assets", "has no portable zip"),
    ],
)
def test_a_zip_that_cant_be_trusted_changes_nothing(releases, root, change, why):
    if change == "sums":
        releases.sums = f"{'0' * 64}  {updates.ASSET}\n"
    elif change == "unlisted":
        releases.sums = f"{'0' * 64}  something-else.zip\n"
    elif change == "escape":
        releases.zip = portable_zip(extra={"../evil.txt": b"x"})
    elif change == "two_tops":
        releases.zip = portable_zip(extra={"/Other/file.txt": b"x"})
    elif change == "no_python":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zipped:
            zipped.writestr("BooruLab/start.bat", b"x")
            zipped.writestr("BooruLab/update.bat", b"x")
        releases.zip = buffer.getvalue()
    else:
        releases.assets = False
    with pytest.raises(BooruLabError, match=why):
        updates.stage(root)
    assert not (root / ".update").exists()
    assert not (root.parent / "evil.txt").exists()


@pytest.mark.parametrize(
    "url",
    ["http://example.com/latest", "https://example.com/latest", "http://api.github.com/latest"],
)
def test_only_githubs_own_hosts_over_https_are_asked(monkeypatch, url):
    monkeypatch.setenv("BOORULAB_UPDATE_URL", url)
    with pytest.raises(BooruLabError, match="only GitHub's own addresses"):
        updates.latest_release()


@pytest.mark.parametrize("path", ["/latest", "/sums", "/zip"])
def test_an_answer_that_breaks_off_says_which_and_changes_nothing(releases, root, path):
    releases.breaks = path
    with pytest.raises(updates.UpdateError, match=f"couldn't reach http.*{path}: "):
        updates.stage(root)
    assert not (root / ".update").exists()


def test_a_redirect_elsewhere_is_refused(releases, root):
    releases.redirect = "https://example.com/zip"
    with pytest.raises(BooruLabError, match="only GitHub's own addresses"):
        updates.stage(root)
    assert not (root / ".update").exists()


def test_another_install_is_told_how_it_updates(releases, monkeypatch):
    monkeypatch.setattr(updates, "portable_root", lambda executable=None: None)
    with pytest.raises(BooruLabError, match="isn't the portable zip"):
        updates.stage()


# -- update.bat ---------------------------------------------------------------------------


def bat(root: Path, *flags: str, temp: Path | None = None) -> subprocess.CompletedProcess:
    # As Explorer starts a .bat: the whole command in one pair of quotes, so a path
    # holding & or ( is read as a path.
    return subprocess.run(
        f'cmd.exe /c ""{root / "update.bat"}" {" ".join(flags)}"',
        cwd=str(root),
        env={**os.environ, "TEMP": str(temp)} if temp else None,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )


def staged_python(root: Path, runs: bool) -> None:
    """An update waiting in ``root``: its python.exe one that runs (cmd.exe, which takes
    -c and ends at once) or one that fails (where.exe)."""
    new = root / ".update" / "new"
    (new / "python").mkdir(parents=True)
    stand_in = Path(r"C:\Windows\System32") / ("cmd.exe" if runs else "where.exe")
    shutil.copy(stand_in, new / "python" / "python.exe")
    (new / "start.bat").write_text("@echo new start\r\n", encoding="utf-8")
    (new / "update.bat").write_text(updates.UPDATE_BAT, encoding="utf-8", newline="\r\n")
    (new / "LICENSE").write_text("new licence", encoding="utf-8")
    (root / ".update" / "ready.json").write_text('{"version": "9.9.9"}', encoding="utf-8")


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_puts_the_new_version_in_place(root):
    (root / "settings-elsewhere.txt").write_text("kept", encoding="utf-8")
    staged_python(root, runs=True)
    done = bat(root, "--staged")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "up to date" in done.stdout
    assert (root / "python" / "python.exe").read_bytes()[:2] == b"MZ"  # the new one
    assert "new start" in (root / "start.bat").read_text(encoding="utf-8")
    assert (root / "LICENSE").read_text(encoding="utf-8") == "new licence"
    assert not (root / ".update").exists()
    assert (root / "settings-elsewhere.txt").read_text(encoding="utf-8") == "kept"


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_puts_the_old_one_back_when_the_new_one_wont_run(root):
    staged_python(root, runs=False)
    done = bat(root, "--staged")
    assert done.returncode == 1
    assert "putting the one you had back" in done.stdout
    assert (root / "python" / "python.exe").read_bytes() == b"old python"
    assert "old start" in (root / "start.bat").read_text(encoding="utf-8")


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_puts_the_old_licences_back_with_the_old_python(root):
    (root / "licenses").mkdir()
    (root / "licenses" / "old.txt").write_text("old", encoding="utf-8")
    staged_python(root, runs=False)
    (root / ".update" / "new" / "licenses").mkdir()
    (root / ".update" / "new" / "licenses" / "new.txt").write_text("new", encoding="utf-8")
    bat(root, "--staged")
    assert sorted(p.name for p in (root / "licenses").iterdir()) == ["old.txt"]


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
@pytest.mark.parametrize(
    "temp, folder",
    [
        ("Temp (1)", "BooruLab"),  # a second account's temporary folder
        ("Temp", "BooruLab (2)"),  # the zip unpacked a second time
        ("Tom & Co (x86)", "Boo & ru (x86)"),
    ],
)
@pytest.mark.parametrize("runs", [True, False])
def test_update_bat_works_where_a_path_holds_a_bracket(tmp_path, temp, folder, runs):
    """cmd reads ``%TEMP%`` and the folder's path into the line before it parses it, so
    a ``)`` in either ended a bracketed block early and the update stopped."""
    root = portable(tmp_path / folder)
    (tmp_path / temp).mkdir()
    staged_python(root, runs=runs)
    done = bat(root, "--staged", temp=tmp_path / temp)
    assert "unexpected" not in done.stdout + done.stderr, done.stdout + done.stderr
    assert not (tmp_path / temp / "boorulab-update.bat").exists()  # it removes its own copy
    if runs:
        assert done.returncode == 0, done.stdout + done.stderr
        assert (root / "python" / "python.exe").read_bytes()[:2] == b"MZ"
        assert "new start" in (root / "start.bat").read_text(encoding="utf-8")
        assert not (root / ".update").exists()
    else:
        assert done.returncode == 1, done.stdout + done.stderr
        assert (root / "python" / "python.exe").read_bytes() == b"old python"
        assert "old start" in (root / "start.bat").read_text(encoding="utf-8")


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_says_so_when_the_old_version_cant_be_put_back(root):
    """The new version fails, and something holds the old one: the folder is left
    without a working Python. That is said, with where the old version is and what to
    do -- not "Nothing else was changed"."""
    staged_python(root, runs=True)  # cmd.exe: it waits for a line, and is told to fail
    old = root / ".update" / "old" / "python" / "python.exe"
    running = subprocess.Popen(
        ["cmd.exe", "/c", str(root / "update.bat"), "--staged"],
        cwd=str(root),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        while not old.is_file():  # the old Python has been moved aside
            assert time.monotonic() < deadline and running.poll() is None
            time.sleep(0.05)
        with open(old, "rb"):  # held, as a virus scanner or an open window would
            out, _ = running.communicate("exit 1\n", timeout=120)
    finally:
        running.kill()
    assert running.returncode not in (0, 1), out
    assert "could not be put back" in out
    assert str(old.parent.parent) in out  # where the version you had is
    assert "Nothing else was changed" not in out
    assert old.read_bytes() == b"old python"  # and it is still there


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_takes_only_a_download_that_finished(root):
    staged_python(root, runs=True)
    (root / ".update" / "ready.json").unlink()  # unpacking stopped before the end
    done = bat(root, "--staged")
    assert "Nothing to update" in done.stdout
    assert (root / "python" / "python.exe").read_bytes() == b"old python"


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_update_bat_with_nothing_waiting_changes_nothing(root):
    done = bat(root, "--staged")
    assert "Nothing to update" in done.stdout
    assert (root / "python" / "python.exe").read_bytes() == b"old python"


# -- the app's operations and the command -------------------------------------------------


@pytest.fixture
def svc(tmp_path):
    from boorulab.service import Service

    service = Service({}, config_dir=tmp_path / "config")
    yield service
    service.close()


def test_the_app_checks_and_downloads_through_its_operations(releases, monkeypatch, root, svc):
    import time

    monkeypatch.setattr(updates, "portable_root", lambda executable=None: root)
    found = svc.call("update_check", {})
    assert (found["latest"], found["can_update"]) == ("9.9.9", True)
    job = svc.call("update_stage", {})
    for _ in range(500):
        state = svc.jobs.get(job["id"])
        if state.state not in ("queued", "running"):
            break
        time.sleep(0.02)
    assert state.state == "done", state.error
    assert svc.call("update_check", {})["staged"] == "9.9.9"


def test_restarting_to_update_is_refused_unless_it_can_be_done_safely(
    releases, monkeypatch, root, svc
):
    from boorulab.service import ServiceError

    monkeypatch.setattr(updates, "portable_root", lambda executable=None: root)
    with pytest.raises(ServiceError, match="no update is waiting"):
        svc.call("update_finish", {})
    updates.stage(root)
    # Not the app: nothing to stop, so nothing is started.
    with pytest.raises(ServiceError, match="only the app can restart itself"):
        svc.call("update_finish", {})
    started = []
    monkeypatch.setattr(updates, "finish", lambda folder, restart=True: started.append(folder))
    svc.stop_app = lambda: started.append("stopped")

    class Busy:
        state = "running"

    monkeypatch.setattr(svc.jobs, "list", lambda: [Busy()])
    with pytest.raises(ServiceError, match="let the running jobs finish"):
        svc.call("update_finish", {})
    assert started == []
    monkeypatch.setattr(svc.jobs, "list", lambda: [])
    assert svc.call("update_finish", {}) == {"restarting": True}
    assert started == [root, "stopped"]


@pytest.mark.skipif(not WINDOWS, reason="update.bat is the Windows portable zip's")
def test_the_restart_leaves_ctrl_c_working(monkeypatch, tmp_path):
    """Windows turns Ctrl+C off in a process started in a new process group, and in
    every process that one starts: update.bat's window, then the restarted app's, where
    Ctrl+C would not stop BooruLab. The window is its own without that."""
    (tmp_path / "update.bat").write_text("", encoding="utf-8")
    monkeypatch.setattr(updates, "staged", lambda root: "9.9.9")
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **how: started.append((args, how)))
    updates.finish(tmp_path)
    ((args, how),) = started
    assert args[1:4] == ["/c", "start", "BooruLab update"] and args[-2:] == [
        "--staged",
        "--restart",
    ]
    assert not how["creationflags"] & subprocess.CREATE_NEW_PROCESS_GROUP
    assert how["creationflags"] & subprocess.DETACHED_PROCESS  # outlives the app's console


def test_the_command_says_how_another_install_updates(releases, monkeypatch, capsys):
    from boorulab.__main__ import main

    monkeypatch.setattr(updates, "portable_root", lambda executable=None: None)
    assert main(["update"]) == 0
    said = capsys.readouterr().out
    assert "The latest: 9.9.9" in said and "pipx reinstall boorulab" in said
    releases.version = updates.__version__
    assert main(["update"]) == 0
    assert "You have the latest" in capsys.readouterr().out
