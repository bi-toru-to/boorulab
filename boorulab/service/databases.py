"""The databases the app knows, remembered between runs.

A database is a workspace folder: the one holding ``db/`` (built) or the site's exports
(to build). The app keeps their names and folders in ``<config_dir>/app/databases.json``
so it opens with them without ``--db``, and the Sources screen adds and forgets them.
Forgetting one never touches its files.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Collection

from ..errors import ConfigError
from .. import formats
from ..paths import DbPaths, atomic_write
from ..i18n import msg
from ..options.profile import DATABASE_NAME
from ..text_input import ENCODING

log = logging.getLogger(__name__)


class _UnreadableError(Exception):
    """The database list exists but cannot be read as one."""


#: The database list's format (see :mod:`boorulab.formats`).
DATABASES_FORMAT = 1

__all__ = ["DatabaseList", "check_name", "holds_database", "name_for", "recorded_site", "unique"]

# One rule for a database's name, wherever it is written down (options.profile).
_NAME = DATABASE_NAME


def check_name(name: str) -> str:
    name = name.strip()
    if not _NAME.match(name):
        raise ConfigError(
            msg(
                "{name!r} is not a usable database name: letters, digits, spaces, '.', '-' and '_', up to 60",
                name=name,
            ),
            field_path=("name",),
            input_value=name,
        )
    return name


def holds_database(root: str | Path) -> bool:
    """Whether a built database is under ``root``."""
    return any(DbPaths.of(root).posts.glob("*.parquet"))


def posts_held(root: str | Path) -> int | None:
    """How many posts the database under ``root`` holds, from its files' metadata,
    without opening it; None if none is built or it cannot be read."""
    import polars as pl

    paths = DbPaths.of(root)
    if not any(paths.posts.glob("*.parquet")):
        return None
    try:
        return int(pl.scan_parquet(paths.posts_glob).select(pl.len()).collect().item())
    except (OSError, pl.exceptions.PolarsError) as exc:
        log.debug("cannot count the posts under %s: %s", root, exc)
        return None


def recorded_site(root: str | Path) -> str:
    """The site a database under ``root`` was built from, or ``""`` if none is built.
    Reads one small file. A build from before sites were recorded came from the
    default site."""
    meta = DbPaths.of(root).meta
    try:
        site = json.loads(meta.read_text(encoding="utf-8")).get("site")
    except (OSError, ValueError, AttributeError):
        return ""
    if site:
        return str(site)
    from ..sites import UNRECORDED_SITE

    return UNRECORDED_SITE


def name_for(root: str | Path, taken: Collection[str] = ()) -> str:
    """A name for the database under ``root``: its site's, else its folder's, made
    unique among ``taken``."""
    root = Path(root).resolve()
    base = recorded_site(root) or re.sub(r"[^\w .-]", "_", root.name).strip(" .")
    return unique(base or "database", taken)


def unique(base: str, taken: Collection[str] = ()) -> str:
    """``base``, or ``base-2``, ``base-3``... whichever is not ``taken``."""
    base = base[:50]
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


class DatabaseList:
    """``{"databases": [{"name", "root"}]}`` in a JSON file (a bare list before formats
    were kept); every change is written at once."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> dict[str, Path]:
        """The remembered databases; none when there is no list yet, or when it cannot
        be read -- which is logged, and the file left as it is."""
        try:
            return self._read()
        except _UnreadableError as unreadable:
            log.warning(
                "%s; the app starts without the databases it lists, and the file is kept as it is",
                unreadable,
            )
            return {}

    def _read(self) -> dict[str, Path]:
        try:
            items = json.loads(self.path.read_text(encoding=ENCODING))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            raise _UnreadableError(
                msg("cannot read the database list {path}: {error}", path=self.path, error=error)
            ) from error
        if isinstance(items, dict):
            formats.check(items, DATABASES_FORMAT, self.path)
            items = items.get("databases")
        if not isinstance(items, list):
            raise _UnreadableError(
                msg("the database list {path} is not a list of databases", path=self.path)
            )
        out: dict[str, Path] = {}
        for item in items:
            if isinstance(item, dict) and item.get("name") and item.get("root"):
                out[str(item["name"])] = Path(str(item["root"]))
        return out

    def _load_to_change(self) -> dict[str, Path]:
        """The list, before a change is written over it. One that cannot be read is
        moved aside first, so writing the change never destroys what it held."""
        try:
            return self._read()
        except _UnreadableError as unreadable:
            aside = self.path.with_name(f"{self.path.name}.{time.strftime('%Y%m%d-%H%M%S')}.bad")
            try:
                os.replace(self.path, aside)
            except OSError as error:
                raise ConfigError(
                    msg(
                        "{problem}, and it could not be moved aside ({error}); nothing was changed",
                        problem=str(unreadable),
                        error=error,
                    ),
                    field_path=("databases",),
                    input_value=str(self.path),
                ) from error
            log.warning("%s; it was moved to %s, and a new list is started", unreadable, aside)
            return {}

    def _write(self, items: dict[str, Path]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with atomic_write(self.path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                {
                    formats.KEY: DATABASES_FORMAT,
                    "databases": [{"name": n, "root": str(r)} for n, r in items.items()],
                },
                handle,
                indent=2,
            )
            handle.write("\n")

    def remember(self, name: str, root: str | Path) -> None:
        """Keep ``name`` for ``root``: replacing an entry of either."""
        root = Path(root).resolve()
        with self._lock:
            items = {
                n: r for n, r in self._load_to_change().items() if n != name and r.resolve() != root
            }
            items[name] = root
            self._write(items)

    def forget(self, name: str) -> bool:
        with self._lock:
            items = self._load_to_change()
            if items.pop(name, None) is None:
                return False
            self._write(items)
            return True
