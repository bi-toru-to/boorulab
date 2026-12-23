"""How other programs on this computer find a running app server -- ComfyUI's node pack:
one small file per server, ``<config>/app/servers/<port>.json``, with its address, its
process and its token. Written once the server listens, removed when it stops. It sits
in the user's own configuration folder, as the API keys' file does: whoever can read it
can already run anything as the user.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .. import formats
from ..errors import NewerFormatError
from ..paths import atomic_write

#: The server file's format (see :mod:`boorulab.formats`).
RUNTIME_FORMAT = 1

__all__ = ["servers_dir", "write_runtime", "remove_runtime", "read_runtime", "process_alive"]


def servers_dir(config_dir: Path) -> Path:
    return Path(config_dir) / "app" / "servers"


def write_runtime(config_dir: Path, port: int, token: str) -> Path:
    """Say where this process's server listens, and with which token."""
    from .. import __version__

    folder = servers_dir(config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{port}.json"
    data = {
        formats.KEY: RUNTIME_FORMAT,
        "url": f"http://127.0.0.1:{port}/",
        "port": port,
        "pid": os.getpid(),
        "token": token,
        "version": __version__,
        "started": time.time(),
    }
    # Owner-only from the start: it holds the token that lets a program in.
    with atomic_write(path, "w", permissions=0o600, encoding="utf-8") as handle:
        handle.write(json.dumps(data))
    return path


def read_runtime(config_dir: Path, port: int) -> dict[str, Any] | None:
    path = servers_dir(config_dir) / f"{port}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        formats.check(data, RUNTIME_FORMAT, path)
    except NewerFormatError:
        return None  # a newer BooruLab's server: not one this can speak to
    return data


def process_alive(pid: int) -> bool:
    """Whether process ``pid`` is still running. (On Windows ``os.kill(pid, 0)`` would
    end it, so it is asked through the process's handle.)"""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE, QUERY
        if not handle:
            return kernel32.GetLastError() == 5  # access denied: it exists
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: running
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # One that has ended but not yet been reaped by its parent (a zombie) still answers
    # kill(pid, 0); Linux says which it is in /proc, macOS and the BSDs through ps.
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as stat:
            state = stat.read().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        state = _ps_state(pid)
    return not state.startswith("Z")


def _ps_state(pid: int) -> str:
    """Process ``pid``'s state letters from ps, where there is no /proc; "" if ps can't say
    (then kill(pid, 0) stands as the answer)."""
    try:
        done = subprocess.run(  # noqa: S603 -- the system's ps, by fixed name, with a number
            ["ps", "-o", "stat=", "-p", str(int(pid))],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()


def remove_runtime(config_dir: Path, port: int) -> None:
    """Remove this process's file -- never another's that took the port since."""
    data = read_runtime(config_dir, port)
    if data is not None and data.get("pid") == os.getpid():
        try:
            (servers_dir(config_dir) / f"{port}.json").unlink()
        except OSError:  # already gone
            pass
