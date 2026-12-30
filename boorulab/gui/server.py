"""The web app's server: a thin HTTP and websocket layer over the :class:`Service`.

Routes:

* ``GET /`` -- the app (``static/index.html``), carrying this run's token;
* ``GET /static/...``, ``/user-themes/...``, ``/ext/<id>/...`` -- the app's files, the
  user's themes (with the fonts and pictures they use) and extensions' web folders;
* ``POST /api/op/<name>`` -- run an operation: JSON in, JSON out;
* ``GET /api/events`` -- a websocket of job messages;
* ``GET /thumb/<db>/<md5>`` -- a thumbnail from the local cache, fetched on first use,
  for sites whose CDN refuses to be shown on another page;
* ``POST /api/allow-origin`` -- a program with the token (ComfyUI's node pack) lets its
  own page, on this computer, call the app and show it in a frame;
* ``POST /api/shutdown`` -- a program with the token stops the server it started.

Security, for a server that can read and write the user's files:

* it binds 127.0.0.1 only;
* the ``Host`` header must name this machine and this port, which defeats DNS
  rebinding (a hostile page's own name resolving to 127.0.0.1);
* every call and the websocket need this run's random token, which only a page served
  from here can read (and programs, from :mod:`boorulab.gui.runtime`'s file), and a
  browser's ``Origin`` must be this server or one allowed;
* a thumbnail is the one thing a plain ``GET`` fetches from a site, so one asked for by
  another site's page (the browser says so in ``Sec-Fetch-Site``) is refused;
* a strict Content Security Policy: the page runs only its own scripts and styles, and
  only an allowed page may frame it;
* API keys never reach the page: no operation returns them.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
import secrets
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from aiohttp import WSCloseCode, WSMsgType, web

from .. import i18n
from ..service import Service, ServiceError
from ..service.pick import close_dialog
from ..thumbnail_cache import shown
from ..units import GB
from http import HTTPStatus
from ..i18n import msg

__all__ = ["create_app", "run_app", "STATIC"]

STATIC = Path(__file__).resolve().parent / "static"
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
_MD5 = re.compile(r"^[0-9a-f]{32}$")
#: What an extension's web folder may serve.
_EXT_TYPES = {".js", ".mjs", ".css", ".json", ".svg", ".png", ".webp", ".woff2", ".html"}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob: https:; media-src 'self' https:; "
    "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors {frames}; form-action 'none'"
)
#: The pages that may be allowed: another server's on this computer, over plain http.
_LOOPBACK_ORIGIN = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}$")

SERVICE = web.AppKey("service", Service)
TOKEN = web.AppKey("token", str)
INDEX = web.AppKey("index", str)
ORIGINS: web.AppKey[set[str]] = web.AppKey("origins")
POOL = web.AppKey("pool", ThreadPoolExecutor)
# Typed by annotation: the classes they hold are defined further down.
HEAVY: web.AppKey[ScanQueue] = web.AppKey("heavy")
CHANNELS = web.AppKey("channels", dict)
HUB: web.AppKey[Hub] = web.AppKey("hub")
THUMBS: web.AppKey[Thumbs] = web.AppKey("thumbs")
STOP: web.AppKey[Callable[[], None]] = web.AppKey("stop")
LOG: web.AppKey[Callable[[str], None] | None] = web.AppKey("log")
#: When the last call came (monotonic seconds), for stopping when idle.
LAST = web.AppKey("last", list)
#: Set when a program asks the server to stop.
SHUTDOWN = web.AppKey("shutdown", asyncio.Event)
#: The open pages' sockets, closed when the server stops.
SOCKETS: web.AppKey[weakref.WeakSet[web.WebSocketResponse]] = web.AppKey("sockets")


# ---------------------------------------------------------------------- middleware


def _host_ok(request: web.Request) -> bool:
    """The Host header names a loopback address and the port this socket listens on."""
    host = request.headers.get("Host", "")
    name, _, port = host.rpartition(":")
    if not name:
        return False
    sock = request.transport.get_extra_info("sockname") if request.transport else None
    return name.lower() in _LOCAL_HOSTS and sock is not None and port == str(sock[1])


def _origin_ok(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    if origin is None:  # not a browser: a script with the token
        return True
    return origin == f"http://{request.headers.get('Host', '')}" or origin in request.app[ORIGINS]


def _from_another_site(request: web.Request) -> bool:
    """A browser says another site's page made this request.

    ``Sec-Fetch-Site`` is set by the browser, never by a page's script. ``same-origin``
    is the app's own page (also inside an allowed frame), ``none`` an address typed in,
    and a program sends no such header: those are served. ``same-site`` is another
    port of this computer, which is another program's page.
    """
    return request.headers.get("Sec-Fetch-Site", "").lower() in ("cross-site", "same-site")


@web.middleware
async def guard(request: web.Request, handler: Callable) -> web.StreamResponse:
    """Refuse a request from an unknown host, one that changes something or listens for events
    without the run's token from this computer's page, and a thumbnail asked for by another
    site's page."""
    if not _host_ok(request):
        return web.json_response(
            {"type": "Forbidden", "message": "unknown Host"}, status=HTTPStatus.FORBIDDEN
        )
    needs_token = request.method not in ("GET", "HEAD") or request.path == "/api/events"
    if needs_token:
        given = request.headers.get("X-BooruLab-Token") or request.query.get("token", "")
        if not (_origin_ok(request) and secrets.compare_digest(given, request.app[TOKEN])):
            return web.json_response(
                {"type": "Forbidden", "message": "missing or wrong token, or a foreign origin"},
                status=HTTPStatus.FORBIDDEN,
            )
    if request.path.startswith("/thumb/") and _from_another_site(request):
        return web.json_response(
            {"type": "Forbidden", "message": "a thumbnail is shown on the app's own page only"},
            status=HTTPStatus.FORBIDDEN,
        )
    if request.path.startswith("/api/"):
        request.app[LAST][0] = time.monotonic()
    return await handler(request)


