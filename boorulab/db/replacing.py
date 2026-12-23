"""A build replaces the database's tables all together or not at all.

The tables depend on each other: posts hold tags as ids into ``tags.parquet``, and the
pool statistics are computed from the posts. A build that stopped halfway -- a full
disk, an error, Ctrl+C, a crash -- would otherwise leave new tags beside old posts, or
the first few score bands of a posts table, and either loads without complaint and
answers every query wrongly.

So a build first sets the live tables aside in ``db/.previous/``: each table file and
each posts part is hard-linked there, which costs no time and no space until the build
writes its new tables (every writer puts a new file in place rather than rewriting the
old one, so the link keeps the old content). Where links are not possible -- a FAT or
exFAT drive -- the files are copied instead. The live tables stay where they are, so the
build can still see what is already current. A record of what was set aside is written
*before* anything is touched. Then:

* the build finishes: the record is removed -- that removal is the moment the new
  tables become the database -- and the set-aside copies are deleted;
* the build fails, or the process dies: the record is still there, so the tables are
  put back exactly as they were, the next time the database is built or opened.

The ledgers under ``db/history/`` are the user's own records, not built tables; nothing
here touches them.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ..paths import DbPaths, atomic_write, ensure_dirs

log = logging.getLogger(__name__)

#: The record of a build in progress; while it exists, the set-aside tables are the
#: database.
_PENDING = "pending.json"


def _held(paths: DbPaths) -> Path:
    return paths.db_dir / ".previous"


def _table_files(paths: DbPaths) -> list[Path]:
    """The built files a build may replace: every parquet file in ``db/``, ``db/posts/``
    and ``db/extra/``, and the build record. Never the ledgers."""
    files = sorted(paths.db_dir.glob("*.parquet")) if paths.db_dir.is_dir() else []
    for folder in (paths.posts, paths.extra_dir):
        if folder.is_dir():
            files += sorted(folder.glob("*.parquet"))
    if paths.meta.exists():
        files.append(paths.meta)
    return files


def _relative(paths: DbPaths, path: Path) -> str:
    return path.relative_to(paths.db_dir).as_posix()


def _set_aside(source: Path, held: Path) -> None:
    """Keep ``source``'s current content at ``held``. Writers replace table files by
    renaming a new file over them, so a hard link keeps the old content intact."""
    ensure_dirs(held.parent)
    try:
        os.link(source, held)
    except OSError:  # another filesystem, or links not supported: copy it whole
        with atomic_write(held) as handle, open(source, "rb") as original:
            shutil.copyfileobj(original, handle)


@contextmanager
def replacing(paths: DbPaths) -> Iterator[None]:
    """Run a build so that it replaces the tables completely or leaves them as they were.

    Re-raises whatever stopped the build, after putting the previous tables back.
    """
    recover(paths)
    ensure_dirs(paths.db_dir)
    held = _held(paths)
    ensure_dirs(held)
    files = _table_files(paths)
    record = {"files": [_relative(paths, f) for f in files], "posts": paths.posts.is_dir()}
    with atomic_write(held / _PENDING, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
    for path in files:
        _set_aside(path, held / _relative(paths, path))
    try:
        yield
    except BaseException:
        if (held / _PENDING).exists():  # else another process has already put them back
            _restore(paths)
        raise
    (held / _PENDING).unlink()  # from here on the new tables are the database
    _discard(held)


def recover(paths: DbPaths) -> bool:
    """Put back the tables of a build that never finished, and clear what a finished
    one left. True when tables were put back."""
    held = _held(paths)
    if not held.is_dir():
        return False
    if not (held / _PENDING).exists():
        _discard(held)
        return False
    log.warning(
        "the last build of %s did not finish; putting back the tables it was replacing",
        paths.db_dir,
    )
    _restore(paths)
    return True


def _restore(paths: DbPaths) -> None:
    """Make the tables what the pending record says they were, then clear it."""
    held = _held(paths)
    record = json.loads((held / _PENDING).read_text(encoding="utf-8"))
    kept = set(record["files"])
    for path in _table_files(paths):
        if _relative(paths, path) not in kept:  # a table the failed build added
            path.unlink()
    for name in record["files"]:
        if (held / name).exists():
            os.replace(held / name, paths.db_dir / name)
        # else: setting it aside never began, so the live file is still the original
    if not record["posts"] and paths.posts.is_dir() and not any(paths.posts.iterdir()):
        paths.posts.rmdir()  # a first build's, now empty
    (held / _PENDING).unlink()
    _discard(held)


def _discard(held: Path) -> None:
    shutil.rmtree(held, ignore_errors=True)
    if held.exists():
        log.warning("could not remove %s; it holds only superseded tables and may be deleted", held)
