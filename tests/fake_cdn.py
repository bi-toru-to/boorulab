"""A local stand-in for the static CDN, so the downloader is tested for real.

Mocking the HTTP client would test that we call it, not that we download. This is an
actual aiohttp server on a loopback port, running in its own thread with its own event
loop, which lets a synchronous test drive the synchronous ``download()`` against it.

It can be told to misbehave in the specific ways the retry logic exists for: return
503 a few times, ignore Range requests, hang up partway through a response, or serve a
file whose length does not match what the database says.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class FakeCdn:
    """Content and behaviour for the fake server."""

    files: dict[str, bytes] = field(default_factory=dict)

    #: name -> how many more times to answer 503 before serving it.
    fail_times: dict[str, int] = field(default_factory=dict)

    #: Names to answer 404 for, whatever else is configured.
    gone: set[str] = field(default_factory=set)

    #: Names to serve short, to exercise the size check.
    truncate: dict[str, int] = field(default_factory=dict)

    #: name -> bytes to send before hanging up, one for each of its next requests: the
    #: response promises its whole length, sends that much, and the connection drops,
    #: as a stalled or reset transfer does. The client has the bytes, then an error.
    hang_up: dict[str, list[int]] = field(default_factory=dict)

    #: When False the server ignores Range and always sends the whole body, which a
    #: real CDN behind some proxies does.
    support_range: bool = True

    #: Seconds to sleep before answering, for the cancellation test.
    delay: float = 0.0

    #: Answer 429 to this many requests before serving anything, whatever the name.
    #: Models a server that rate-limits by client rather than by resource.
    rate_limit: int = 0

    #: Answer 429 for this many seconds from the first request on, as a server does that
    #: counts a client's requests and lets it in again once it has rested.
    refuse_for: float = 0.0
    refusing_since: float | None = None

    #: Value for the Retry-After header on a 429/503. Either form is legal.
    retry_after: str | None = None

    #: Statuses the next requests are answered with, in order, whatever they ask for.
    refuse_next: list[int] = field(default_factory=list)

    #: name -> the status every request for it is answered with: one broken file.
    broken: dict[str, int] = field(default_factory=dict)

    #: Answer every request with this status, as a site that is down does.
    down: int = 0

    #: Every request, in order: when it came (``time.time()``) and the name asked for.
    arrivals: list[tuple[float, str]] = field(default_factory=list)

    #: Seconds a whole file takes to be sent, in pieces after its headers, as a large one
    #: or a slow link's does.
    send_for: float = 0.0

    #: Refuse (429) whenever more than this many requests are in flight at once, so a
    #: test can prove the client actually reduces its load rather than just retrying. The
    #: first ones are kept waiting until one too many has come (see ``_await_crowd``).
    max_allowed_in_flight: int = 0

    #: Names answered with an HTML page and status 200, as a hotlink-protected CDN
    #: answers a request without its own site as the referrer.
    html: set = field(default_factory=set)
    #: name -> where a request for it is sent instead (302), as a Location header.
    redirect: dict[str, str] = field(default_factory=dict)
    #: name -> the tag the server gives the file (ETag). A resumed request held to
    #: another tag (If-Range) is answered with the whole file, as a server does once
    #: the file has been replaced.
    etags: dict[str, str] = field(default_factory=dict)
    #: The headers of every request, in order.
    headers_seen: list = field(default_factory=list)

    requests: Counter = field(default_factory=Counter)
    ranges: list[tuple[str, str]] = field(default_factory=list)
    #: Every path asked for, so a test can see which URL layout the client built.
    paths: list[str] = field(default_factory=list)

    in_flight: int = 0
    peak_in_flight: int = 0
    rejections: int = 0

    base_url: str = ""
    port: int = 0

    def alt_url(self, name: str) -> str:
        """A URL on the same server under a different route, for the source column."""
        return f"http://127.0.0.1:{self.port}/alt/{name}"

    def add(self, name: str, data: bytes) -> str:
        self.files[name] = data
        return name


def _cdn_key():
    """A typed application key, which is what aiohttp 3.14 wants."""
    from aiohttp import web

    return web.AppKey("cdn", FakeCdn)


CDN_KEY = _cdn_key()


async def _handler(request):

    cdn: FakeCdn = request.app[CDN_KEY]
    name = request.match_info["name"]
    cdn.requests[name] += 1
    cdn.arrivals.append((time.time(), name))
    cdn.paths.append(request.path)
    cdn.headers_seen.append((request.path, dict(request.headers)))

    cdn.in_flight += 1
    cdn.peak_in_flight = max(cdn.peak_in_flight, cdn.in_flight)
    try:
        return await _respond(cdn, name, request)
    finally:
        cdn.in_flight -= 1


def _too_busy(cdn: FakeCdn) -> bool:
    return bool(cdn.max_allowed_in_flight) and cdn.in_flight > cdn.max_allowed_in_flight


async def _await_crowd(cdn: FakeCdn) -> None:
    """Keep the requests let in until one more has come and been refused, so the limit is
    met however slowly the client sends them. A client that never sends that many at once is
    answered after five seconds, for its test to say so."""
    for _ in range(500):
        if cdn.rejections:
            return
        await asyncio.sleep(0.01)


async def _respond(cdn: FakeCdn, name: str, request):  # noqa: C901 -- one knob a branch
    from aiohttp import web

    def pushback(status: int, text: str):
        cdn.rejections += 1
        headers = {"Retry-After": cdn.retry_after} if cdn.retry_after else {}
        return web.Response(status=status, text=text, headers=headers)

    status = cdn.down or cdn.broken.get(name) or (cdn.refuse_next and cdn.refuse_next.pop(0))
    if status:
        return pushback(status, "not now")

    if cdn.rate_limit > 0:
        cdn.rate_limit -= 1
        return pushback(429, "slow down")

    if cdn.refuse_for:
        now = time.monotonic()
        if cdn.refusing_since is None:
            cdn.refusing_since = now
        if now - cdn.refusing_since < cdn.refuse_for:
            return pushback(429, "slow down")

    if _too_busy(cdn):
        return pushback(429, "too many connections")
    if cdn.max_allowed_in_flight:
        await _await_crowd(cdn)

    if cdn.delay:
        await asyncio.sleep(cdn.delay)

    if name in cdn.redirect:
        return web.Response(status=302, headers={"Location": cdn.redirect[name]})

    if name in cdn.gone or name not in cdn.files:
        return web.Response(status=404, text="not found")

    if name in cdn.html:
        return web.Response(
            status=200, text="<html><title>Gallery</title></html>", content_type="text/html"
        )

    remaining = cdn.fail_times.get(name, 0)
    if remaining > 0:
        cdn.fail_times[name] = remaining - 1
        return pushback(503, "try again")

    body = cdn.files[name]
    if name in cdn.truncate:
        body = body[: cdn.truncate[name]]

    rng = request.headers.get("Range")
    if rng:
        cdn.ranges.append((name, rng))
    tag = {"ETag": cdn.etags[name]} if name in cdn.etags else {}
    held_to = request.headers.get("If-Range")
    if rng and held_to is not None and held_to != cdn.etags.get(name):
        rng = None  # the file is no longer the one the client has a part of
    if rng and cdn.support_range:
        # Both forms matter: "bytes=N-" for a resume, and "bytes=N-M" for one segment
        # of a split download. Honouring only the start would hand every segment the
        # whole tail of the file, which joins into nonsense.
        spec = rng.split("=", 1)[1]
        first, _, last = spec.partition("-")
        start = int(first)
        stop = int(last) if last.strip() else len(body) - 1
        stop = min(stop, len(body) - 1)
        if start >= len(body) or start > stop:
            return web.Response(status=416, text="range not satisfiable")
        chunk = body[start : stop + 1]
        headers = {
            "Content-Range": f"bytes {start}-{stop}/{len(body)}",
            "Accept-Ranges": "bytes",
            **tag,
        }
        if cdn.hang_up.get(name):
            return await _hang_up(cdn, name, request, 206, chunk, headers)
        return web.Response(status=206, body=chunk, headers=headers)

    if cdn.send_for:
        return await _send_slowly(cdn, request, body)
    if cdn.hang_up.get(name):
        return await _hang_up(cdn, name, request, 200, body, {"Accept-Ranges": "bytes", **tag})
    return web.Response(status=200, body=body, headers={"Accept-Ranges": "bytes", **tag})


async def _send_slowly(cdn: FakeCdn, request, body: bytes):
    from aiohttp import web

    response = web.StreamResponse()
    response.content_length = len(body)
    await response.prepare(request)
    step = max(1, -(-len(body) // 10))
    for at in range(0, len(body), step):
        await response.write(body[at : at + step])
        await asyncio.sleep(cdn.send_for / 10)
    await response.write_eof()
    return response


async def _hang_up(cdn: FakeCdn, name: str, request, status: int, body: bytes, headers: dict):
    """Promise ``body`` whole, send the first bytes the next ``hang_up`` entry says, and
    drop the connection."""
    from aiohttp import web

    sent = cdn.hang_up[name].pop(0)
    response = web.StreamResponse(status=status, headers=headers)
    response.content_length = len(body)
    await response.prepare(request)
    # In pieces, as a slow transfer arrives: the client reads each as it comes. Once
    # the connection fails, aiohttp drops what it holds unread.
    for at in range(0, sent, 8192):
        await response.write(body[at : min(at + 8192, sent)])
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)
    request.transport.close()
    return response


class CdnServer:
    """Runs :class:`FakeCdn` on a loopback port until stopped."""

    def __init__(self, cdn: FakeCdn) -> None:
        self.cdn = cdn
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._runner = None
        self.port = 0

    def __enter__(self) -> FakeCdn:
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=30):
            raise RuntimeError("fake CDN did not start")
        # Both layouts the downloader builds, so the same server answers either.
        self.cdn.port = self.port
        self.cdn.base_url = f"http://127.0.0.1:{self.port}/data"
        return self.cdn

    def __exit__(self, *exc) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _serve(self) -> None:
        from aiohttp import web

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop

        app = web.Application()
        app[CDN_KEY] = self.cdn
        app.router.add_get("/data/{a}/{b}/{name}", _handler)
        app.router.add_get("/data/sample/{a}/{b}/{name}", _handler)
        app.router.add_get("/data/preview/{a}/{b}/{name}", _handler)
        # Another site's layout: tests/test_sites.py's synthetic booru.
        app.router.add_get("/data/original/{a}/{b}/{name}", _handler)
        app.router.add_get("/alt/{name}", _handler)

        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", 0)
        loop.run_until_complete(site.start())
        self.port = site._server.sockets[0].getsockname()[1]
        self._runner = runner
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(runner.cleanup())
            loop.close()