async def secure_headers(request: web.Request, response: web.StreamResponse) -> None:
    """The security headers, on every response just before it is sent: the guard's own
    refusals and a 404 raised by a handler included, which never return through the
    middleware."""
    origins: set[str] = request.app[ORIGINS]
    frames = " ".join(sorted(origins)) or "'none'"
    response.headers.setdefault("Content-Security-Policy", CSP.format(frames=frames))
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    # The browser's default: other sites see only this page's origin. e621's and
    # Danbooru's CDNs refuse a file without a referrer, and a <video> element cannot
    # set its own policy as an <img> can.
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")


# --------------------------------------------------------------------------- pages


async def index(request: web.Request) -> web.Response:
    """The app's page, with this run's token written in."""
    html = request.app[INDEX].replace("{{TOKEN}}", request.app[TOKEN])
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


#: What no part of a served file's name holds. A backslash and a colon make a path of a name
#: on Windows alone; elsewhere a file may have them in its name.
_NOT_IN_A_NAME = frozenset("\\:\0" if os.name == "nt" else "\0")


def _file_under(base: Path, relative: str, types: Iterable[str]) -> Path:
    """The file named ``relative`` in ``base`` or a folder under it, if it is of a type
    served; any other name is not found. The name is read before the disk is asked: on
    Windows it could be another machine's (``\\\\host\\share``), which only looking it up
    would call, and any web page open beside the app can ask for a name."""
    if any(part in ("", ".", "..") or _NOT_IN_A_NAME & set(part) for part in relative.split("/")):
        raise web.HTTPNotFound()
    base = base.resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base) or not path.is_file() or path.suffix.lower() not in types:
        raise web.HTTPNotFound()
    return path


def _send(path: Path) -> web.FileResponse:
    kind = mimetypes.guess_type(path.name)[0]
    if path.suffix in (".js", ".mjs"):
        kind = "text/javascript"
    headers = {"Content-Type": kind} if kind else {}
    return web.FileResponse(path, headers=headers)


#: What a theme of the user's may bring beside its CSS: fonts and pictures, which it
#: names by a relative ``url()``, in the themes folder or a folder under it.
_THEME_FONTS = (".woff2", ".woff", ".ttf", ".otf")
_THEME_PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".svg")
_THEME_FILES = {".css", *_THEME_FONTS, *_THEME_PICTURES}


async def user_theme(request: web.Request) -> web.StreamResponse:
    """A theme from the themes folder, or a font or picture it uses."""
    service = request.app[SERVICE]
    return _send(_file_under(service.themes_dir(), request.match_info["name"], _THEME_FILES))


async def extension_file(request: web.Request) -> web.StreamResponse:
    """A file of a loaded extension's web folder."""
    service = request.app[SERVICE]
    ext = next(
        (e for e in service.extensions if e.id == request.match_info["id"] and e.loaded and e.web),
        None,
    )
    if ext is None:
        raise web.HTTPNotFound()
    return _send(_file_under(ext.web, request.match_info["path"], _EXT_TYPES))


