"""One file's way to the disk: what may be retried, what a server's answer means, a
file already there, a part to resume, the pieces of a split file, the pace of requests.
"""

from __future__ import annotations

import asyncio
import datetime as _dt
import math
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from ..events import NEVER_CANCELLED, Cancellation
from ..options import DownloadOptions


#: HTTP statuses meaning "this file is not here and never will be". Not retried.
_GONE = frozenset({404, 410})


#: Statuses worth another attempt: rate limiting, and anything the origin blames on
#: itself. Everything else in 4xx is a request we should not repeat unchanged.
_RETRYABLE = frozenset({408, 425, 429, 500, 502, 503, 504, 507, 509})


_CHUNK = 1 << 16


@dataclass(slots=True)
class _Item:
    """One post, and every URL worth trying for it, in order."""

    post_id: int
    urls: tuple[str, ...]
    paths: tuple[str, ...]
    expected_size: int | None
    #: The reason reported when ``urls`` is empty.
    no_url: str = "no url available"
    #: The md5 the site publishes for the file; None checks nothing.
    expected_md5: str | None = None
    #: False for another host's copy: one that differs from the site's md5 may be a
    #: re-encode of the same picture, so it is kept -- and reported as unverified.
    md5_must_match: bool = True


@dataclass(slots=True)
class _Segment:
    """One byte range of a file, fetched on its own connection."""

    index: int
    start: int
    end: int
    path: Path

    @property
    def length(self) -> int:
        return self.end - self.start + 1


class _RetryableError(Exception):
    """A failure worth another attempt.

    ``retry_after`` carries the server's own instruction when it sent one, which is
    always better than our guess at a backoff.
    """

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class _HeldError(Exception):
    """Nothing was sent: the host asked for no request for another ``seconds``, which is
    waited out. It isn't one of the file's tries."""

    def __init__(self, seconds: float) -> None:
        super().__init__(f"{seconds:.0f} seconds to wait")
        self.seconds = seconds


class _RefusedError(_RetryableError):
    """The site answered "too many requests" (429), and the throttle is waiting it out.

    It says nothing about the file asked for, so it isn't one of that file's tries."""


class _TerminalError(Exception):
    """A failure that repeating the same request will not fix."""


#: The longest wait, in seconds, a ``Retry-After`` is taken to ask for: a day. More is
#: sooner a server's mistake, such as a point in time where a span is meant, and would keep
#: a site out of reach until BooruLab is started again.
_LONGEST_ASKED = 86_400.0


def asked_wait(headers: Mapping[str, str]) -> float | None:
    """The seconds an answer asks for with ``Retry-After``, or None. A date is read against
    the answer's own ``Date``, as this computer's clock may be hours off."""
    sent = _http_date(headers.get("Date") or "")
    now = None if sent is None else sent.timestamp()
    return parse_retry_after(headers.get("Retry-After"), now=now)


def _http_date(text: str) -> _dt.datetime | None:
    from email.utils import parsedate_to_datetime

    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=_dt.timezone.utc)


def parse_retry_after(value: str | None, *, now: float | None = None) -> float | None:
    """Seconds to wait, from a ``Retry-After`` header, a day at most.

    The header comes in two forms -- a delta in seconds, or an HTTP date -- and
    ignoring it is how a client turns a polite "slow down" into a ban. Returns None
    for anything unparseable rather than guessing, a number without end included.
    """
    if not value:
        return None
    text = value.strip()
    try:
        seconds = float(text)
        return min(max(0.0, seconds), _LONGEST_ASKED) if math.isfinite(seconds) else None
    except ValueError:  # not seconds: an HTTP date, read next
        pass
    when = _http_date(text)
    if when is None:
        return None
    reference = (
        _dt.datetime.now(_dt.timezone.utc)
        if now is None
        else _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
    )
    return min(max(0.0, (when - reference).total_seconds()), _LONGEST_ASKED)


class _Rate:
    """Bytes per second across every transfer: a token bucket holding at most a second's
    worth. A transfer takes what it just wrote and, if that overdraws the bucket, waits
    until the debt is paid -- so the transfers share the limit between them."""

    def __init__(self, per_second: int) -> None:
        self.per_second = per_second
        self._tokens = float(per_second)
        self._at = time.monotonic()
        self._lock = asyncio.Lock()

    async def take(self, count: int) -> None:
        """Account for ``count`` bytes, waiting as long as the limit asks."""
        async with self._lock:
            now = time.monotonic()
            self._tokens = (
                min(self.per_second, self._tokens + (now - self._at) * self.per_second) - count
            )
            self._at = now
            wait = -self._tokens / self.per_second if self._tokens < 0 else 0.0
        if wait:
            await asyncio.sleep(wait)


