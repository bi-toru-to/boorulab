"""The service: BooruLab's operations over one or more databases, for any front end.

:class:`Service` holds the workspaces (loaded on first use), the jobs, the app's
settings and the loaded extensions, and runs :data:`~boorulab.service.ops.OPERATIONS`
by name with JSON in and JSON out. The web app's routes are a thin layer over
:meth:`Service.call`; ComfyUI nodes and MCP tools will be too. Nothing here knows about
HTTP.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, Mapping, cast

from pydantic import ValidationError

from ..errors import BooruLabError, ConfigError
from .folders import FileFolders
from .liveposts import LIVE, LIVE_KEPT, LivePosts  # noqa: F401
from .databases import DatabaseList, check_name, holds_database, recorded_site
from .jobs import Job, Jobs
from .ops import OPERATIONS, Operation, jsonable, operation
from .settings import AppSettings, SettingsStore
from .themes import Themes
from . import ledgers as _ledgers  # noqa: E402,F401 -- registers its operations
from . import sources as _sources  # noqa: E402,F401
from . import tagging as _tagging  # noqa: E402,F401
from . import live as _live  # noqa: E402,F401
from . import multi as _multi  # noqa: E402,F401
from . import clients as _clients  # noqa: E402,F401
from ..i18n import msg, translate
from .site_only import SiteOnly  # noqa: E402,F401 -- where it always was

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..events import Cancellation
    from ..events import Reporter
    from ..sites.base import Site
    from ..workspace import Workspace
    from pydantic import BaseModel
    from ..options.query import QueryBase

__all__ = [
    "AppSettings",
    "Job",
    "Jobs",
    "LIVE",
    "OPERATIONS",
    "Operation",
    "Service",
    "ServiceError",
    "jsonable",
    "operation",
]


#: The HTTP-style codes an error is reported with: a bad value, something not there,
#: and a fault of the program's own.
BAD_INPUT, NOT_FOUND, FAULT = 400, 404, 500

_log = logging.getLogger(__name__)


#: Service.query's default: the database its argument names.
_ARGS_DB = object()


class ServiceError(Exception):
    """An operation failed in a way the caller should see: ``payload`` is plain data
    (``type``, ``message`` and, for a bad value, ``field_path``), ``status`` an HTTP-
    style code."""

    def __init__(self, payload: dict[str, Any], status: int = BAD_INPUT) -> None:
        super().__init__(payload.get("message", ""))
        self.payload = payload
        self.status = status


def error_payload(exc: BaseException) -> tuple[dict[str, Any], int]:
    """How an exception is reported to a client: validation and configuration errors
    with the field they concern, anything else as a server error without internals."""
    if isinstance(exc, ValidationError):
        from ..errors import located_message, validation_message

        items = exc.errors()
        errors = [
            {"field_path": list(e.get("loc", ())), "message": translate(validation_message(e))}
            for e in items
        ]
        # A check of the whole model (a collection's batches beside its reports) names
        # no field: its message stands alone.
        message = "; ".join(translate(located_message(e)) for e in items)
        return ({"type": "ValidationError", "message": message, "errors": errors}, BAD_INPUT)
    if isinstance(exc, BooruLabError):
        return jsonable(exc.as_dict()), 400
    if isinstance(exc, KeyError):
        return ({"type": "NotFound", "message": f"not found: {exc.args[0]!r}"}, NOT_FOUND)
    return ({"type": type(exc).__name__, "message": fault_message(exc)}, FAULT)


#: Paths in a message: a drive's (``C:\...``), a share's (``\\server\...``) and an
#: absolute POSIX one of two parts or more (``/home/<name>/...``) -- not a URL's.
_PATH = re.compile(
    r"(?<![\w.+-])[A-Za-z]:[\\/][^\s'\";,)]*"
    r"|\\\\[^\s'\";,)]+"
    r"|(?<![\w:/.])/(?:[^\s/'\"]+/)+[^\s'\";,)]*"
)


def fault_message(exc: BaseException) -> str:
    """What an unexpected failure is called to a client: its message without any path
    on this computer (an ``OSError`` says only what went wrong), never a traceback.
    :meth:`Service.call` logs the whole exception, at debug level."""
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    return _PATH.sub("<path>", str(exc)) or type(exc).__name__


class Service(FileFolders, LivePosts, Themes):
    """Operations over named databases. ``databases`` maps a name to a workspace root
    (the folder holding ``db/``, or the exports to build it from); a single path is
    called "main". There may be none yet: the Sources operations add them.

    ``remembered=True`` (the app) also opens the databases kept in the config folder,
    and keeps the given ones there; a library user's service sees only what it is
    given."""

    def __init__(
        self,
        databases: Mapping[str, str | Path] | str | Path | None = None,
        *,
        config_dir: str | Path | None = None,
        extensions: list | None = None,
        job_workers: int = 1,
        cache_budget: str | int = "256MB",
        remembered: bool = False,
    ) -> None:
        from ..credentials import config_dir as default_config_dir

        if isinstance(databases, (str, Path)):
            databases = {"main": databases}
        self.config_dir = Path(config_dir) if config_dir else default_config_dir()
        #: Set by the app's server while it runs: stops it soon after, as Ctrl+C would --
        #: for an update that restarts it.
        self.stop_app: Callable[[], None] | None = None
        self.saved = DatabaseList(self.config_dir / "app" / "databases.json")
        self._roots = {name: Path(root).resolve() for name, root in (databases or {}).items()}
        if remembered:
            for name, root in self._roots.items():
                self.saved.remember(name, root)
            known = set(self._roots.values())
            for name, root in self.saved.load().items():
                root = root.resolve()
                if name not in self._roots and root not in known:
                    self._roots[name] = root
                    known.add(root)
        self.default_db: str | None = next(iter(self._roots), None)
        #: Databases being built or added to, by name, with what is happening: they
        #: do not open until it is done.
        self._busy: dict[str, str] = {}
        #: (site, post id) -> (a one-row frame, tag categories): what live searches
        #: showed, most recent last.
        self._live: OrderedDict[tuple[str, int], tuple[Any, dict]] = OrderedDict()
        #: site -> tag name -> category code, asked of a site whose live posts do not
        #: say (LivePosts.live_categories).
        self._categories: dict[str, dict[str, int]] = {}
        #: What the app is searching now, for programs following it (a ComfyUI node).
        self._shared: dict[str, Any] = {"db": None, "text": "", "revision": 0}
        from .. import i18n

        i18n.set_user_folder(self.config_dir / "locales")
        self.settings = SettingsStore(self.settings_path(self.config_dir))
        self.extensions = list(extensions or [])
        self.jobs = Jobs(workers=job_workers)
        # A long-lived server keeps every workspace's caches between calls, so they get
        # a fixed budget rather than the library's share of free memory: a command
        # line run ends and gives its caches back, a server does not.
        self.cache_budget = cache_budget
        #: Each collection's renames of its batches, the latest last, by its file: for Undo.
        self.renames: dict[Path, list[Any]] = {}
        self._workspaces: dict[str, Any] = {}
        self._extensions_of: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def settings_path(config_dir: str | Path | None = None) -> Path:
        """Where the app's settings are kept: ``<config_dir>/app/settings.json``."""
        from ..credentials import config_dir as default_config_dir

        return Path(config_dir or default_config_dir()) / "app" / "settings.json"

    # -- databases -----------------------------------------------------------------

    def db_name(self, db: str | None) -> str:
        """The name of database ``db``: the default when none is given, a live source as it is."""
        if db and db.startswith(LIVE):
            self.site(db)  # a site with an API, or an error saying so
            return db
        name = db or self.default_db
        if name is None:
            raise ConfigError(msg("no database yet: add one in Sources"), field_path=("db",))
        if name not in self._roots:
            raise ConfigError(
                msg(
                    "no database named {name!r}; available: {roots}",
                    name=name,
                    roots=", ".join(self._roots),
                ),
                field_path=("db",),
                input_value=db,
            )
        return name

    def knows(self, name: str) -> bool:
        """Whether a database of this name is open or remembered."""
        return name in self._roots

    def root(self, db: str | None = None) -> Path:
        """The folder of database ``db``."""
        return self._roots[self.db_name(db)]

    def workspace(self, db: str | None = None) -> Workspace:
        """The named database's Workspace, loaded on first use."""
        from ..workspace import Workspace

        if db and db.startswith(LIVE):
            site = self.site(db)
            raise ConfigError(
                msg(
                    "this is a live search of {title}, with no database: Keep these… fetches its posts' tags and details into one, where this works",
                    title=site.title or site.name,
                ),
                field_path=("db",),
                input_value=db,
            )
        name = self.db_name(db)
        with self._lock:
            if name in self._busy:
                raise ConfigError(
                    msg(
                        "{name} is busy ({busy}); it opens again when that is done",
                        name=name,
                        busy=self._busy[name],
                    ),
                    field_path=("db",),
                    input_value=name,
                )
            ws = self._workspaces.get(name)
            if ws is None:
                ws = Workspace(self._roots[name], cache_budget=self.cache_budget).load_db()
                self._workspaces[name] = ws
        return ws

    def databases(self) -> list[dict[str, Any]]:
        """Each database's name and folder; its site and size once it is open."""
        remembered = set(self.saved.load())
        out = []
        for name, root in list(self._roots.items()):
            ws = self._workspaces.get(name)
            item = {
                "name": name,
                "root": str(root),
                "loaded": ws is not None,
                "built": holds_database(root),
                "site": recorded_site(root),
                "busy": self._busy.get(name),
                "remembered": name in remembered,
            }
            if ws is not None:
                item.update(
                    site=ws.site.name, title=ws.site.title or ws.site.name, posts=ws.total_posts()
                )
            out.append(item)
        return out

    def add_database(self, name: str, root: str | Path) -> str:
        """Open the database under ``root`` as ``name``, and remember it."""
        name = check_name(name)
        root = Path(root).expanduser().resolve()
        if not root.is_dir():
            raise ConfigError(
                msg("no folder at {root}", root=root), field_path=("path",), input_value=str(root)
            )
        with self._lock:
            for other, there in self._roots.items():
                if there == root and other != name:
                    raise ConfigError(
                        msg("that folder is open already, as {other}", other=other),
                        field_path=("path",),
                        input_value=str(root),
                    )
            if name in self._roots and self._roots[name] != root:
                raise ConfigError(
                    msg("a database named {name} is open already", name=name),
                    field_path=("name",),
                    input_value=name,
                )
            self._roots[name] = root
            self._workspaces.pop(name, None)
            if self.default_db is None:
                self.default_db = name
        self.saved.remember(name, root)
        return name

    def forget_database(self, name: str) -> bool:
        """Stop offering a database. Its files stay where they are."""
        name = self.db_name(name)
        with self._lock:
            if name in self._busy:
                raise ConfigError(
                    msg("{name} is busy ({busy})", name=name, busy=self._busy[name]),
                    field_path=("name",),
                    input_value=name,
                )
            self._roots.pop(name)
            ws = self._workspaces.pop(name, None)
            self._extensions_of.pop(name, None)
            if self.default_db == name:
                self.default_db = next(iter(self._roots), None)
        if ws is not None:
            ws.clear_caches()
        self.saved.forget(name)
        return True

    @contextmanager
    def busy(self, name: str, what: str) -> Iterator[Path]:
        """While building or adding to a database: closed, so its files can be
        replaced, and refusing to open until done -- then opened afresh."""
        name = self.db_name(name)
        with self._lock:
            if name in self._busy:
                raise ConfigError(
                    msg("{name} is busy already ({busy})", name=name, busy=self._busy[name]),
                    field_path=("db",),
                    input_value=name,
                )
            self._busy[name] = what
            ws = self._workspaces.pop(name, None)
            self._extensions_of.pop(name, None)
        if ws is not None:
            ws.clear_caches()
        try:
            yield self._roots[name]
        finally:
            with self._lock:
                self._busy.pop(name, None)

    # -- sites, and searching them live --------------------------------------------

    def site(self, db: str | None = None) -> Site:
        """The site a database -- or a live source -- holds posts of."""
        if db and db.startswith(LIVE):
            from ..sites import SITES, get_site

            if db[len(LIVE) :] not in SITES:
                raise ConfigError(
                    msg(
                        "no live source named {db}; there are {sources}",
                        db=db,
                        sources=", ".join(LIVE + s.name for s in SITES if s.api is not None),
                    ),
                    field_path=("db",),
                    input_value=db,
                )
            site = get_site(db[len(LIVE) :])
            if site.api is None:
                raise ConfigError(
                    msg("{title} has no API to search live", title=site.title or site.name),
                    field_path=("db",),
                    input_value=db,
                )
            return site
        return self.workspace(db).site

    def aliases(self, db: str | None) -> dict[str, str]:
        """The search aliases read for ``db`` (a database or a live source): its site's
        own, as the settings let them, and yours."""
        return self.settings.load().aliases_for(self.site(db))

    def share_search(self, db: str | None, text: str) -> dict[str, Any]:
        """Say what the app searches now; the revision moves only when it changed."""
        with self._lock:
            if (db, text) != (self._shared["db"], self._shared["text"]):
                self._shared = {"db": db, "text": text, "revision": self._shared["revision"] + 1}
            return dict(self._shared)

    def shared_search(self) -> dict[str, Any]:
        """The search the app shared last, for clients that follow it."""
        with self._lock:
            return dict(self._shared)

    # -- thumbnails --------------------------------------------------------------------

    def query(
        self, args: Any, *, db: str | None | object = _ARGS_DB, own: bool = False
    ) -> QueryBase:
        """The validated query of an operation's ``query`` argument, leaving out what
        the settings' "always leave out" says for its database's site (``db``, by
        default the argument's own). ``own`` gives the query alone: what the search
        text says, for writing it back as text."""
        from .. import syntax
        from ..options.query import query_model
        from ..registry import POST
        from .settings import leaving_out

        query = query_model(POST).model_validate(args.query)
        if own:
            return query
        settings = self.settings.load()
        if not (settings.leave_out_on and settings.leave_out):
            return query
        db = cast("str | None", getattr(args, "db", None) if db is _ARGS_DB else db)
        site = self.site(db)
        text = settings.leave_out_for(site)
        if not text:
            return query
        left = syntax.parse(text, site, self.aliases(db))
        return leaving_out(query, left.query, site)

    def release_memory(self) -> None:
        """Drop every open database's caches, keeping the databases open."""
        with self._lock:
            workspaces = list(self._workspaces.values())
        for ws in workspaces:
            ws.clear_caches()

    # -- operations ----------------------------------------------------------------

    def call(self, name: str, payload: Mapping[str, Any] | None = None) -> Any:
        """Run an operation by name. A job operation starts and returns its job.

        Raises :class:`ServiceError` with plain data for anything the caller did wrong
        or that failed; never lets an internal exception through unlabelled.
        """
        from .. import i18n

        try:
            op = OPERATIONS.get(name)
        except ConfigError:
            raise ServiceError(
                {
                    "type": "NotFound",
                    "message": i18n.translate(msg("no operation named {name!r}", name=name)),
                },
                NOT_FOUND,
            ) from None

        try:
            args = op.input.model_validate(dict(payload or {}))
            if op.job:
                return self.start(op, args).as_dict()
            # Messages anywhere in an answer are translated; labels and help only in the
            # answers that describe the app (``words``), never in data such as posts.
            result = op.run(self, args)
            fields = (
                op.words
                if isinstance(op.words, frozenset)
                else i18n.TEXT_FIELDS
                if op.words
                else frozenset()
            )
            return jsonable(i18n.localize(result, fields=fields))
        except ServiceError as exc:
            exc.payload = i18n.localize(exc.payload)
            raise
        except Exception as exc:
            body, status = error_payload(exc)
            if status >= FAULT:  # the client hears it without its paths; the log keeps it whole
                _log.debug("operation %s failed", name, exc_info=exc)
            raise ServiceError(i18n.localize(body), status) from exc

    def is_light(self, name: str) -> bool:
        """Whether an operation may run beside others (see ``Operation.light``)."""
        return name in OPERATIONS and OPERATIONS.get(name).light

    def start(self, op: Operation, args: BaseModel) -> Job:
        """Start a job operation on the worker; returns the job at once."""
        if op.check is not None:
            op.check(self, args)
        title = op.title(args) if op.title else op.name
        folder = str(op.folder(self, args)) if op.folder else None

        def work(reporter: Reporter, cancel: Cancellation) -> Any:
            return op.run(self, args, reporter, cancel)

        key = f"{op.name}:{args.model_dump_json()}"
        job = self.jobs.start(op.name, title, work, folder=folder, key=key)
        job.rerun = lambda: self.start(op, args)
        return job

    def close(self) -> None:
        """Stop the jobs: what is queued or running is cancelled. A file dialog left open
        is closed: its call would otherwise keep the stopping app waiting for an answer."""
        from .pick import close_dialog

        self.jobs.shutdown()
        close_dialog()