async def static_file(request: web.Request) -> web.StreamResponse:
    """A file of the app's own front end."""
    response = _send(
        _file_under(
            STATIC,
            request.match_info["path"],
            {".js", ".css", ".svg", ".html", ".woff2", ".png", ".json"},
        )
    )
    # Revalidated every time (cheap: an ETag check on this machine), so an updated
    # app never runs a stale module next to a new one.
    response.headers["Cache-Control"] = "no-cache"
    return response


# ----------------------------------------------------------------------------- api


async def call_operation(request: web.Request) -> web.Response:
    """Run an operation by name with the JSON body, and answer its result or error as JSON."""
    try:
        payload = await request.json() if request.can_read_body else {}
    except (ValueError, UnicodeDecodeError):
        return web.json_response(
            {"type": "BadRequest", "message": "the body is not JSON"}, status=HTTPStatus.BAD_REQUEST
        )
    if not isinstance(payload, dict):
        return web.json_response(
            {"type": "BadRequest", "message": "the body must be a JSON object"},
            status=HTTPStatus.BAD_REQUEST,
        )
    service = request.app[SERVICE]
    name = request.match_info["name"]
    heavy = not service.is_light(name)
    channel = request.headers.get("X-BooruLab-Channel", "")
    channels = request.app[CHANNELS]
    if heavy and channel:
        channels[channel] = mine = channels.get(channel, 0) + 1

    lang = i18n.request_language(
        request.headers.get("X-BooruLab-Lang"), request.headers.get("Accept-Language", "")
    )

    def run() -> Any:
        with i18n.using(lang):
            return answer()

    def answer() -> Any:
        # Heavy calls queue for one worker; by the time this one's turn comes, the
        # page may have asked the same question again with a newer query.
        if heavy and channel and channels.get(channel) != mine:
            raise ServiceError(
                {
                    "type": "Superseded",
                    "message": msg(
                        "a newer request on {channel!r} replaced this one", channel=channel
                    ),
                },
                HTTPStatus.CONFLICT,
            )
        log = request.app[LOG]
        if log is None:
            return service.call(name, payload)
        from ..memory import process_rss

        started = time.perf_counter()
        try:
            return service.call(name, payload)
        finally:
            log(f"call {name} {time.perf_counter() - started:.2f}s rss {process_rss() / GB:.2f} GB")

    try:
        if heavy:
            # What a person is looking at right now -- a post they opened -- goes ahead
            # of the scans the panels queued.
            urgent = request.headers.get("X-BooruLab-Priority") == "high"
            result = await request.app[HEAVY].run(run, urgent=urgent)
        else:
            result = await asyncio.get_running_loop().run_in_executor(request.app[POOL], run)
    except ServiceError as exc:
        return web.json_response(exc.payload, status=exc.status)
    return web.json_response(result, dumps=_dumps)


async def allow_origin(request: web.Request) -> web.Response:
    """Let another page on this computer (ComfyUI's) call the app and frame it. Only a
    program may ask -- it holds the token from the runtime file -- never a page, which
    could otherwise let in any page it liked."""
    if request.headers.get("Origin") is not None:
        return web.json_response(
            {"type": "Forbidden", "message": "a page cannot allow origins"},
            status=HTTPStatus.FORBIDDEN,
        )
    try:
        origin = (await request.json()).get("origin", "")
    except (ValueError, UnicodeDecodeError, AttributeError):
        origin = ""
    if not isinstance(origin, str) or not _LOOPBACK_ORIGIN.match(origin):
        return web.json_response(
            {
                "type": "BadRequest",
                "message": "origin must be a page on this computer, such as http://127.0.0.1:8188",
                "field_path": ["origin"],
            },
            status=HTTPStatus.BAD_REQUEST,
        )
    origins: set[str] = request.app[ORIGINS]
    origins.add(origin)
    return web.json_response({"origins": sorted(origins)})


