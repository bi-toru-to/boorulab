"""One large file from one address to the disk, on one connection: resumed where an
earlier try stopped, kept to the hosts it may come from, and checked before it takes
its name.

This is for a file the size of a site's posts export (2 GB), which the downloader of
posts' files is not: that one runs many small transfers at once and may split a large
one over several connections, and a site that publishes its exports asks for neither.

What an earlier try left is a ``NAME.part`` beside the target, with a ``NAME.part.json``
saying which file it is a part of: the address, the size and the checksum the caller
gave, and the server's own tag for the file. A part is carried on only while those
still hold, and only when one of them can tell: a checksum to check the whole file
against, or a tag the server is held to. A site replaces an export under the same name
each day, and a part of yesterday's file joined to today's would be neither.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import time
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any, Callable, Mapping

from .. import site_waits
from ..events import NEVER_CANCELLED, Cancellation
from ..paths import ensure_dirs
from .files import (
    _CHUNK,
    _GONE,
    _RETRYABLE,
    _is_transport_error,
    _refuse_web_page,
    _RetryableError,
    _TerminalError,
    _unlink,
    asked_wait,
)

__all__ = ["FetchError", "Fetched", "WantedFile", "fetch_file"]

_REDIRECTS = frozenset({301, 302, 303, 307, 308})


@dataclass(frozen=True, slots=True)
class WantedFile:
    """A file to fetch, and what is known of it beforehand."""

    url: str
    target: Path
    #: Its size in bytes, where known: checked before the transfer and after.
    size: int | None = None
    #: Its checksum in lower-case hex, where known: checked after.
    checksum: str | None = None
    checksum_kind: str = "sha256"
    #: Hosts a redirect may lead to, besides the address's own.
    hosts: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Fetched:
    """What one :func:`fetch_file` did."""

    #: Bytes this call fetched.
    written: int
    #: Bytes of an earlier try's part that were kept.
    resumed: int
    #: Whether an earlier try's part was dropped: it was of another file.
    restarted: bool


class FetchError(Exception):
    """The file could not be fetched, or what came is not the file.

    ``changed`` says the file there is not the one described: another size, or another
    checksum. A site that has just replaced it answers so.
    """

    def __init__(self, reason: str, *, changed: bool = False) -> None:
        super().__init__(reason)
        self.changed = changed


class _ChangedError(Exception):
    """The file at the address is not the one the caller described."""


def part_of(target: Path) -> Path:
    """Where the part of the file that goes to ``target`` is kept until it is whole."""
    return target.with_name(target.name + ".part")


def _mark_of(part: Path) -> Path:
    return part.with_name(part.name + ".json")


def _read_mark(part: Path) -> dict[str, Any]:
    try:
        mark = json.loads(_mark_of(part).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return mark if isinstance(mark, dict) else {}


def _write_mark(part: Path, wanted: WantedFile, etag: str | None) -> None:
    mark = {"url": wanted.url, "size": wanted.size, "checksum": wanted.checksum, "etag": etag}
    _mark_of(part).write_text(json.dumps(mark), encoding="utf-8")


def _begin(part: Path, wanted: WantedFile) -> tuple[str | None, bool]:
    """Keep or drop what an earlier try left. Returns the server's tag for the file the
    part is of, and whether a part was dropped."""
    mark = _read_mark(part)
    same = bool(mark) and all(
        mark.get(key) == value
        for key, value in (
            ("url", wanted.url),
            ("size", wanted.size),
            ("checksum", wanted.checksum),
        )
    )
    had = part.is_file() and part.stat().st_size > 0
    too_long = had and wanted.size is not None and part.stat().st_size > wanted.size
    if same and not too_long:
        etag = mark.get("etag")
        return (etag if isinstance(etag, str) else None), False
    _unlink(part)
    _write_mark(part, wanted, None)
    return None, had


def _size_of(part: Path) -> int:
    try:
        return part.stat().st_size
    except OSError:
        return 0


def _strong(etag: str | None) -> str | None:
    """A tag a server compares byte for byte, which is the only kind a resumed transfer
    may be held to (RFC 9110, If-Range)."""
    if not etag or etag.startswith("W/") or not etag.startswith('"'):
        return None
    return etag


def _whole_number(text: str | None) -> int | None:
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def _total_of(response: Any) -> int | None:
    """The whole file's size, as this answer gives it."""
    if response.status == HTTPStatus.PARTIAL_CONTENT:
        total = (response.headers.get("Content-Range") or "").rpartition("/")[2]
        return _whole_number(total) if total.strip().isdigit() else None
    if response.headers.get("Content-Encoding"):
        return None  # the length is of the encoded body, not the file
    return _whole_number(response.headers.get("Content-Length"))


