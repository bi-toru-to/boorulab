"""Post lists: named files of post ids or md5s, one per line, that a search names.

A list is a file of posts with a name: ``list:keepers`` searches only its posts, ``-list:rejects``
leaves them out, and editing the file changes
what the next search finds -- the search text stays short however long the list grows.

Lists live in ``<config_dir>/lists/``: ``<name>.txt`` holds the posts, and
``<name>.link`` holds the path of a file kept elsewhere, which is then read in place
(linked). Ids are a site's own; md5s are the same on
every site, so a list of md5s works with any database.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable

from .errors import ConfigError
from .paths import atomic_write
from .i18n import msg
from .text_input import ENCODING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Cancellation

__all__ = ["PostLists", "list_file", "lists_dir", "read_list", "signature"]

_NAME = re.compile(r"^[\w][\w .-]{0,79}$")


def lists_dir() -> Path:
    from .credentials import config_dir

    return config_dir() / "lists"


def _check_name(name: str) -> str:
    name = name.strip()
    if not _NAME.match(name) or name.endswith((".txt", ".link")):
        raise ConfigError(
            msg(
                "{name!r} is not a usable list name: letters, digits, spaces, '.', '-' and '_', up to 80",
                name=name,
            ),
            field_path=("name",),
            input_value=name,
        )
    return name


def _is_path(value: str) -> bool:
    return "/" in value or "\\" in value or value.lower().endswith(".txt")


def list_file(value: str, folder: Path | None = None) -> Path:
    """The file a list's name (or a path given in its place) stands for. A name's
    ``.link`` is followed; nothing is required to exist."""
    folder = lists_dir() if folder is None else folder
    value = str(value).strip()
    if _is_path(value):
        path = Path(value).expanduser()
        return path if path.is_absolute() else folder / path
    own = folder / f"{value}.txt"
    link = folder / f"{value}.link"
    if not own.exists() and link.exists():
        target = link.read_text(encoding="utf-8").strip()
        return Path(target).expanduser()
    return own


def signature(value: str, folder: Path | None = None) -> tuple:
    """What a cached search keyed on a list must notice: which file, and its last
    change -- so editing the list makes the next search read it again."""
    path = list_file(value, folder)
    try:
        stat = path.stat()
        return (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return (str(path), None, None)


def read_list(value: str, folder: Path | None = None) -> tuple[str, ...]:
    """A list's entries: one id or md5 per line; blank lines and ``#`` comments are
    skipped, duplicates dropped, order kept."""
    path = list_file(value, folder)
    try:
        text = path.read_text(encoding=ENCODING, errors="replace")
    except OSError:
        raise ConfigError(
            msg("no post list {value!r} ({path})", value=value, path=path),
            field_path=("list",),
            input_value=value,
        ) from None
    seen: dict[str, None] = {}
    for line in text.splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            seen.setdefault(entry.lower() if not entry.isdigit() else entry, None)
    return tuple(seen)


class PostLists:
    """The lists in a folder (by default the config folder's). Constructing one
    touches nothing."""

    def __init__(self, folder: str | Path | None = None) -> None:
        self.folder = Path(folder) if folder is not None else lists_dir()

    def names(self) -> list[dict]:
        if not self.folder.is_dir():
            return []
        out = []
        for path in sorted(self.folder.iterdir()):
            if path.suffix not in (".txt", ".link") or path.name.startswith("."):
                continue
            if path.suffix == ".link" and (self.folder / f"{path.stem}.txt").exists():
                continue
            target = list_file(path.stem, self.folder)
            try:
                count = len(read_list(path.stem, self.folder))
                problem = None
            except ConfigError as exc:
                count, problem = 0, str(exc)
            out.append(
                {
                    "name": path.stem,
                    "path": str(target),
                    "count": count,
                    "linked": path.suffix == ".link",
                    "problem": problem,
                }
            )
        return out

    def add(self, name: str, entries: Iterable) -> int:
        """Add entries to a list, creating it; returns how many it now holds."""
        name = _check_name(name)
        path = list_file(name, self.folder)
        have = read_list(name, self.folder) if path.exists() else ()
        new = [str(e).strip() for e in entries if str(e).strip()]
        merged = list(dict.fromkeys([*have, *new]))
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            added = [e for e in dict.fromkeys(new) if e not in set(have)]
            if added:
                with path.open("a", encoding="utf-8", newline="\n") as handle:
                    if path.stat().st_size and not path.read_bytes().endswith(b"\n"):
                        handle.write("\n")
                    handle.write("\n".join(added) + "\n")
        else:
            with atomic_write(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(merged) + "\n")
        return len(merged)

    def replace(self, name: str, entries: Iterable) -> int:
        """Make a list hold exactly ``entries``, creating it; returns how many. A linked
        list is refused: its file is kept elsewhere, and is not this one's to rewrite."""
        name = _check_name(name)
        if (self.folder / f"{name}.link").exists() and not (self.folder / f"{name}.txt").exists():
            raise ConfigError(
                msg("{name!r} names a file kept elsewhere; choose another name", name=name),
                field_path=("name",),
                input_value=name,
            )
        kept = list(dict.fromkeys(str(e).strip() for e in entries if str(e).strip()))
        self.folder.mkdir(parents=True, exist_ok=True)
        with atomic_write(
            self.folder / f"{name}.txt", "w", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write("".join(f"{entry}\n" for entry in kept))
        return len(kept)

    def from_files(
        self,
        name: str,
        paths: Iterable[str | os.PathLike[str]],
        *,
        progress: Callable[[int], object] | None = None,
        cancel: Cancellation | None = None,
    ) -> dict[str, int]:
        """Make ``name`` the list of these files' md5s.

        An md5 is the same on every site, so ``list:name`` then searches the posts the
        files are, wherever they were saved from or however they were named, and
        ``-list:name`` leaves out what is already on disk. Returns how many files were
        read, how many could not be, and how many distinct md5s the list holds. Stopped
        part-way, it writes nothing.
        """
        from .errors import Cancelled
        from .filehash import md5_of_files

        md5s: list[str] = []
        read = unreadable = 0
        hashes = md5_of_files(paths)
        try:
            for _, md5 in hashes:
                if cancel is not None and cancel.is_cancelled:
                    raise Cancelled(msg("stopped before the list was made"))
                read += 1
                if md5 is None:
                    unreadable += 1
                else:
                    md5s.append(md5)
                if progress is not None:
                    progress(1)
        finally:
            hashes.close()
        return {"files": read, "unreadable": unreadable, "count": self.replace(name, md5s)}

    def link(self, name: str, target: str | Path) -> Path:
        """Name a file kept elsewhere; it is read in place on every search."""
        name = _check_name(name)
        target = Path(target).expanduser()
        if not target.is_absolute() or not target.is_file():
            raise ConfigError(
                msg("no file at {target}; give the whole path of a text file", target=target),
                field_path=("path",),
                input_value=str(target),
            )
        if (self.folder / f"{name}.txt").exists():
            raise ConfigError(
                msg("a list named {name!r} exists", name=name),
                field_path=("name",),
                input_value=name,
            )
        self.folder.mkdir(parents=True, exist_ok=True)
        with atomic_write(self.folder / f"{name}.link", "w", encoding="utf-8") as handle:
            handle.write(str(target) + "\n")
        return target

    def delete(self, name: str) -> bool:
        """Forget a list. A linked file is left alone; only the link goes."""
        name = _check_name(name)
        removed = False
        for suffix in (".txt", ".link"):
            path = self.folder / f"{name}{suffix}"
            if path.exists():
                os.remove(path)
                removed = True
        return removed