async def shutdown(request: web.Request) -> web.Response:
    """Stop the server, as Ctrl+C would: asked by the program that started it."""
    if request.headers.get("Origin") is not None:
        return web.json_response(
            {"type": "Forbidden", "message": "a page cannot stop the server"},
            status=HTTPStatus.FORBIDDEN,
        )
    request.app[SHUTDOWN].set()
    return web.json_response({"stopping": True})


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Hub:
    """Fans job messages out to every connected page."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.queues: set[asyncio.Queue] = set()

    def publish(self, message: dict[str, Any]) -> None:  # from a worker thread
        """Send a message to every open page; safe to call from a worker thread."""
        self.loop.call_soon_threadsafe(self._put, message)

    def _put(self, message: dict[str, Any]) -> None:
        for queue in list(self.queues):
            if queue.qsize() < 1000:
                queue.put_nowait(message)


async def events(request: web.Request) -> web.WebSocketResponse:
    """The websocket of job messages a page listens on."""
    socket = web.WebSocketResponse(heartbeat=30)
    await socket.prepare(request)
    hub: Hub = request.app[HUB]
    queue: asyncio.Queue = asyncio.Queue()
    hub.queues.add(queue)
    request.app[SOCKETS].add(socket)

    async def send() -> None:
        while True:
            message = await queue.get()
            await socket.send_str(_dumps(message))

    sender = asyncio.create_task(send())
    try:
        async for msg in socket:
            if msg.type == WSMsgType.ERROR:
                break
    finally:
        hub.queues.discard(queue)
        request.app[SOCKETS].discard(socket)
        sender.cancel()
    return socket


class ScanQueue:
    """One worker for the calls that scan posts, so their memory never adds up; urgent
    calls are taken before the others waiting, otherwise first come, first served."""

    def __init__(self) -> None:
        import queue
        import threading

        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._order = 0
        self._thread = threading.Thread(target=self._work, name="scan", daemon=True)
        self._thread.start()

    def _work(self) -> None:
        while True:
            _, _, job = self._queue.get()
            if job is None:
                return
            fn, future = job
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(fn())
                except BaseException as exc:  # handed back to the waiting request
                    future.set_exception(exc)

    async def run(self, fn: Callable, *, urgent: bool = False) -> Any:
        """Run ``fn`` on the scan thread, after the scans waiting, or before them when ``urgent``."""
        from concurrent.futures import Future

        future: Future = Future()
        self._order += 1
        self._queue.put((0 if urgent else 1, self._order, (fn, future)))
        return await asyncio.wrap_future(future)

    def shutdown(self, wait: bool = False, cancel_futures: bool = True) -> None:
        """Stop the scan thread, ahead of any scan still waiting."""
        self._queue.put((-1, 0, None))


# ---------------------------------------------------------------------- thumbnails


class Thumbs:
    """Local thumbnails, fetched in batches on first request.

    A page of 60 tiles asks for 60 thumbnails at once; they are gathered for a moment
    and fetched with one call of the downloader, at its concurrency, into the
    workspace's shared thumbnail cache, where every later request finds them.

    ``pool`` has two threads, and one call of the downloader runs at a time: a thumbnail
    already here is shown at once, even while a fetch waits for a site that wants a rest.
    """

    WAIT = 0.06

    def __init__(self, service: Service, pool: ThreadPoolExecutor) -> None:
        self.service, self.pool = service, pool
        self.pending: dict[tuple[str, str], asyncio.Future] = {}
        self.batches: dict[str, set[str]] = {}
        self.fetching = asyncio.Lock()

    @staticmethod
    def find(folder: Path, md5: str) -> Path | None:
        """The cached thumbnail of ``md5`` in ``folder``, if there is one."""
        folder = folder / md5[:2]
        if not folder.is_dir():
            return None
        found = next(
            (p for p in folder.glob(f"{md5}.*") if p.suffix not in (".part", ".tmp")), None
        )
        if found is not None:
            shown(found)  # the cache keeps what is shown, past its limit
        return found

    async def get(self, db: str, md5: str) -> Path | None:
        """The thumbnail of ``md5`` for database ``db``: from the cache, else fetched with the
        others asked for at the same moment; None if it cannot be had within a minute."""
        loop = asyncio.get_running_loop()
        folder = await loop.run_in_executor(self.pool, self.service.thumbnail_folder, db)
        found = await loop.run_in_executor(self.pool, self.find, folder, md5)
        if found is not None:
            return found
        key = (db, md5)
        future = self.pending.get(key)
        if future is None:
            future = self.pending[key] = loop.create_future()
            batch = self.batches.setdefault(db, set())
            if not batch:
                loop.call_later(self.WAIT, lambda: asyncio.ensure_future(self.flush(db)))
            batch.add(md5)
        try:
            return await asyncio.wait_for(asyncio.shield(future), 60)
        except asyncio.TimeoutError:
            return None

    async def flush(self, db: str) -> None:
        """Fetch the thumbnails asked for of database ``db``, in one download."""
        md5s = sorted(self.batches.pop(db, set()))
        loop = asyncio.get_running_loop()
        try:
            async with self.fetching:
                await loop.run_in_executor(self.pool, self.service.fetch_thumbnails, db, md5s)
        finally:

            def each() -> dict[str, Path | None]:  # the disk is read off the loop
                folder = self.service.thumbnail_folder(db)
                return {md5: self.find(folder, md5) for md5 in md5s}

            found = await loop.run_in_executor(self.pool, each)
            for md5 in md5s:
                future = self.pending.pop((db, md5), None)
                if future is not None and not future.done():
                    future.set_result(found[md5])


async def thumbnail(request: web.Request) -> web.StreamResponse:
    """A post's thumbnail from the cache, fetched first if need be."""
    md5 = request.match_info["md5"].lower()
    if not _MD5.match(md5):
        raise web.HTTPNotFound()
    try:
        path = await request.app[THUMBS].get(request.match_info["db"], md5)
    except ServiceError:
        raise web.HTTPNotFound() from None
    if path is None:
        raise web.HTTPNotFound()
    response = _send(path)
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


