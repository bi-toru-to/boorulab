"""What each host asked for with ``Retry-After``, remembered for the whole process: until
when it wants no more requests.

A site that says "come back in an hour" says it to the client, not to the one search or
file it answered. The app's next search, a save beside a fetch and the thumbnails of the
next scroll are all that client, so they look here before they ask, and none of them asks
again before the time the site named.

Two answers are about the host: 429, "too many requests" (RFC 6585), and 503, "service
unavailable" (RFC 9110, 10.2.3); see :data:`HOLDING`. A file server may also say 503 of
one broken file, so a refused file can be held by itself (:func:`hold_file`), and its host
only once :data:`IN_A_ROW` files were refused one after another.

Every function takes an address, as text or as a ``yarl.URL``, and reads its host and port
only. Threads that each run an event loop of their own use this at once, so it is locked.
"""

from __future__ import annotations

import datetime as _dt
import math
import threading
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, NamedTuple

__all__ = [
    "HOLDING",
    "IN_A_ROW",
    "WHILE_WATCHED",
    "Held",
    "clear",
    "clock",
    "hold",
    "hold_file",
    "left",
    "served",
]

#: The statuses whose ``Retry-After`` is about the host, not about the one request.
HOLDING = frozenset({int(HTTPStatus.TOO_MANY_REQUESTS), int(HTTPStatus.SERVICE_UNAVAILABLE)})

#: How many different files a host refuses one after another, with none served in between,
#: until that is taken for the host's own rest. Two broken files among thousands do come one
#: after the other, and a save that stopped for them would get no further the next time.
#: Each one more costs a host that does rest a request or two.
IN_A_ROW = 5

#: The longest wait, in seconds, a site may ask of anything someone is looking at the screen
#: for: a live search, a check of an account, a list of files, a page's thumbnails. They are
#: better told until when the site wants no requests.
WHILE_WATCHED = 30.0


class Held(NamedTuple):
    """How long an address is still to be left alone."""

    #: Seconds still to wait; 0 when it may be asked.
    seconds: float = 0.0
    #: The status it was asked for with; 0 when it may be asked.
    status: int = 0
    #: Whether the host asked for it, rather than the one file being held.
    whole_host: bool = True


@dataclass(slots=True)
class _Host:
    """What one host asked for. Times are ``time.monotonic()``."""

    until: float = 0.0
    status: int = 0
    #: file -> until when it is not to be asked for, and the status it was refused with.
    files: dict[str, tuple[float, int]] = field(default_factory=dict)
    #: The files refused one after another since the host last served one, and when the
    #: last of them was.
    in_a_row: set[str] = field(default_factory=set)
    refused_at: float = -math.inf

    def hold(self, until: float, status: int) -> None:
        if until > self.until:
            self.until, self.status = until, status

    def forget_what_is_over(self, now: float) -> bool:
        """Drop the files whose time has come. Returns whether nothing is left."""
        self.files = {name: held for name, held in self.files.items() if held[0] > now}
        self.in_a_row &= self.files.keys()
        return self.until <= now and not self.files


_HOSTS: dict[tuple[str, int | None], _Host] = {}
_LOCK = threading.Lock()


def _key(url: Any) -> tuple[str, int | None]:
    """The host and port ``url`` leads to, as every spelling of them reads."""
    from yarl import URL

    try:
        address = URL(url) if isinstance(url, str) else url
        return (address.raw_host or "").lower(), address.port
    except ValueError:  # no address: it is asked nothing either
        return "", None


def _host(url: Any, now: float) -> _Host:
    """``url``'s host, to be written to, once the hosts whose time is over are dropped."""
    for key in [key for key, host in _HOSTS.items() if host.forget_what_is_over(now)]:
        del _HOSTS[key]
    return _HOSTS.setdefault(_key(url), _Host())


def hold(url: Any, seconds: float, status: int) -> None:
    """``url``'s host asked, with ``status``, for no request in the next ``seconds``. Of
    two such answers the later time counts."""
    now = time.monotonic()
    with _LOCK:
        _host(url, now).hold(now + seconds, status)


def hold_file(url: Any, file: str, seconds: float, status: int, sent: float) -> None:
    """``url``'s host refused ``file`` for ``seconds``: it isn't asked for that file until
    then. The :data:`IN_A_ROW`-th different file refused with nothing served in between shows
    that the refusal is the host's, which is then held as :func:`hold` holds it.

    ``file`` is any name that is the same whenever the same file is asked for. ``sent`` is
    when it was asked for (``time.monotonic()``): requests on their way together are refused
    together, and count as one.
    """
    now = time.monotonic()
    with _LOCK:
        host = _host(url, now)
        until, _ = host.files.get(file, (0.0, 0))
        host.files[file] = (max(until, now + seconds), status)
        if sent >= host.refused_at:
            host.in_a_row.add(file)
            host.refused_at = now
        if len(host.in_a_row) >= IN_A_ROW:
            host.hold(now + seconds, status)


def served(url: Any) -> None:
    """``url``'s host has just served something, so a file it refused before was refused
    for the file's sake."""
    with _LOCK:
        host = _HOSTS.get(_key(url))
        if host is not None:
            host.in_a_row.clear()


def left(url: Any, file: str | None = None) -> Held:
    """How long ``url``'s host, or ``file`` on it, is still to be left alone: whichever is
    longer. ``seconds`` is 0 when it may be asked now."""
    now = time.monotonic()
    with _LOCK:
        host = _HOSTS.get(_key(url))
        if host is None:
            return Held()
        until, status = host.files.get(file, (0.0, 0)) if file is not None else (0.0, 0)
        whole = host.until >= until
        if whole:
            until, status = host.until, host.status
    return Held(until - now, status, whole) if until > now else Held()


def clear() -> None:
    """Forget everything, for a test whose stand-in server gets another's port."""
    with _LOCK:
        _HOSTS.clear()


def clock(seconds: float) -> str:
    """The local time it will be in ``seconds``, for a message: ``15:42``, or with its date
    when that isn't today's. Rounded up to the minute, so that whoever waits for the time
    named does not come too early."""
    when = _dt.datetime.fromtimestamp(math.ceil((time.time() + seconds) / 60) * 60)
    return f"{when:%H:%M}" if when.date() == _dt.date.today() else f"{when:%Y-%m-%d %H:%M}"
