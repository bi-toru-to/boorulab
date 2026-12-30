"""One HTTP session's worth of downloading, shared by the worker tasks: retries with
backoff, resumed and split transfers, and the size check before a file takes its name.

A host that asks for time (``Retry-After``) gets it: no request leaves for one that is
held (:mod:`boorulab.site_waits`), whichever download of this process it told.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import random
import time
from http import HTTPStatus
from pathlib import Path
from typing import AbstractSet, Any, Mapping, NoReturn
from urllib.parse import urlsplit

from .. import site_waits
from ..errors import Cancelled
from ..events import Cancellation
from ..filehash import md5_of_file
from ..options import DownloadOptions
from ..paths import ensure_dirs
from .files import (
    _CHUNK,
    _GONE,
    _RETRYABLE,
    _already_present,
    _HeldError,
    _is_transport_error,
    _Item,
    _join_segments,
    _RefusedError,
    _refuse_web_page,
    _resume_offset,
    _RetryableError,
    _Segment,
    _Rate,
    _TerminalError,
    _Throttle,
    _unlink,
    asked_wait,
    sleep_unless_cancelled,
)
from .report import ANOTHER_FILE, UNVERIFIED, _Outcome
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    import aiohttp


class _Fetcher:
    """One HTTP session's worth of downloading, shared by the worker tasks."""

    def __init__(
        self,
        session: Any,
        options: DownloadOptions,
        cancel: Cancellation,
        throttle: _Throttle | None = None,
        cdn: tuple[str, Mapping[str, str]] | None = None,
        replaceable: AbstractSet[int] | bool = frozenset(),
        ask: Any = None,
    ) -> None:
        self.session = session
        #: The site's own way to a file's address, asked for each post still to fetch.
        self.ask = ask
        self.opts = options
        # Whose file of the wrong size may be fetched again over: True for a folder that
        # is BooruLab's own (a cache), else the posts the folder's ledger says it saved.
        self.replaceable = replaceable
        self.cancel = cancel
        self.bytes_downloaded = 0
        # One address on each host the site's own way has led to (see _nothing_to_ask).
        self._led_to: dict[str, str] = {}
        # The site's CDN and the headers it wants -- sent there and nowhere else, so a
        # source link on another host never receives them.
        self._cdn_prefix = (cdn[0].rstrip("/") + "/") if cdn and cdn[1] else ""
        self._cdn_headers = dict(cdn[1]) if cdn else {}
        self.throttle = throttle or _Throttle(
            options.concurrency,
            floor=options.min_concurrency,
            adaptive=options.adaptive_concurrency,
        )
        self.rate = _Rate(options.max_speed) if options.max_speed else None

    async def _md5_mismatch(self, path: Path, item: _Item) -> str:
        """Why the finished file is not the site's -- or "" when it is, or nothing can
        be checked. Read on a thread: hashing is blocking file IO."""
        if not self.opts.verify_md5 or not item.expected_md5 or not item.md5_must_match:
            return ""
        got = await asyncio.to_thread(md5_of_file, path)
        return (
            ""
            if got == item.expected_md5
            else f"md5 mismatch: got {got}, expected {item.expected_md5}"
        )

    async def _someone_elses(self, path: Path, item: _Item) -> bool:
        """Whether a file already at this post's name is another picture, found by its
        md5 (``check_existing_md5``). Only for the site's own originals, whose md5 is
        known; otherwise nothing can be told, and the file is kept as before."""
        if not self.opts.check_existing_md5 or not item.expected_md5 or not item.md5_must_match:
            return False
        return await asyncio.to_thread(md5_of_file, path) != item.expected_md5

    async def _unverified(self, path: Path, item: _Item) -> str:
        """For another host's copy: why it is not known to be the site's file, or ""."""
        if item.md5_must_match or not self.opts.verify_md5:
            return ""
        if not item.expected_md5:
            return UNVERIFIED + "the site publishes no md5 to check it against"
        got = await asyncio.to_thread(md5_of_file, path)
        if got == item.expected_md5:
            return ""
        return (
            UNVERIFIED + f"another host's copy; its md5 {got} is not the site's {item.expected_md5}"
        )

    async def _in_the_way(self, target: Path, item: _Item) -> _Outcome | None:
        """What happens to this post when a file of the wrong size already holds the name
        it would be saved under, or None when the download may go ahead.

        A file there isn't known to be this post's -- :func:`_already_present` turned it
        down -- and replacing it can't be undone, so it is kept and the post reported as
        failed. It is replaced only when ``skip_existing`` is off, when it is BooruLab's own
        (a cache, or a post the folder's ledger says an earlier run saved there: a file
        since resized, say), or when it is empty. Its md5, where the site gives one, can
        still show it is this post's file under a stale size: then it is kept as saved.
        """
        if (
            not self.opts.skip_existing
            or self.replaceable is True
            or (self.replaceable and item.post_id in self.replaceable)
            or not _has_content(target)
        ):
            return None
        if (
            item.expected_md5
            and item.md5_must_match
            and await asyncio.to_thread(md5_of_file, target) == item.expected_md5
        ):
            return _Outcome(item.post_id, "skipped", str(target), target.stat().st_size, "", "")
        return _Outcome(
            item.post_id,
            "failed",
            "",
            0,
            "",
            f"{ANOTHER_FILE}{target} isn't this post's file (it is {target.stat().st_size:,} "
            f"bytes, the post's is {item.expected_size or 0:,}); it was left as it is. Move it "
            "away to save this post there, or turn off skip_existing to replace it.",
        )

    async def _here_already(self, item: _Item) -> _Outcome | None:
        """The outcome of a post whose file, or another picture under its name, is on the
        disk; None when it is still to fetch."""
        for path in item.paths:
            existing = _already_present(Path(path), item.expected_size, self.opts)
            if existing is not None:
                if await self._someone_elses(Path(path), item):
                    return _Outcome(
                        item.post_id,
                        "failed",
                        "",
                        0,
                        "",
                        f"{ANOTHER_FILE}{path} is another picture; it was left as it is. "
                        "Move it away to save this post there.",
                    )
                return _Outcome(item.post_id, "skipped", path, existing, "", "")
        return None

    async def handle(self, item: _Item) -> _Outcome:
        here = await self._here_already(item)
        if here is not None:
            return here

        if self.throttle.gave_up:
            return _Outcome(item.post_id, "failed", "", 0, "", self.throttle.gave_up)

        if self.ask is not None:
            stopped = self._nothing_to_ask()
            if stopped:
                return _Outcome(item.post_id, "failed", "", 0, "", stopped)
            # Asked only now: a file already here costs the site no request, and an
            # address that stops working is used while it works.
            try:
                found = await self.ask(item)
            except Cancelled:
                if not self.cancel.is_cancelled:
                    raise
                # The save was stopped while the site was being asked: the post was
                # stopped, not failed, as one stopped while its file comes is.
                return _Outcome(item.post_id, "cancelled", "", 0, "", "cancelled")
            if found is not None:
                item.urls = found
                self._led_to.update((urlsplit(url).netloc, url) for url in found)
        if not item.urls:
            return _Outcome(item.post_id, "missing", "", 0, "", item.no_url)

        last_reason = "no url available"
        last_url = ""
        gone_everywhere = True
        for index, url in enumerate(item.urls):
            if self.cancel.is_cancelled:
                return _Outcome(item.post_id, "cancelled", "", 0, url, "cancelled")
            last_url = url
            target = Path(item.paths[min(index, len(item.paths) - 1)])
            in_the_way = await self._in_the_way(target, item)
            if in_the_way is not None:
                return in_the_way
            ensure_dirs(target.parent)
            status, nbytes, reason = await self._fetch_with_retries(url, target, item)
            if status == "ok":
                self.bytes_downloaded += nbytes
                return _Outcome(
                    item.post_id,
                    "ok",
                    target.as_posix(),
                    nbytes,
                    url,
                    await self._unverified(target, item),
                )
            if reason == "cancelled" or self.cancel.is_cancelled:
                # A transfer stopped by the user is not a failure, and reporting it as
                # one would tell them to investigate a post that is perfectly fine.
                # Its .part file is still on disk, so the next run continues it.
                return _Outcome(item.post_id, "cancelled", "", 0, url, "cancelled")
            last_reason = reason
            if not reason.startswith(("404", "410")):
                gone_everywhere = False

        return _Outcome(
            item.post_id,
            "missing" if gone_everywhere else "failed",
            "",
            0,
            last_url,
            last_reason,
        )

    # -- parallel segments ---------------------------------------------------------

    def _segments(self, target: Path, size: int | None) -> list[_Segment]:
        """How to cut this file into concurrently-fetchable byte ranges.

        Empty when splitting does not apply: too small, size unknown, disabled, or a
        single-connection ``.part`` from an earlier run is already waiting to resume.
        Keeping those two states disjoint is what stops the split and unsplit resume
        paths from ever looking at each other's files.

        Once the site has said "too many requests" nothing more is cut up, as each part
        is a request of its own; a file already begun in parts is finished in them.
        """
        if self.opts.split_large_files < 2 or size is None:
            return []
        if size < 2 * self.opts.min_split_size:
            return []
        if target.with_name(target.name + ".part").exists():
            return []

        count = min(self.opts.split_large_files, size // self.opts.min_split_size)
        if count < 2:
            return []
        span = -(-size // count)  # ceil, so the last segment is the short one
        segments = []
        for index in range(count):
            start = index * span
            if start >= size:
                break
            end = min(start + span, size) - 1
            segments.append(
                _Segment(
                    index=index,
                    start=start,
                    end=end,
                    path=target.with_name(f"{target.name}.p{index}"),
                )
            )
        if self.throttle.refused_once and not any(seg.path.exists() for seg in segments):
            return []
        return segments

    async def _fetch_split(
        self, url: str, target: Path, item: _Item, segments: list[_Segment]
    ) -> tuple[str, int, str]:
        """Fetch several byte ranges at once, then join them.

        Each segment is its own file, which costs one extra pass over the bytes to
        concatenate but buys per-segment resume for free: a segment file's length is
        exactly how far that range got, so an interrupted split download continues
        where it stopped rather than starting again.
        """
        file = self._name_of(item)
        results = await asyncio.gather(*(self._fetch_segment(url, seg, file) for seg in segments))
        written = sum(count for _, count, _ in results)
        for ok, _, reason in results:
            if not ok:
                if reason == "no-range":
                    # The server will not serve ranges, so splitting is impossible
                    # here. Clear the fragments and let the caller fall back.
                    for seg in segments:
                        _unlink(seg.path)
                return "no-range" if reason == "no-range" else "failed", written, reason

        part = target.with_name(target.name + ".part")
        # On a thread, not in the event loop. Joining is hundreds of megabytes of
        # blocking file IO, and doing it inline stalls every other transfer in the
        # process -- measured, it turned a 14s batch into 22-27s and made splitting a
        # net loss rather than a win.
        total = await asyncio.to_thread(_join_segments, part, segments)
        if self.opts.verify_size and item.expected_size is not None and total != item.expected_size:
            _unlink(part)
            for seg in segments:
                _unlink(seg.path)
            return (
                "failed",
                written,
                f"size mismatch after joining: got {total:,}, expected {item.expected_size:,}",
            )
        wrong = await self._md5_mismatch(part, item)
        if wrong:
            _unlink(part)
            for seg in segments:
                _unlink(seg.path)
            return "failed", written, wrong

        os.replace(part, target)
        for seg in segments:
            _unlink(seg.path)
        return "ok", written, ""

    @staticmethod
    def _segment_on_disk(seg: _Segment) -> int:
        """How far a segment has got: its file's length, never a count kept beside it. A
        transfer cut off by the network has written bytes it never reported; resuming
        from a count would ask for them again and append them twice, and the joined file
        would come out too long. One longer than its range -- written for other
        boundaries (a run that split the file into another number of parts) or past
        them -- holds bytes that are not this range's: it starts again."""
        try:
            have = seg.path.stat().st_size
        except OSError:
            return 0
        if have > seg.length:
            _unlink(seg.path)
            return 0
        return have

    async def _fetch_segment(self, url: str, seg: _Segment, file: str) -> tuple[bool, int, str]:
        wanted = seg.length
        have = self._segment_on_disk(seg)
        if have == wanted:
            return True, 0, ""

        written = 0
        reason = "not attempted"
        attempt = 0
        while True:
            if self.cancel.is_cancelled:
                return False, written, "cancelled"
            suggested: float | None = None
            try:
                _, reason = await self._segment_once(url, seg, have, file)
            except _RefusedError:
                continue  # the throttle holds the next request until the rest is over
            except _HeldError as exc:
                await self._wait_out(exc.seconds)
                continue
            except _RetryableError as exc:
                reason = str(exc)
                suggested = exc.retry_after
            except _TerminalError as exc:
                return False, written, str(exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if not _is_transport_error(exc):
                    return False, written, f"{type(exc).__name__}: {exc}"
                reason = f"{type(exc).__name__}: {exc}"
            # What reached the disk, the bytes of an attempt cut off partway included.
            now = self._segment_on_disk(seg)
            written += max(now - have, 0)
            have = now
            if have == wanted:
                return True, written, ""
            if reason == "no-range":
                return False, written, "no-range"
            if attempt >= self.opts.max_retries:
                return False, written, reason
            await self._before_retry(attempt, suggested)
            attempt += 1

    def _headers(self, url: str, extra: dict[str, str]) -> dict[str, str]:
        if self._cdn_prefix and url.startswith(self._cdn_prefix):
            return {**self._cdn_headers, **extra}
        return extra

    async def _segment_once(self, url: str, seg: _Segment, have: int, file: str) -> tuple[int, str]:
        headers = self._headers(url, {"Range": f"bytes={seg.start + have}-{seg.end}"})
        async with self.throttle:
            sent = time.monotonic()
            return await self._read_segment(url, seg, headers, sent, file, append=have > 0)

    async def _read_segment(
        self,
        url: str,
        seg: _Segment,
        headers: dict[str, str],
        sent: float,
        file: str,
        *,
        append: bool,
    ) -> tuple[int, str]:
        async with self._get(url, headers, file) as response:
            code = response.status
            if code in _GONE:
                raise _TerminalError(f"{code} not found")
            if code in _RETRYABLE:
                await self._pushed_back(response, sent, file)
            if code != 206:
                # 200 means the server ignored Range and is sending the whole file;
                # writing that into a segment would corrupt the join.
                return 0, "no-range"
            _refuse_web_page(response, seg.path)

            await self._answered(response)
            written = 0
            with open(seg.path, "ab" if append else "wb") as handle:
                async for chunk in response.content.iter_chunked(_CHUNK):
                    handle.write(chunk)
                    written += len(chunk)
                    if self.rate:
                        await self.rate.take(len(chunk))
                    if self.cancel.is_cancelled:
                        return written, "cancelled"
        return written, ""

    async def _fetch_with_retries(
        self, url: str, target: Path, item: _Item
    ) -> tuple[str, int, str]:
        segments = self._segments(target, item.expected_size)
        if segments:
            status, written, reason = await self._fetch_split(url, target, item, segments)
            if status != "no-range":
                return status, written, reason
            # Fall through to the single-connection path below.

        part = target.with_name(target.name + ".part")
        reason = ""
        attempt = 0
        while True:
            if self.cancel.is_cancelled:
                return "failed", 0, "cancelled"
            suggested: float | None = None
            try:
                return await self._fetch_once(url, target, part, item)
            except _RefusedError:
                continue  # the throttle holds the next request until the rest is over
            except _HeldError as exc:
                await self._wait_out(exc.seconds)
                continue
            except _RetryableError as exc:
                reason = str(exc)
                suggested = exc.retry_after
            except _TerminalError as exc:
                return "failed", 0, str(exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - classified, then reported
                if not _is_transport_error(exc):
                    return "failed", 0, f"{type(exc).__name__}: {exc}"
                reason = f"{type(exc).__name__}: {exc}"
            if attempt >= self.opts.max_retries:
                return "failed", 0, reason or "retries exhausted"
            await self._before_retry(attempt, suggested)
            attempt += 1

    # -- what a host asked for -----------------------------------------------------

    def _name_of(self, item: _Item) -> str:
        """The post's file by a name that stays the same from one download to the next,
        which its address need not: a site may hand out a new one each time."""
        return f"{self.opts.cdn.variant} {item.post_id}"

    def _get(self, url: str, headers: dict[str, str], file: str) -> Any:
        """The request for ``url``. Whether its host may be asked is looked up as it leaves:
        a file may have waited long for its place, and its host asked for time meanwhile, and
        a redirect may lead to another host."""

        async def not_while_held(request: Any, handler: Any) -> Any:
            held = site_waits.left(request.url, file)
            if held.seconds > self.opts.max_retry_after:
                raise _TerminalError(_told_to_wait(held))
            if held.seconds:
                raise _HeldError(held.seconds)
            return await handler(request)

        return self.session.get(url, headers=headers, middlewares=(not_while_held,))

    async def _wait_out(self, seconds: float) -> None:
        """Wait for a host another download was told to leave alone. No place among the
        transfers is held meanwhile, since the others may lead to other hosts."""
        self.throttle.say_resting()
        with contextlib.suppress(_TerminalError):
            await sleep_unless_cancelled(seconds, self.cancel)

    def _nothing_to_ask(self) -> str:
        """Why no more file addresses are asked for, or "" while they are: every host they
        have led to is to be left alone for longer than this save waits, so the site's API
        would be asked for addresses that can't be used."""
        held = [site_waits.left(url) for url in self._led_to.values()]
        if not held or min(h.seconds for h in held) <= self.opts.max_retry_after:
            return ""
        return _told_to_wait(min(held))

    async def _answered(self, response: aiohttp.ClientResponse) -> None:
        """A clean answer: the host is serving."""
        site_waits.served(response.url)
        await self.throttle.reward()

    async def _before_retry(self, attempt: int, suggested: float | None) -> None:
        """Wait before a file's next try. The server's own instruction beats our guess; one
        longer than this save waits never comes here (:meth:`_pushed_back`). A stop ends
        the wait; the caller sees it before it tries again. "Try again in 0 seconds" still
        gets our own wait: the try before it has just failed."""
        delay = suggested if suggested else self._backoff(attempt)
        with contextlib.suppress(_TerminalError):
            await sleep_unless_cancelled(delay, self.cancel)

    async def _pushed_back(
        self, response: aiohttp.ClientResponse, sent: float, file: str
    ) -> NoReturn:
        """Raise for an answer worth another try, telling the throttle first."""
        after = asked_wait(response.headers)
        reason = f"{response.status} {response.reason}"
        if after and after > self.opts.max_retry_after:
            await self._stop_asking(response, after, sent, file)
        if after and response.status in site_waits.HOLDING:
            site_waits.hold(response.url, after, response.status)
        if response.status == HTTPStatus.TOO_MANY_REQUESTS and self.throttle.patient:
            if await self.throttle.refused(sent, after, reason):
                raise _RefusedError(reason)
            raise _TerminalError(self.throttle.gave_up)
        await self.throttle.penalise(after)
        raise _RetryableError(reason, retry_after=after)

    async def _stop_asking(
        self, response: aiohttp.ClientResponse, after: float, sent: float, file: str
    ) -> NoReturn:
        """Raise for an answer that asks for a longer wait than this save's longest: the file
        isn't tried again, and with a 429 nothing else on its host is asked for either.

        A 503 may be about one broken file, and a save that stopped for it could never get
        past it: the host is held once it has refused several one after another
        (:func:`~boorulab.site_waits.hold_file`). Any other status is about this request.
        """
        code = response.status
        if code == HTTPStatus.TOO_MANY_REQUESTS:
            site_waits.hold(response.url, after, code)
            raise _TerminalError(_told_to_wait(site_waits.Held(after, code)))
        await self.throttle.penalise(None)
        held = site_waits.Held(after, code, whole_host=False)
        if code in site_waits.HOLDING:
            site_waits.hold_file(response.url, file, after, code, sent)
            held = site_waits.left(response.url, file)
        raise _TerminalError(_told_to_wait(held))

    def _backoff(self, attempt: int) -> float:
        """Exponential, with jitter so a burst of failures does not retry in lockstep."""
        delay = min(self.opts.backoff_max, self.opts.backoff_base * (2**attempt))
        return delay * (0.5 + random.random())  # noqa: S311 -- backoff jitter, not a secret

    async def _fetch_once(
        self, url: str, target: Path, part: Path, item: _Item
    ) -> tuple[str, int, str]:
        start = _resume_offset(part, item.expected_size, self.opts)
        if start and item.expected_size is not None and start == item.expected_size:
            # A previous run wrote the whole file but was killed before the rename.
            wrong = await self._md5_mismatch(part, item)
            if wrong:
                _unlink(part)
                raise _RetryableError(wrong)
            os.replace(part, target)
            return "ok", 0, ""

        headers = self._headers(url, {"Range": f"bytes={start}-"} if start else {})
        async with self.throttle:
            sent = time.monotonic()
            async with self._get(url, headers, self._name_of(item)) as response:
                await self._check_status(response, part, target, sent, self._name_of(item))
                await self._answered(response)
                resuming = response.status == HTTPStatus.PARTIAL_CONTENT and start > 0
                if start and not resuming:
                    # The server ignored Range and is sending the whole file again.
                    start = 0
                declared = response.headers.get("Content-Length")
                written = await self._stream(response, part, append=resuming)

        total = start + written
        expected = item.expected_size
        if expected is None and not resuming:
            expected = _whole_number(declared)
        if self.opts.verify_size and expected is not None and total != expected:
            _unlink(part)
            raise _RetryableError(f"size mismatch: got {total:,}, expected {expected:,}")
        # A corrupt transfer is fetched again; one the site itself serves wrong fails
        # once the tries run out, rather than being kept.
        wrong = await self._md5_mismatch(part, item)
        if wrong:
            _unlink(part)
            raise _RetryableError(wrong)

        os.replace(part, target)
        return "ok", written, ""

    async def _check_status(
        self, response: aiohttp.ClientResponse, part: Path, target: Path, sent: float, file: str
    ) -> None:
        """Raise for a response that is not the file: gone, to be retried, or refused."""
        code = response.status
        if code in _GONE:
            await self._answered(response)
            raise _TerminalError(f"{code} not found")
        if code in _RETRYABLE:
            await self._pushed_back(response, sent, file)
        if code == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE:
            # The part file is at least as long as the resource, so it belongs to a
            # different (older, larger) file. Start over rather than trusting it.
            _unlink(part)
            raise _RetryableError("416 range not satisfiable, restarting")
        if code >= HTTPStatus.BAD_REQUEST:
            raise _TerminalError(f"{code} {response.reason}")
        _refuse_web_page(response, target)

    async def _stream(self, response: aiohttp.ClientResponse, part: Path, *, append: bool) -> int:
        """Write the body to ``part``; returns the bytes written."""
        written = 0
        with open(part, "ab" if append else "wb") as handle:
            async for chunk in response.content.iter_chunked(_CHUNK):
                handle.write(chunk)
                written += len(chunk)
                if self.rate:
                    await self.rate.take(len(chunk))
                if self.cancel.is_cancelled:
                    # Leave the .part alone; the next run resumes from here.
                    raise _TerminalError("cancelled")
        return written


def _told_to_wait(held: site_waits.Held) -> str:
    """The reason a file is reported with when its host asked for a longer wait than the
    save's longest."""
    said = f"{held.status} {_phrase(held.status)}".rstrip()
    when = site_waits.clock(held.seconds)
    if held.whole_host:
        return (
            f"{said}: the site asked for no more requests until {when}, so it was asked for "
            "nothing more. Save again after that to fetch the rest."
        )
    return (
        f"{said}: the site asked for this file not to be asked for again until {when}. "
        "Save again after that to fetch it."
    )


def _phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:  # one of a server's own
        return ""


def _has_content(path: Path) -> bool:
    """Whether a non-empty file is at ``path``: an empty one holds nothing to lose."""
    try:
        return path.stat().st_size > 0
    except OSError:  # nothing there, or nothing readable: no file of the user's to keep
        return False


def _whole_number(text: str | None) -> int | None:
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None
