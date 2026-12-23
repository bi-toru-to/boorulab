"""The thumbnail cache kept to a size: past its limit, the thumbnails shown least
recently are deleted, to be fetched again when they are needed.

A file's modification time is when it was last shown: the app touches a thumbnail as it
serves it (at most once an hour), and a fetch writes it new. Pruning walks the folder, so
it runs when a fetch has written a twentieth of the limit since the last time, and once
per folder the first time this process writes there. It takes the folder down to 90 % of
the limit, so it does not run again at the very next fetch.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

#: The default limit: a gigabyte is about 70,000 of e621's 15 KB thumbnails.
DEFAULT_LIMIT = 1 << 30

#: Seconds since a thumbnail was last marked shown before showing it marks it again.
_TOUCH_AFTER = 3600

#: Bytes written since each folder was last pruned; folders not yet pruned are absent.
_written: dict[Path, int] = {}
_lock = threading.Lock()


def cached_files(folder: Path) -> list[os.DirEntry]:
    """Every finished thumbnail under ``folder`` (``<md5[:2]>/<md5>.<ext>``)."""
    out: list[os.DirEntry] = []
    if not folder.is_dir():
        return out
    for sub in os.scandir(folder):
        if sub.is_dir():
            out += [
                e
                for e in os.scandir(sub.path)
                if e.is_file() and not e.name.endswith((".part", ".tmp"))
            ]
    return out


def prune(folder: str | os.PathLike[str], limit: int) -> int:
    """Delete the least recently shown thumbnails until ``folder`` holds at most 90 % of
    ``limit`` bytes. Returns how many were deleted."""
    folder = Path(folder)
    entries = []
    for entry in cached_files(folder):
        try:
            stat = entry.stat()
        except OSError:  # gone since the folder was listed: nothing to count
            continue
        entries.append((stat.st_mtime, stat.st_size, entry.path))
    total = sum(size for _, size, _ in entries)
    if total <= limit:
        return 0
    target = int(limit * 0.9)
    removed = 0
    for _, size, path in sorted(entries):
        if total <= target:
            break
        try:
            os.remove(path)
        except OSError as exc:  # in use (Windows) or gone: the next prune tries again
            log.debug("could not remove the cached thumbnail %s: %s", path, exc)
            continue
        total -= size
        removed += 1
    log.info(
        "thumbnail cache %s: removed %d least recently shown, %d bytes kept", folder, removed, total
    )
    return removed


def written(folder: str | os.PathLike[str], nbytes: int, limit: int = DEFAULT_LIMIT) -> int:
    """Record that a fetch wrote ``nbytes`` into ``folder``, pruning it when due.
    Returns how many thumbnails were deleted."""
    folder = Path(folder)
    with _lock:
        since = _written.get(folder)
        if since is not None and since + nbytes < limit // 20:
            _written[folder] = since + nbytes
            return 0
        _written[folder] = 0
    return prune(folder, limit)


def shown(path: str | os.PathLike[str]) -> None:
    """Mark a cached thumbnail as just shown, so pruning keeps it longer."""
    try:
        if time.time() - os.stat(path).st_mtime > _TOUCH_AFTER:
            os.utime(path)
    except OSError:  # read-only or gone: it is still shown, only not kept longer
        pass
