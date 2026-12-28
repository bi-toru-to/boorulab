"""The system's own file dialog, for the app's "Browse…" buttons.

A browser's file picker gives a page a file's contents, never its path, and a linked
list needs the path. The app runs on the user's own computer, so the server asks the
system instead: tkinter's dialog, which ships with Python, run in a child process so
no window toolkit loads into the server; where tkinter is missing, the platform's own
tool (zenity or kdialog). On macOS it is the other way round, AppleScript's dialog and
then tkinter's: while the browser fills the screen, tkinter's opens on the desktop, in
another Space, where nobody sees it, and AppleScript's opens over the browser. A dialog
the person can't find -- opened behind other windows -- holds its request until
:data:`TIMEOUT`; :func:`close_dialog` closes it, as Cancel would, for the page's "Close
the dialog" and for the app stopping.
"""

from __future__ import annotations

import logging

import os
import shutil
import subprocess
import sys
import threading

from ..errors import ConfigError
from ..i18n import msg

log = logging.getLogger(__name__)

__all__ = ["close_dialog", "pick_file", "pick_folder"]

#: Runs in the child: a hidden root kept above other windows, so the dialog does not
#: open behind the browser. argv: the title, then "file" or "folder".
_TK = """\
import sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
if sys.argv[2] == "folder":
    path = filedialog.askdirectory(parent=root, title=sys.argv[1], mustexist=True)
else:
    path = filedialog.askopenfilename(parent=root, title=sys.argv[1],
                                      filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
sys.stdout.write(path or "")
"""

#: How long a dialog may stay open before it is closed unanswered.
TIMEOUT = 900

#: The dialog programs whose error means that no dialog opened. The others end in one when
#: the person cancels.
_CAN_FAIL_TO_OPEN = frozenset({sys.executable, "osascript"})

_ONE = threading.Lock()


class _Open:
    """The dialog open now (one at a time, :data:`_ONE`), and whether it was closed by
    :func:`close_dialog` rather than answered."""

    process: subprocess.Popen[bytes] | None = None
    closed = False


def _dialogs(title: str, kind: str) -> list[list[str]]:
    """The dialog programs to try, in order: the next only where one can't run."""
    tk = [sys.executable, "-I", "-c", _TK, title, kind]
    if sys.platform == "darwin":
        return [_applescript(title, kind), tk]
    return [tk, *_desktop_tools(title, kind)]


def _applescript(title: str, kind: str) -> list[str]:
    """macOS's own dialog. The title goes in as an argument, never into the script's text.
    Cancel answers nothing, so that an error is only ever a dialog that could not open."""
    script = [
        "on run argv",
        "try",
        f"return POSIX path of (choose {kind} with prompt (item 1 of argv))",
        "on error number -128",  # userCanceledErr
        'return ""',
        "end try",
        "end run",
    ]
    return ["osascript", *(part for line in script for part in ("-e", line)), title]


def _desktop_tools(title: str, kind: str) -> list[list[str]]:
    """Linux's desktops' own: zenity (GNOME) and kdialog (KDE), those installed."""
    if sys.platform == "win32":
        return []
    folder = kind == "folder"
    found = []
    if zenity := shutil.which("zenity"):
        found.append(
            [zenity, "--file-selection", f"--title={title}"] + (["--directory"] if folder else [])
        )
    if kdialog := shutil.which("kdialog"):
        found.append(
            [
                kdialog,
                "--title",
                title,
                "--getexistingdirectory" if folder else "--getopenfilename",
                os.path.expanduser("~"),
            ]
        )
    return found


def _run(command: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    flags = 0
    if sys.platform == "win32":  # a statement, which the type checker reads per platform
        flags = subprocess.CREATE_NO_WINDOW
    process = subprocess.Popen(  # noqa: S603 -- a fixed dialog program; only the title is passed
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=flags,
    )
    _Open.process = process
    try:
        out, err = process.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    finally:
        _Open.process = None
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def close_dialog() -> bool:
    """Close the dialog the app has open, as Cancel would: its request answers None at
    once. True if there was one."""
    process = _Open.process
    if process is None or process.poll() is not None:
        return False
    _Open.closed = True
    process.kill()
    return True


def _unanswered(kind: str) -> ConfigError:
    """A dialog left open too long is not a choice to cancel: it is said so."""
    log.warning("the %s dialog was closed after %d minutes without an answer", kind, TIMEOUT // 60)
    return ConfigError(
        msg(
            "the {kind} dialog had no answer for {minutes} minutes and was closed; open it again, or type the {kind}'s whole path",
            kind=kind,
            minutes=TIMEOUT // 60,
        )
    )


def pick_file(title: str = "Choose a file") -> str | None:
    """Show the system's open-file dialog and return the chosen file's whole path, or
    None if it was cancelled. One dialog at a time."""
    return _pick(title, "file")


def pick_folder(title: str = "Choose a folder") -> str | None:
    """The system's choose-a-folder dialog: the folder's whole path, or None."""
    return _pick(title, "folder")


def _pick(title: str, kind: str) -> str | None:
    if not _ONE.acquire(blocking=False):
        raise ConfigError(msg("a file dialog is already open; answer or close it first"))
    try:
        _Open.closed = False
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        for command in _dialogs(title, kind):
            try:
                done = _run(command, env)
            except FileNotFoundError:  # that dialog program is not installed: the next
                continue
            except subprocess.TimeoutExpired as error:
                raise _unanswered(kind) from error
            if _Open.closed:  # closed from the page, not failed: no other dialog instead
                return None
            path = done.stdout.decode("utf-8", "replace").strip()
            if done.returncode == 0:
                return os.path.normpath(path) if path else None
            if command[0] not in _CAN_FAIL_TO_OPEN:
                return None  # zenity and kdialog answer Cancel with an error too
            log.debug("%s showed no dialog: %s", command[0], done.stderr.decode("utf-8", "replace"))
        raise ConfigError(
            msg(
                "this computer offers no file dialog to the app; type the {kind}'s whole path instead",
                kind=kind,
            )
        )
    finally:
        _ONE.release()