class _Throttle:
    """How many requests may be in flight, adjusted by how the server responds.

    Sixteen connections per file across sixteen files at once have run against e621's
    CDN without trouble, so that CDN is tolerant. That is a fact
    about one server at one time, though, and a fixed concurrency chosen to exploit it
    is a client that cannot be run anywhere else, nor on a bad day here.

    So concurrency is a ceiling rather than a constant: every 429 or 503 halves the
    permitted number in flight and every stretch of clean responses adds one back.
    Additive increase with multiplicative decrease, the same control shape used for the
    ingest batch size, and for the same reason -- repeated overshoot converges downward,
    which is the safe direction.

    With ``patience``, a 429 is waited out by every transfer together (:meth:`refused`):
    each time it is still refused the site gets a longer rest, up to ``longest_rest``
    seconds, and after ``patience`` seconds of nothing but refusals, with no file still
    coming, the throttle gives up, and no more requests are sent. Without it a 429 is one of a file's tries.
    """

    def __init__(
        self,
        ceiling: int,
        floor: int = 2,
        adaptive: bool = True,
        *,
        patience: float | None = None,
        first_rest: float = 0.5,
        longest_rest: float = 30.0,
        cancel: Cancellation = NEVER_CANCELLED,
        on_rest: Callable[[], None] | None = None,
    ) -> None:
        self.ceiling = max(1, ceiling)
        self.floor = max(1, min(floor, self.ceiling))
        self.limit = self.ceiling
        self.adaptive = adaptive
        self.backoffs = 0
        self.lowest = self.ceiling
        self._in_flight = 0
        self._resume_at = 0.0
        self._clean = 0
        self._cond: asyncio.Condition | None = None
        self.patient = adaptive and patience is not None
        self._patience = patience or 0.0
        self._first_rest = first_rest
        self._longest_rest = longest_rest
        self._cancel = cancel
        self._on_rest = on_rest
        #: Whether a 429 has been waited out in this run.
        self.refused_once = False
        #: Why no more requests are sent, or "" while they are.
        self.gave_up = ""
        # The 429s since the last clean answer, when they began, and the latest of all.
        self._refusals = 0
        self._refusing_since = 0.0
        self._refused_at = -math.inf
        # The transfers whose answer was clean and whose file is still coming.
        self._served: set[asyncio.Task[Any] | None] = set()

    def _condition(self) -> asyncio.Condition:
        # Created lazily so the throttle can be constructed outside a running loop.
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    async def __aenter__(self) -> _Throttle:
        cond = self._condition()
        while True:
            async with cond:
                await cond.wait_for(lambda: self._in_flight < self.limit or bool(self.gave_up))
                if self.gave_up:
                    raise _TerminalError(self.gave_up)
                delay = self._resume_at - time.monotonic()
                if delay <= 0 and not self._cancel.is_cancelled:
                    self._in_flight += 1
                    return self
                # The place this one was woken for is not taken: wake the next, which
                # would otherwise wait for a transfer to end when none is running.
                cond.notify()
            # Waiting out a Retry-After happens outside the lock so that finishing
            # requests can still release their slots.
            await sleep_unless_cancelled(delay, self._cancel)

    async def __aexit__(self, *exc: object) -> None:
        cond = self._condition()
        async with cond:
            self._in_flight -= 1
            if (task := asyncio.current_task()) in self._served:
                # The site was serving until now, however long ago it answered.
                self._served.discard(task)
                self._refusals = 0
            cond.notify()

    def say_resting(self) -> None:
        """Tell whoever watches that nothing is sent for now, at the site's wish."""
        if self._on_rest is not None:
            self._on_rest()

    async def penalise(self, retry_after: float | None) -> None:
        """The server pushed back: hold fewer connections open, and wait if told to. A wait
        longer than the save's longest never comes here: the save stops asking instead."""
        if not self.adaptive:
            return
        cond = self._condition()
        async with cond:
            self.backoffs += 1
            self.limit = max(self.floor, self.limit // 2)
            self.lowest = min(self.lowest, self.limit)
            self._clean = 0
            if retry_after:
                self._resume_at = max(self._resume_at, time.monotonic() + retry_after)

    async def refused(self, sent: float, retry_after: float | None, reason: str) -> bool:
        """A 429 to a request sent at ``sent`` (``time.monotonic()``): rest, then go on
        with fewer. Returns whether to ask again; False once the site has been given
        ``patience`` seconds and still refuses.

        The requests in flight together are refused together. They count as one refusal:
        halving once for each would fall to the floor at the first, and lengthen the rest
        as if the site had been asked again and again.
        """
        cond = self._condition()
        async with cond:
            self.refused_once = True
            if self.gave_up:
                return False
            if sent <= self._refused_at:
                return True
            now = time.monotonic()
            if not self._refusals:
                self._refusing_since = now
            self._refusals += 1
            self._refused_at = now
            self.backoffs += 1
            self.limit = max(self.floor, self.limit // 2)
            self.lowest = min(self.lowest, self.limit)
            self._clean = 0
            waited = now - self._refusing_since
            if waited >= self._patience and not self._served:
                self.gave_up = (
                    f"{reason}: the site kept refusing for {waited:.0f} seconds, so it was "
                    "asked for nothing more. Save again later to fetch the rest."
                )
                cond.notify_all()
                return False
            # What the site asked for, and never less than our own growing rest: a site
            # that says "0" and goes on refusing would otherwise be asked without pause.
            rest = min(self._longest_rest, self._first_rest * 2 ** min(self._refusals - 1, 30))
            self._resume_at = max(self._resume_at, now + max(rest, retry_after or 0.0))
        self.say_resting()
        return True

    async def reward(self) -> None:
        """A clean response. Recover one slot once enough of them have accumulated."""
        # Even one sent before the last refusal: a site that refuses at once and serves a
        # moment later is serving, and isn't given up on.
        self._refusals = 0
        self._served.add(asyncio.current_task())
        if not self.adaptive or self.limit >= self.ceiling:
            return
        cond = self._condition()
        async with cond:
            self._clean += 1
            if self._clean >= self.limit * 4:
                self.limit += 1
                self._clean = 0
                cond.notify()


async def sleep_unless_cancelled(seconds: float, cancel: Cancellation) -> None:
    """Sleep in short turns, so that a stop isn't kept waiting for a long pause. Raises
    :class:`_TerminalError` ("cancelled") once stopped."""
    until = time.monotonic() + seconds
    while True:
        if cancel.is_cancelled:
            raise _TerminalError("cancelled")
        left = until - time.monotonic()
        if left <= 0:
            return
        await asyncio.sleep(min(left, 0.25))


def _refuse_web_page(response: Any, target: Path) -> None:
    """A web page where a file was asked for is a refusal, not the file.

    Some hosts answer a request they will not serve with an HTML page and status 200:
    Gelbooru's CDN does for any request without its own site as the referrer, and a
    source link often leads to a login page. Saved under the post's name it would look
    like a download -- and with no file size to check against, nothing else would
    notice.
    """
    kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if kind in ("text/html", "application/xhtml+xml") and target.suffix.lower() not in (
        ".html",
        ".htm",
    ):
        raise _TerminalError(
            f"{response.status} the server sent a web page instead of the "
            "file (a login, hotlink-protection or error page)"
        )


def _is_transport_error(exc: BaseException) -> bool:
    """Whether an exception is a network problem rather than a bug on our side.

    Decided by module name so that ``aiohttp`` need not be imported to answer, and so
    a client error class we have not enumerated is still retried.
    """
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    return type(exc).__module__.split(".")[0] in {"aiohttp", "asyncio", "ssl", "socket"}


def _already_present(target: Path, expected: int | None, opts: DownloadOptions) -> int | None:
    """The size of an acceptable existing file, or None if it must be fetched.

    With ``file_size`` available this is a real check rather than a filename
    comparison: a file of the wrong length is corruption, not a completed download.
    """
    if not opts.skip_existing:
        return None
    try:
        size = target.stat().st_size
    except OSError:
        return None
    if size == 0:
        return None
    if expected is not None and opts.verify_size and size != expected:
        return None
    return size


def _resume_offset(part: Path, expected: int | None, opts: DownloadOptions) -> int:
    if not opts.resume:
        _unlink(part)
        return 0
    try:
        size = part.stat().st_size
    except OSError:
        return 0
    if expected is not None and size > expected:
        # Longer than the file is supposed to be, so it is not a prefix of it.
        _unlink(part)
        return 0
    return size


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:  # gone already, or held: nothing to clean
        pass


def _join_segments(part: Path, segments: list[_Segment]) -> int:
    """Concatenate the segment files in order. Blocking: call it on a thread."""
    with open(part, "wb") as out:
        for seg in segments:
            with open(seg.path, "rb") as chunk:
                shutil.copyfileobj(chunk, out, 1 << 20)
    return part.stat().st_size
