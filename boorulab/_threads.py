"""Honour the command line's ``--threads``, and set the app's allocator, before polars is
imported.

Polars fixes its thread pool when it is first imported, from ``POLARS_MAX_THREADS``. The
package's ``__init__`` imports polars, and Python imports a package before running its
``__main__`` -- so a check in ``__main__`` comes too late, and ``--threads`` silently did
nothing until this ran from ``__init__`` instead (measured: 16 threads either way).

It matters on a machine where cores outnumber spare gigabytes. Each worker holds its
own buffers, so a 16-core box can need three times the memory of four threads for the
same query, and a server that lives for hours pays that on every call.
"""

from __future__ import annotations

import os
import sys


def command_line(args: list[str]) -> list[str]:
    """``args`` without what may come before the command: the logging switches, which may
    come anywhere (``boorulab -v app``), and ``--no-extensions``: so ``boorulab -v app`` is
    the app, with its thread limit and allocator setting."""
    import contextlib
    import io

    from ._log_switches import take_log_flags

    try:
        with contextlib.redirect_stderr(io.StringIO()):
            _, rest = take_log_flags(args)
    except SystemExit:  # a switch without its value: the command says so, once, as it runs
        return args
    return [arg for arg in rest if arg != "--no-extensions"]


def thread_limit(args: list[str]) -> int | None:
    """The value of ``--threads N`` or ``--threads=N`` in ``args``, if positive."""
    for i, arg in enumerate(args):
        value = None
        if arg == "--threads" and i + 1 < len(args):
            value = args[i + 1]
        elif arg.startswith("--threads="):
            value = arg.split("=", 1)[1]
        if value is not None:
            try:
                count = int(value)
            except ValueError:
                return None
            return count if count > 0 else None
    return None


def started_as_command() -> bool:
    """Whether this process is the ``boorulab`` command, not a script importing it:
    ``python -m boorulab`` (argv[0] is ``-m`` while the package is located) or the
    installed ``boorulab`` launcher."""
    if not sys.argv:
        return False
    first = sys.argv[0]
    name = os.path.basename(first).lower()
    return (
        first == "-m"
        or name in ("boorulab", "boorulab.exe", "boorulab-script.py")
        or first.replace("\\", "/").endswith("boorulab/__main__.py")
    )


#: Threads for ``boorulab app`` when neither ``--threads`` nor ``POLARS_MAX_THREADS``
#: says: a server lives for hours and runs a search per keystroke pause, so it keeps to
#: what a few threads need (measured: 1.2 GB at 4 threads, 1.9 GB at 16, same searches).
APP_THREADS = 4

#: The commands that serve for hours, and keep to :data:`APP_THREADS` and
#: :data:`APP_ALLOCATOR` as the app does: the app, and the MCP server a chat app starts
#: (which ran a thread per core: 2.5 GB a process on e621's 6 million posts, measured
#: 2026-12-15).
SERVERS = ("app", "mcp")


#: For the :data:`SERVERS`, unless already set: mimalloc, polars' allocator on Windows and
#: macOS, hands back the memory a search freed at once. By default it waits for the thread
#: that freed it to ask for memory again, which polars' idle workers seldom do, so each
#: search piles on what the last ones freed: ten two-site searches in the app peak at
#: 2.1 GB with the wait, 1.3 GB without, 6% slower (docs/measured.md).
APP_ALLOCATOR = {"MIMALLOC_PURGE_DELAY": "0"}


def apply_app_allocator(args: list[str] | None = None) -> None:
    """For the :data:`SERVERS`, :data:`APP_ALLOCATOR`'s settings, where the environment
    has none of its own, if polars is not imported yet: its allocator reads them as it
    loads."""
    args = command_line(sys.argv[1:] if args is None else args)
    if args[:1] and args[0] in SERVERS and "polars" not in sys.modules:
        for name, value in APP_ALLOCATOR.items():
            os.environ.setdefault(name, value)


def app_setting(name: str) -> int | None:
    """One of the app's saved settings, read without importing anything heavy: the
    thread count must be known before polars is imported."""
    import json

    from ._config import config_dir
    from .text_input import ENCODING

    try:
        with open(config_dir() / "app" / "settings.json", encoding=ENCODING) as handle:
            return json.load(handle).get(name)
    except (OSError, ValueError, AttributeError):  # no settings yet, or not JSON: the default
        return None


def apply_thread_limit(args: list[str] | None = None) -> None:
    """Set ``POLARS_MAX_THREADS`` from ``--threads``, if polars is not imported yet. For
    the :data:`SERVERS` without it: the app's saved setting, else :data:`APP_THREADS`."""
    args = command_line(sys.argv[1:] if args is None else args)
    count = thread_limit(args)
    serves = bool(args[:1]) and args[0] in SERVERS
    if count is None and serves and not os.environ.get("POLARS_MAX_THREADS"):
        saved = app_setting("threads")
        count = (
            saved
            if isinstance(saved, int) and saved > 0
            else min(APP_THREADS, os.cpu_count() or APP_THREADS)
        )
    if count is not None and "polars" not in sys.modules:
        os.environ["POLARS_MAX_THREADS"] = str(count)