def _range_start(response: Any) -> int | None:
    text = response.headers.get("Content-Range") or ""
    first = text.removeprefix("bytes").strip().partition("-")[0]
    return int(first) if first.isdigit() else None


def _next_address(current: Any, response: Any, allowed: frozenset[str]) -> Any:
    """Where a redirect leads, if it may be followed: https, to a host named."""
    from yarl import URL

    location = response.headers.get("Location")
    if not location:
        raise _TerminalError(f"{response.status} a redirect to nowhere")
    try:
        target = current.join(URL(location))
    except ValueError:
        raise _TerminalError(f"{response.status} a redirect to no address") from None
    host = (target.host or "").lower()
    if host not in allowed:
        raise _TerminalError(
            f"redirected to {host or '?'}, which is not a host this file may be on"
        )
    if target.scheme != "https" and not (target.scheme == current.scheme and host == current.host):
        raise _TerminalError("redirected off https")
    return target


def _digest(path: Path, kind: str) -> str:
    digest = hashlib.new(kind)
    with open(path, "rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def _told_to_wait(reason: str, seconds: float) -> _TerminalError:
    """The error for a host that asked for a longer wait than the caller's longest."""
    return _TerminalError(
        f"{reason}: the site asked for no more requests until {site_waits.clock(seconds)}. "
        "Try again after that"
    )


def _pushed_back(response: Any, longest: float) -> _RetryableError | _TerminalError:
    """The error for an answer worth another try, unless the host asked for a longer wait
    than ``longest``. What it asked for is remembered for every request to it."""
    after = asked_wait(response.headers)
    reason = f"{response.status} {response.reason}"
    if after and response.status in site_waits.HOLDING:
        site_waits.hold(response.url, after, response.status)
    if after and after > longest:
        return _told_to_wait(reason, after)
    return _RetryableError(reason, retry_after=after)


async def _sleep(seconds: float, cancel: Cancellation) -> None:
    """Sleep in turns of a second at most, so that a stop isn't kept waiting."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        cancel.check()
        await asyncio.sleep(min(left, 1.0))


async def _until_free(url: Any, longest: float, cancel: Cancellation) -> None:
    """Wait until ``url``'s host may be asked, whichever request was told to wait. One that
    is to be left alone for longer than ``longest`` isn't waited for."""
    while (held := site_waits.left(url)).seconds:
        if held.seconds > longest:
            raise _told_to_wait(f"{held.status} {HTTPStatus(held.status).phrase}", held.seconds)
        await _sleep(held.seconds, cancel)


async def _once(
    session: Any,
    wanted: WantedFile,
    part: Path,
    etag: str | None,
    headers: Mapping[str, str],
    cancel: Cancellation,
    progress: Callable[[int], None],
    max_redirects: int,
    max_retry_after: float,
) -> int:
    """One request for the rest of the file, written to ``part``. Returns the bytes of
    the part it carried on from: 0 when the file came from its first byte."""
    from yarl import URL

    start = _size_of(part)
    sent = dict(headers)
    held = _strong(etag)
    if start and wanted.checksum is None and held is None:
        # Nothing would tell a part of the old file from the rest of a new one: no
        # checksum to check the whole against, no tag to hold the server to.
        start = 0
    if start:
        sent["Range"] = f"bytes={start}-"
        if held is not None:
            sent["If-Range"] = held
    current = URL(wanted.url)
    allowed = frozenset({(current.host or "").lower(), *wanted.hosts})
    for _ in range(max_redirects + 1):
        await _until_free(current, max_retry_after, cancel)
        async with session.get(current, headers=sent, allow_redirects=False) as response:
            code = response.status
            if code in _REDIRECTS:
                current = _next_address(current, response, allowed)
                continue
            if code in _GONE:
                raise _TerminalError(f"{code} not found")
            if code in _RETRYABLE:
                raise _pushed_back(response, max_retry_after)
            if code == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE:
                # The part is at least as long as the file there: it is of another.
                _unlink(part)
                raise _RetryableError("416 range not satisfiable, starting over")
            if code >= HTTPStatus.BAD_REQUEST:
                raise _TerminalError(f"{code} {response.reason}")
            _refuse_web_page(response, wanted.target)
            total = _total_of(response)
            if wanted.size is not None and total is not None and total != wanted.size:
                raise _ChangedError(f"the file there is {total:,} bytes, not {wanted.size:,}")
            resuming = code == HTTPStatus.PARTIAL_CONTENT and start > 0
            if resuming and _range_start(response) != start:
                _unlink(part)
                raise _RetryableError("the server answered another range, starting over")
            if not resuming:
                # The whole file, from its first byte: a first request, a server that
                # takes no Range, or one whose file is no longer the part's.
                start = 0
                _write_mark(part, wanted, response.headers.get("ETag"))
            kept = start
            progress(start)
            with open(part, "ab" if resuming else "wb") as handle:
                async for chunk in response.content.iter_chunked(_CHUNK):
                    handle.write(chunk)
                    start += len(chunk)
                    progress(start)
                    cancel.check()  # the part stays, for the next try to carry on
            return kept
    raise _TerminalError("too many redirects")


async def fetch_file(
    session: Any,
    wanted: WantedFile,
    *,
    headers: Mapping[str, str] | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    progress: Callable[[int], None] | None = None,
    max_retries: int = 5,
    backoff_base: float = 2.0,
    backoff_max: float = 60.0,
    max_retry_after: float = 300.0,
    max_redirects: int = 5,
) -> Fetched:
    """Fetch ``wanted`` with ``session`` (an aiohttp session), carrying on from what an
    earlier try left where that is still a part of the same file.

    ``headers`` go with every request. ``progress`` is called with the bytes of the
    file on disk so far, as they grow; it starts again from 0 when the transfer does.
    A stop (``cancel``) raises :class:`~boorulab.errors.Cancelled` and leaves the part.

    A host that asks for time (``Retry-After``) is not asked again before then: up to
    ``max_retry_after`` seconds are waited out, and for longer a FetchError says until
    when, at once, and leaves the part.

    Raises :class:`FetchError` when the file cannot be had, with ``changed`` set when
    what is there is not the file described: the part is then removed.
    """
    target = wanted.target
    ensure_dirs(target.parent)
    part = part_of(target)
    etag, restarted = _begin(part, wanted)
    resumed = _size_of(part)
    report = progress or (lambda done: None)
    reason = ""
    for attempt in range(max_retries + 1):
        cancel.check()
        if wanted.size is not None and _size_of(part) == wanted.size:
            break  # an earlier try wrote it all, and stopped before the check
        suggested: float | None = None
        try:
            kept = await _once(
                session,
                wanted,
                part,
                etag,
                headers or {},
                cancel,
                report,
                max_redirects,
                max_retry_after,
            )
            resumed = min(resumed, kept)
            break
        except _ChangedError as exc:
            _unlink(part)
            _unlink(_mark_of(part))
            raise FetchError(str(exc), changed=True) from None
        except _TerminalError as exc:
            raise FetchError(str(exc)) from None
        except _RetryableError as exc:
            reason, suggested = str(exc), exc.retry_after
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- classified, then reported
            if not _is_transport_error(exc):
                raise
            reason = f"{type(exc).__name__}: {exc}"
        etag = _read_mark(part).get("etag") if part.exists() else None
        if attempt == max_retries:
            raise FetchError(reason or "retries exhausted")
        delay = (
            suggested
            if suggested is not None
            else min(backoff_max, backoff_base * (2**attempt)) * (0.5 + random.random())  # noqa: S311 -- jitter
        )
        await _sleep(delay, cancel)

    size = _size_of(part)
    wrong = ""
    if wanted.size is not None and size != wanted.size:
        wrong = f"got {size:,} bytes, expected {wanted.size:,}"
    elif wanted.checksum is not None:
        got = await asyncio.to_thread(_digest, part, wanted.checksum_kind)
        if got != wanted.checksum:
            wrong = f"its {wanted.checksum_kind} is {got}, expected {wanted.checksum}"
    if wrong:
        _unlink(part)
        _unlink(_mark_of(part))
        raise FetchError(wrong, changed=True)
    os.replace(part, target)
    _unlink(_mark_of(part))
    return Fetched(written=max(0, size - resumed), resumed=resumed, restarted=restarted)
