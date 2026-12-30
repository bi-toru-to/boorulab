"""One program, or one thread, at a time: a lock file held through the operating system.

Two BooruLabs can run at once -- the app and a command, or two of the app's jobs -- and
where one reads a file, changes it and puts it back, another doing the same in between
is undone. :func:`locked` has the second wait for the first.

The system holds the lock for the open file, not the file's being there. So a program
that died holds nothing, and a lock file left behind blocks nobody. Each holder opens
the file itself, which is what lets the lock tell one thread from another too.
"""

from __future__ import annotations

import errno
import logging
import os
import random
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Iterator

from .errors import StateError
from .paths import retry_while_blocked

log = logging.getLogger(__name__)

#: What the system answers when someone else holds the lock: EACCES on Windows and some
#: network drives, EAGAIN elsewhere. Any other answer means the disk has no locks.
_HELD = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK})

#: The shortest and longest pause between two tries, in seconds. Drawn anew each time, so
#: that programs waiting together don't keep trying together.
_PAUSE = (0.01, 0.04)


class LockTimeoutError(StateError):
    """Someone else still held a lock when the time to wait for it ran out."""


def _lock(handle: IO[bytes]) -> None:
    """Ask the system for the lock, without waiting. Raises an OSError when refused."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle: IO[bytes]) -> None:
    """Give the lock back now. Closing the file does too, but on Windows only "when the
    system gets to it", and elsewhere not while a process just started still shares it."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def try_lock(handle: IO[bytes]) -> bool:
    """Take the lock on an open file, without waiting. False when someone else holds it.

    True also where the disk has no locks, as some network and FUSE file systems don't:
    the work then goes on unlocked, since refusing it would stop every save there.
    """
    try:
        _lock(handle)
    except OSError as exc:
        if exc.errno in _HELD:
            return False
        log.debug("no lock on %s, going on without: %s", handle.name, exc)
    return True


def _open(path: Path) -> IO[bytes]:
    try:
        return open(path, "a+b")
    except PermissionError:
        if not path.exists():  # the folder is closed to us: that is what to say
            raise
        return open(path, "rb")  # another user's, in a folder both may write: this will do


@contextmanager
def locked(path: str | os.PathLike[str], *, wait: float) -> Iterator[None]:
    """Hold the lock file at ``path`` for the length of the ``with`` block, making the
    file if need be, in a folder that is there.

    While another program or thread holds it, this tries again every few hundredths of a
    second, for at most ``wait`` seconds, then raises a :class:`LockTimeoutError`. A
    thread that already holds the lock must not ask for it again: it would wait for
    itself.

    The file is left where it is afterwards. Deleting it would let someone waiting for
    the deleted file and someone making a new one both hold "the" lock.
    """
    path = Path(path)
    deadline = time.monotonic() + wait
    try:
        handle = retry_while_blocked(lambda: _open(path))
    except PermissionError as exc:
        # A file nobody here may open can't be waited for either. Where the folder is
        # closed to us as well, the write that follows says so in its own words.
        log.debug("cannot open %s, going on without a lock: %s", path, exc)
        yield
        return
    with handle:
        while not try_lock(handle):
            left = deadline - time.monotonic()
            if left <= 0:
                raise LockTimeoutError(f"{path} was still locked after {wait:g} s")
            time.sleep(min(left, random.uniform(*_PAUSE)))  # noqa: S311 -- not a secret
        try:
            yield
        finally:
            try:
                _unlock(handle)
            except OSError:  # there was no lock to give back, on a disk without them
                pass


__all__ = ["LockTimeoutError", "locked", "try_lock"]