# ---------------------------------------------------------------------------- app


def create_app(
    service: Service,
    *,
    token: str | None = None,
    origins: Iterable[str] = (),
    workers: int = 3,
    log: Callable[[str], None] | None = None,
) -> web.Application:
    """The web application for ``service``. ``origins`` lists other pages allowed to
    call it (a ComfyUI server's origin, say); ``log``, if given, is called with a line
    per call: its name, its time and the memory in use after it."""
    app = web.Application(middlewares=[guard], client_max_size=4 * 1024 * 1024)
    app[LOG] = log
    app[SERVICE] = service
    app[TOKEN] = token or secrets.token_urlsafe(24)
    # Read once: a page request never waits on the disk.
    app[INDEX] = (STATIC / "index.html").read_text(encoding="utf-8")
    app[ORIGINS] = set(origins)
    app[LAST] = [time.monotonic()]
    # Light calls (parsing, settings) run side by side; calls that scan the posts run
    # one at a time, so their memory never adds up; thumbnails have their own workers.
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="op")
    heavy = ScanQueue()
    thumbs = ThreadPoolExecutor(max_workers=2, thread_name_prefix="thumbs")
    app[POOL], app[HEAVY], app[CHANNELS] = pool, heavy, {}
    app[THUMBS] = Thumbs(service, thumbs)
    app[SOCKETS] = weakref.WeakSet()

    async def on_startup(app: web.Application) -> None:
        hub = Hub(asyncio.get_running_loop())
        app[HUB] = hub
        app[STOP] = service.jobs.listen(hub.publish)
        app[SHUTDOWN] = asyncio.Event()

    async def on_shutdown(app: web.Application) -> None:
        # A folder or file dialog still open holds its call, and so the stop, until it
        # is answered: close it as the stop begins, as its Cancel would.
        close_dialog()
        # A page's socket stays open for as long as its tab does, and a stopping server
        # waits a minute for open connections: tell each page the server is going.
        sockets = app[SOCKETS]
        for socket in list(sockets):
            await socket.close(code=WSCloseCode.GOING_AWAY, message=b"BooruLab stopped")

    async def on_cleanup(app: web.Application) -> None:
        app[STOP]()
        for executor in (pool, heavy, thumbs):
            executor.shutdown(wait=False, cancel_futures=True)

    app.on_response_prepare.append(secure_headers)
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.on_cleanup.append(on_cleanup)
    app.router.add_get("/", index)
    app.router.add_get("/static/{path:.+}", static_file)
    app.router.add_get("/user-themes/{name:.+}", user_theme)
    app.router.add_get("/ext/{id}/{path:.+}", extension_file)
    app.router.add_post("/api/op/{name}", call_operation)
    app.router.add_post("/api/allow-origin", allow_origin)
    app.router.add_post("/api/shutdown", shutdown)
    app.router.add_get("/api/events", events)
    app.router.add_get("/thumb/{db}/{md5}", thumbnail)
    return app


#: Seconds a stopping server gives the calls still running to answer. Without a limit
#: of its own a server waits a minute: Ctrl+C during a long search, with more queued
#: behind it, left the terminal waiting for every one of them.
STOP_WAIT = 3.0


def app_runner(app: web.Application) -> web.AppRunner:
    """The app's server, which stops :data:`STOP_WAIT` seconds after it is asked to
    whatever is still running. The scans' thread ends with the process."""
    return web.AppRunner(app, access_log=None, shutdown_timeout=STOP_WAIT)


