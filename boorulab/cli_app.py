"""``boorulab app``: start the local web app and open it in the browser."""

from __future__ import annotations

import argparse
import logging
import threading
import warnings
from typing import TYPE_CHECKING

from .cli_logs import report_error
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .extensions import Extension


def _databases(args: argparse.Namespace) -> dict[str, str]:
    """``--db name=path`` pairs; else the workspace at ``--root``; else the current
    folder if it holds a database. Each is named after its site. The app also opens
    the databases it remembers, so none of these is needed after the first time."""
    from .errors import ConfigError
    from .service.databases import holds_database, name_for

    if not args.db:
        root = args.root or "."
        if args.root is None and not holds_database(root):
            return {}
        return {name_for(root): root}
    out: dict[str, str] = {}
    for item in args.db:
        name, sep, path = item.partition("=")
        if not sep or not name.strip() or not path.strip():
            raise ConfigError(
                msg("expected --db NAME=PATH, got {item!r}", item=item), field_path=("db",)
            )
        out[name.strip()] = path.strip()
    return out


#: The extensions this process runs with, once loaded: importing one again would
#: register its pieces twice, and the failed second registration would roll back the
#: first.
_configured: list[Extension] | None = None
_configured_lock = threading.Lock()


def configured_extensions() -> list[Extension]:
    """The extensions a command runs with: every one found, but those turned off in the
    app's Settings > Extensions. Loaded once per process; later calls return the same
    list. Raises a :class:`~boorulab.errors.BooruLabError` if the settings cannot be
    read (written by a newer BooruLab)."""
    global _configured
    from .extensions import load_extensions
    from .service import Service
    from .service.settings import SettingsStore

    with _configured_lock:
        if _configured is None:
            settings = SettingsStore(Service.settings_path()).load()
            _configured = load_extensions(disabled=settings.disabled_extensions)
        return _configured


def _running_app(port: int) -> str | None:
    """The address of this user's BooruLab app already serving on ``port``, or None: its
    record says it's there, its process is alive, and the address answers as the app."""
    import urllib.request

    from .credentials import config_dir
    from .gui.runtime import process_alive, read_runtime

    record = read_runtime(config_dir(), port)
    if not record or not process_alive(int(record.get("pid") or 0)):
        return None
    url = str(record.get("url") or f"http://127.0.0.1:{port}/")
    if not url.startswith("http://127.0.0.1:"):
        return None
    try:
        with urllib.request.urlopen(url, timeout=3) as reply:  # noqa: S310 -- this computer only
            page = reply.read(4096)
    except OSError:
        return None
    return url if b"BooruLab" in page else None


def _cmd_app(args: argparse.Namespace) -> int:
    from .diagnostics import BooruLabWarning
    from .errors import BooruLabError
    from .gui import run_app
    from .service import Service
    from .service.settings import SettingsStore

    warnings.simplefilter("ignore", BooruLabWarning)
    # Started again while it runs (start.bat double-clicked twice): open the one running.
    running = _running_app(args.port)
    if running is not None:
        print(msg("BooruLab is already running at {url}; opening it.", url=running), flush=True)
        if args.db or args.root:
            print(msg("The databases named here aren't opened: add them in its Sources screen."))
        if not args.no_browser:
            import webbrowser

            webbrowser.open(running)
        return 0
    try:
        settings = SettingsStore(Service.settings_path()).load()
        service = Service(_databases(args), remembered=True, cache_budget=f"{settings.cache_mb}MB")
        # Loaded already, for every command; failures were said then.
        extensions = [] if args.no_extensions else configured_extensions()
    except BooruLabError as exc:
        report_error(exc)
        return 2
    service.extensions = extensions

    def say(line: str) -> None:
        print(line, flush=True)

    # boorulab -v app: a line per call with its time and the memory in use after.
    calls = say if logging.getLogger("boorulab").isEnabledFor(logging.INFO) else None
    run_app(
        service,
        port=args.port,
        open_browser=not args.no_browser,
        origins=args.allow_origin or (),
        announce=say,
        log=calls,
        idle_stop=args.idle_stop,
        stop_with=args.stop_with,
    )
    return 0


def add_app_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab app`` to the command line."""
    parser = subparsers.add_parser(
        "app",
        help="open the local web app in your browser",
        description="Starts BooruLab's web app on this computer only (127.0.0.1) and "
        "opens it in the browser. Ctrl+C stops it.",
    )
    parser.add_argument("--root", help="a workspace directory to open (and remember)")
    parser.add_argument(
        "--db",
        action="append",
        metavar="NAME=PATH",
        help="a database to open, by name; repeat for several (the first "
        "is shown first). Databases opened before are remembered, and "
        "the Sources screen adds more",
    )
    parser.add_argument("--port", type=int, default=8621, help="port (default 8621)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument(
        "--no-extensions",
        action="store_true",
        default=argparse.SUPPRESS,
        help="start without loading any extension (as boorulab --no-extensions)",
    )
    parser.add_argument(
        "--allow-origin",
        action="append",
        metavar="URL",
        help="another page allowed to call the app, such as a ComfyUI "
        "server's http://127.0.0.1:8188",
    )
    parser.add_argument(
        "--idle-stop",
        type=float,
        metavar="MINUTES",
        help="stop after this many minutes with no call, no page open and "
        "no job running: for a server another program started",
    )
    parser.add_argument(
        "--stop-with",
        type=int,
        metavar="PID",
        help="stop when that process ends: the program that started this server, such as ComfyUI",
    )
    parser.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool, which bounds the memory of each search "
        "(default 4 for the app; more threads are faster and use more memory)",
    )
    parser.set_defaults(func=_cmd_app)
