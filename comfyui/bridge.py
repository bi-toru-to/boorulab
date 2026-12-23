"""How the node pack reaches BooruLab: a server on this computer, found through the file
each running server keeps (``<config>/app/servers/<port>.json``: address and token) or
started on demand, and called over HTTP. Standard library only: ComfyUI's Python needs
nothing installed for it, and BooruLab's own memory stays outside ComfyUI's.

Where a server is started from, in order: the Python set in the settings; ``boorulab``
on the PATH (pipx or uv installs it there); ComfyUI's own Python, if BooruLab is
installed in it. A server started here stops when ComfyUI does, or once unused.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence
from http import HTTPStatus

log = logging.getLogger("boorulab")

#: Seconds to wait for the library's answer to a quick question.
_REPLY_SECONDS = 30

DEFAULT_PORT = 8621
#: Minutes a server started here waits unused before it stops.
IDLE_MINUTES = 30
STARTUP_SECONDS = 90


class BridgeError(Exception):
    """BooruLab could not be reached or refused a call; the message says what to do."""

    def __init__(self, message: str, field_path: list | None = None, *, gone: bool = False) -> None:
        super().__init__(message)
        self.field_path = field_path or []
        #: The server went away or no longer knows us (restarted, with a new token).
        self.gone = gone


def config_dir() -> Path:
    """BooruLab's configuration folder, as it finds it (``boorulab.credentials``)."""
    override = os.environ.get("BOORULAB_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "boorulab"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "boorulab"


@dataclass
class Settings:
    """The pack's settings: which Python runs BooruLab, a server to use instead, and when an idle
    one stops."""

    #: A Python with BooruLab installed, to start the server with; "" to look for one.
    python: str = ""
    #: A server's address to use, such as http://127.0.0.1:8621/; "" to find or start one.
    url: str = ""
    idle_minutes: float = IDLE_MINUTES

    @classmethod
    def load(cls, path: Path | None) -> Settings:
        """The settings saved at ``path``, or the defaults where there are none, or where
        the file cannot be read (said in the log; the file is left as it is)."""
        data: dict[str, Any] = {}
        if path is not None and path.is_file():
            try:
                data = _read_settings(path)
            except (OSError, ValueError, BridgeError) as exc:
                log.warning("BooruLab: the pack's settings %s are not used: %s", path, exc)
                data = {}
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        settings = cls(**known)
        settings.python = os.environ.get("BOORULAB_PYTHON", settings.python)
        settings.url = os.environ.get("BOORULAB_URL", settings.url)
        return settings


#: The settings a person sets in ComfyUI's Settings dialog.
SETTINGS_KEYS = ("python", "url", "idle_minutes")
#: What a Python's file is called: python, python3.13, pythonw.exe, py.exe...
_PYTHON_NAME = re.compile(r"(python|py)[\d.]*w?(\.exe)?", re.IGNORECASE)


def check_python(path: str) -> None:
    """Refuse a "Python" that is not one: the pack starts it as a program."""
    if not _PYTHON_NAME.fullmatch(Path(path).name):
        raise BridgeError(
            f"{path} is not a Python interpreter (python, python3, python.exe...)",
            field_path=["python"],
        )


#: The settings file's format, kept as BooruLab keeps its own files' (``boorulab.formats``,
#: which the pack cannot import): one from before reads as 1, a newer one is refused.
SETTINGS_FORMAT = 1
FORMAT_KEY = "format_version"


def _read_settings(path: Path) -> dict[str, Any]:
    """The settings file's contents; ValueError when it is not a settings file, and
    BridgeError when a newer pack wrote it."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    found = data.get(FORMAT_KEY, 1)
    if not isinstance(found, int) or isinstance(found, bool) or found < 1:
        raise ValueError(f"{FORMAT_KEY} must be a whole number, not {found!r}")
    if found > SETTINGS_FORMAT:
        raise BridgeError(
            f"{path} was written by a newer BooruLab pack (format {found}; this "
            f"one reads up to {SETTINGS_FORMAT}): update the pack to change "
            "its settings",
            field_path=[FORMAT_KEY],
        )
    return data


def save_settings(path: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Merge ``changes`` into the settings file at ``path`` and return what it then holds.
    Written whole or not at all: a temporary file, then a rename. A file a newer pack wrote
    is refused, never overwritten; one that cannot be read is moved aside first."""
    current: dict[str, Any] = {}
    if path.is_file():
        try:
            current = _read_settings(path)
        except (OSError, ValueError) as exc:
            aside = path.with_name(f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}.bad")
            os.replace(path, aside)
            log.warning(
                "BooruLab: the pack's settings %s could not be read (%s); moved to "
                "%s, and new ones are saved",
                path,
                exc,
                aside,
            )
    defaults = Settings()
    merged = {k: current.get(k, getattr(defaults, k)) for k in SETTINGS_KEYS}
    merged.update({k: v for k, v in changes.items() if k in SETTINGS_KEYS})
    if merged["python"]:
        check_python(merged["python"])
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({FORMAT_KEY: SETTINGS_FORMAT, **merged}, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return merged


@dataclass
class Server:
    """A BooruLab server the pack talks to: where it is, its token, and whether the pack started it."""

    url: str
    token: str
    port: int
    started_here: bool = False


class Bridge:
    """One connection to BooruLab, shared by every node."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        origins: Sequence[str] = (),
        config: Path | None = None,
    ) -> None:
        self.settings = settings or Settings()
        #: ComfyUI's own page, let in to call the app and show it in the sidebar.
        self.origins = list(origins)
        self.config = config or config_dir()
        self._server: Server | None = None
        self._child: subprocess.Popen | None = None
        self._lock = threading.Lock()

    # -- finding or starting the server ------------------------------------------------

    def server(self) -> Server:
        """The server to talk to: the one in use if it still answers, else one found running or
        started."""
        with self._lock:
            if self._server is not None and self._alive(self._server):
                return self._server
            self._server = self._find() or self._start()
            for origin in self.origins:
                self._allow(self._server, origin)
            return self._server

    def _runtime(self, port: int) -> dict[str, Any] | None:
        try:
            path = self.config / "app" / "servers" / f"{port}.json"
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _find(self) -> Server | None:
        if self.settings.url:
            port = int(self.settings.url.rstrip("/").rpartition(":")[2] or DEFAULT_PORT)
            data = self._runtime(port)
            if data is None:
                raise BridgeError(
                    f"no BooruLab server is running at {self.settings.url}: "
                    "start it (boorulab app), or clear the address in the "
                    "settings to let ComfyUI start one"
                )
            return self._checked(data)
        folder = self.config / "app" / "servers"
        files = (
            sorted(folder.glob("*.json"), key=lambda p: p.stem != str(DEFAULT_PORT))
            if folder.is_dir()
            else []
        )
        for path in files:
            try:
                found = self._checked(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, BridgeError):  # stale, or another server's: the next
                continue
            if found is not None:
                return found
        return None

    def _checked(self, data: dict[str, Any]) -> Server | None:
        if int(data.get("format_version", 1)) > 1:
            raise BridgeError("a newer BooruLab's server")  # not one this pack speaks to
        server = Server(
            url=data["url"].rstrip("/") + "/", token=data["token"], port=int(data["port"])
        )
        return server if self._alive(server) else None

    def _alive(self, server: Server) -> bool:
        try:
            self._post(server, "api/op/jobs", {}, timeout=5)
            return True
        except (BridgeError, OSError):
            return False

    def command(self) -> list[str]:
        """How a server is started: the Python in the settings, ``boorulab`` on the PATH,
        or ComfyUI's own Python if BooruLab is installed in it."""
        if self.settings.python:
            check_python(self.settings.python)
            if not Path(self.settings.python).is_file():
                raise BridgeError(
                    f"the Python in BooruLab's settings is not there: {self.settings.python}"
                )
            if not _has_library(self.settings.python, self.config):
                raise BridgeError(
                    f"BooruLab is not installed in {self.settings.python}: "
                    "install it there, or set another Python in the settings"
                )
            return [self.settings.python, "-m", "boorulab"]
        found = shutil.which("boorulab")
        if found:
            return [found]
        if _has_library(sys.executable, self.config):
            return [sys.executable, "-m", "boorulab"]
        raise BridgeError(
            "BooruLab is not installed: install it as its README says "
            "(https://github.com/bi-toru-to/boorulab#install), or set the Python that has it "
            "in BooruLab's settings"
        )

    def _start(self) -> Server:
        port = _free_port(DEFAULT_PORT)
        # It stops when unused, and with ComfyUI however ComfyUI ends (its window closed
        # included, when nothing here gets to run).
        args = [
            *self.command(),
            "app",
            "--no-browser",
            "--port",
            str(port),
            "--idle-stop",
            f"{self.settings.idle_minutes:g}",
            "--stop-with",
            str(os.getpid()),
        ]
        for origin in self.origins:
            args += ["--allow-origin", origin]
        log = self.config / "app" / "comfyui-server.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        started = time.time()
        with open(log, "ab") as out:
            # In BooruLab's own folder: it opens the databases it remembers, never
            # whatever ComfyUI's working folder holds.
            self._child = subprocess.Popen(  # noqa: S603 -- a Python check_python accepted, or boorulab on PATH
                args,
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=flags,
                cwd=self.config,
            )
        atexit.register(self.stop)
        deadline = started + STARTUP_SECONDS
        while time.time() < deadline:
            if self._child.poll() is not None:
                raise BridgeError(f"BooruLab stopped as it started; its log is {log}")
            data = self._runtime(port)
            if data and data.get("started", 0) >= started - 1:
                server = self._checked(data)
                if server is not None:
                    server.started_here = True
                    return server
            time.sleep(0.25)
        self.stop()
        raise BridgeError(f"BooruLab did not start within {STARTUP_SECONDS} s; its log is {log}")

    def stop(self) -> None:
        """Stop the server this bridge started, if it did: asked first, so it tidies
        up (its runtime file, its jobs), then ended if it does not."""
        child, self._child = self._child, None
        if child is None or child.poll() is not None:
            return
        server = self._server
        if server is not None and server.started_here:
            try:
                self._post(server, "api/shutdown", {}, timeout=5)
                child.wait(15)
                return
            except (BridgeError, OSError, subprocess.TimeoutExpired):
                pass  # it did not stop when asked: it is ended below
        child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()

    def _allow(self, server: Server, origin: str) -> None:
        try:
            self._post(server, "api/allow-origin", {"origin": origin}, timeout=10)
        except BridgeError:
            pass  # an older server: the sidebar will say it cannot be shown

    # -- calling it --------------------------------------------------------------------

    def _post(self, server: Server, path: str, payload: dict[str, Any], *, timeout: float) -> Any:
        if not server.url.startswith(("http://", "https://")):
            # A server's address comes from its file or the settings: never file: or ftp:.
            raise BridgeError(
                f"{server.url} is not a web address (http:// or https://)", field_path=["url"]
            )
        request = urllib.request.Request(  # noqa: S310 -- http(s) only, checked above
            server.url + path,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-BooruLab-Token": server.token},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 -- as above
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            with exc:  # it holds the response open
                try:
                    error = json.loads(exc.read().decode("utf-8"))
                except ValueError:
                    error = {"message": f"HTTP {exc.code}"}
            raise BridgeError(
                error.get("message") or f"HTTP {exc.code}",
                error.get("field_path"),
                gone=exc.code == HTTPStatus.FORBIDDEN,
            ) from None
        except urllib.error.URLError as exc:
            raise BridgeError(
                f"BooruLab did not answer at {server.url}: {exc.reason}", gone=True
            ) from None

    def call(self, name: str, args: dict[str, Any] | None = None, *, timeout: float = 600) -> Any:
        """Run one of BooruLab's operations; a job operation returns its job."""
        server = self.server()
        try:
            return self._post(server, f"api/op/{name}", args or {}, timeout=timeout)
        except BridgeError as exc:
            if not exc.gone:
                raise
            with self._lock:
                self._server = None  # gone or restarted since: find or start it again
            return self._post(self.server(), f"api/op/{name}", args or {}, timeout=timeout)

    def run_job(
        self,
        name: str,
        args: dict[str, Any],
        *,
        progress: Callable[[int, int], None] | None = None,
        check: Callable[[], None] | None = None,
    ) -> Any:
        """Start a job and wait for its result, reporting its progress. ``check`` raises
        when ComfyUI is interrupted; the job is cancelled, and the error goes on."""
        job = self.call(name, args)
        while True:
            if check is not None:
                try:
                    check()
                except BaseException:
                    self.call("job_cancel", {"id": job["id"]}, timeout=_REPLY_SECONDS)
                    raise
            job = self.call("job", {"id": job["id"]}, timeout=_REPLY_SECONDS)
            step = job.get("progress") or {}
            if progress is not None and step.get("total"):
                progress(int(step.get("done", 0)), int(step["total"]))
            if job["state"] == "done":
                return job["result"]
            if job["state"] in ("failed", "cancelled"):
                error = job.get("error") or {}
                raise BridgeError(error.get("message") or f"the job was {job['state']}")
            time.sleep(0.25)


#: Run by a Python to say whether BooruLab itself is installed in it: found, not
#: imported, and not a folder of another name that happens to be called boorulab.
_FIND = (
    "import importlib.util as u, pathlib as p, sys; s = u.find_spec('boorulab'); "
    "sys.exit(0 if s and any((p.Path(x) / 'service').is_dir() for x in "
    "(s.submodule_search_locations or [])) else 1)"
)


def _has_library(python: str, folder: Path) -> bool:
    """Asked in a process of its own, run where the server would run: what this
    process can import (ComfyUI adds folders to its path) says nothing of that."""
    folder.mkdir(parents=True, exist_ok=True)
    try:
        return (
            subprocess.run(  # noqa: S603 -- a Python check_python accepted, or boorulab on PATH
                [python, "-c", _FIND],
                cwd=folder,
                timeout=60,
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def _free_port(first: int) -> int:
    for port in range(first, first + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:  # taken: the next port
                continue
    raise BridgeError(f"no free port from {first} to {first + 49}")


class _Shared:
    """The one bridge every node uses, and what it is built from. Nodes run on ComfyUI's
    worker threads while routes answer on its loop, so one lock guards both."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.settings: Path | None = None
        self.origins: list[str] = []
        self.bridge: Bridge | None = None


_STATE = _Shared()


def configure(settings_path: Path | None, origins: list[str]) -> None:
    """Where the settings are kept, and ComfyUI's own page addresses; the next
    :func:`shared` call builds the bridge from them."""
    with _STATE.lock:
        _STATE.settings, _STATE.origins, _STATE.bridge = settings_path, list(origins), None


def shared() -> Bridge:
    """The one bridge every node uses."""
    with _STATE.lock:
        if _STATE.bridge is None:
            _STATE.bridge = Bridge(Settings.load(_STATE.settings), origins=_STATE.origins)
        return _STATE.bridge