def run_app(
    service: Service,
    *,
    port: int = 8621,
    open_browser: bool = True,
    origins: Iterable[str] = (),
    announce: Callable[[str], None] | None = None,
    log: Callable[[str], None] | None = None,
    idle_stop: float | None = None,
    stop_with: int | None = None,
) -> None:
    """Serve on 127.0.0.1 until interrupted, opening the browser once it listens.
    ``announce`` is told the address once it listens; ``log`` gets a line per call.
    With ``idle_stop`` (minutes), stop once that long has passed with no call, no page
    connected and no job running; with ``stop_with`` (a process id), stop when that
    process ends -- for a server another program started, which may itself be ended
    without warning (its window closed). While it runs,
    :mod:`boorulab.gui.runtime`'s file says where it is."""
    import webbrowser

    from .runtime import remove_runtime, write_runtime

    app = create_app(service, origins=origins, log=log)

    async def main() -> None:
        runner = app_runner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", port)
        try:
            await site.start()
        except OSError as exc:
            await runner.cleanup()
            raise SystemExit(
                f"error: port {port} is in use or not allowed ({exc}); "  # i18n: code (the CLI)
                "choose another with --port"
            ) from None
        url = f"http://127.0.0.1:{port}/"
        loop = asyncio.get_running_loop()

        # An update stops the server a moment after it answers, so the page hears why.
        def stop_soon() -> None:
            loop.call_soon_threadsafe(loop.call_later, 1.0, app[SHUTDOWN].set)

        service.stop_app = stop_soon
        _stop_on_signals(loop, app[SHUTDOWN])
        write_runtime(service.config_dir, port, app[TOKEN])
        if announce is not None:
            announce(f"BooruLab is running at {url}  (Ctrl+C stops it)")
        if open_browser:
            webbrowser.open(url)
        try:
            waits: list[asyncio.Future[Any]] = [asyncio.ensure_future(app[SHUTDOWN].wait())]
            if idle_stop:
                waits.append(asyncio.ensure_future(_until_idle(app, service, idle_stop * 60)))
            if stop_with:
                waits.append(asyncio.ensure_future(_until_gone(stop_with)))
            done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if announce is not None:
                announce(
                    "BooruLab stopped: "
                    + (
                        "asked to"
                        if waits[0] in done
                        else f"process {stop_with} ended"
                        if waits[-1] in done and stop_with
                        else f"{idle_stop:g} minutes unused"
                    )
                )
        finally:
            remove_runtime(service.config_dir, port)
            await runner.cleanup()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        # Ctrl+C on Windows, which the loop doesn't hear as a signal: the same last line
        # as Linux and macOS, where it stops through _stop_on_signals.
        if announce is not None:
            announce("BooruLab stopped: asked to")
    finally:
        service.close()


def _stop_on_signals(loop: asyncio.AbstractEventLoop, stop: asyncio.Event) -> None:
    """On Linux and macOS, SIGINT and SIGTERM stop the server as being asked to does: its
    runtime file removed, its jobs and pages told. SIGINT too where it came ignored -- a
    script that starts the app in the background passes that on, and Python keeps it --
    since ``kill -INT`` and Ctrl+C name this app. A second signal stops it at once.
    SIGHUP is left as it was, so ``nohup`` still keeps it running. Windows has neither
    signal: Ctrl+C is Python's KeyboardInterrupt there."""
    import signal

    wanted = (signal.SIGINT, signal.SIGTERM)

    def first() -> None:
        for sig in wanted:
            loop.remove_signal_handler(sig)  # Python's own again: the next one is at once
        stop.set()

    for sig in wanted:
        try:
            loop.add_signal_handler(sig, first)
        except (NotImplementedError, RuntimeError):  # Windows; or not the main thread
            return


async def _until_gone(pid: int, every: float = 3.0) -> None:
    """Return once process ``pid`` has ended."""
    from .runtime import process_alive

    while process_alive(pid):
        await asyncio.sleep(every)


async def _until_idle(app: web.Application, service: Service, seconds: float) -> None:
    """Return once ``seconds`` have passed with no call, no page connected and no job."""
    while True:
        await asyncio.sleep(min(30.0, max(1.0, seconds / 4)))
        now = time.monotonic()
        busy = bool(app[HUB].queues) or any(
            job.state in ("queued", "running") for job in service.jobs.list()
        )
        if busy:
            app[LAST][0] = now
        elif now - app[LAST][0] >= seconds:
            return
