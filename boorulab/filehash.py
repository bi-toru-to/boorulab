"""A file's md5, read in pieces so memory stays flat whatever the file's size -- and a
folder's files, hashed a few at a time.

The sites name every original by its md5, so the digest is how a fetched file is checked
against what the site published, and how a file already on disk is matched to its post.
"""

from __future__ import annotations

import hashlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Generator, Iterable

#: Bytes read at a time.
CHUNK = 1 << 20
#: Files read at once by :func:`md5_of_files`: a disk gives little more past a few, and
#: each holds one chunk.
WORKERS = 4
#: What a save writes beside the pictures -- tag files, reports, unfinished transfers --
#: and what extensions and other tools keep there -- settings, notes, caches -- none of
#: which is a post.
NOT_POSTS = frozenset(
    {".txt", ".csv", ".json", ".parquet", ".part", ".link", ".tmp"}
    | {".jsonl", ".toml", ".yaml", ".yml", ".md", ".npz", ".safetensors"}
)
_SEGMENT = re.compile(r"\.p\d+$")  # one range of a split transfer: name.png.p3


def md5_of_file(path: str | os.PathLike[str]) -> str:
    """The md5 of the file at ``path``, as 32 lower-case hex digits."""
    digest = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def files_in(folder: str | os.PathLike[str], *, recursive: bool = True) -> list[Path]:
    """The files under ``folder`` that could be a post's, sorted: hidden files and
    folders, and what :data:`NOT_POSTS` names, are left out."""
    root = Path(folder)
    found = root.rglob("*") if recursive else root.iterdir()
    out = []
    for path in found:
        hidden = any(part.startswith(".") for part in path.relative_to(root).parts)
        if (
            path.is_file()
            and not hidden
            and path.suffix.lower() not in NOT_POSTS
            and not _SEGMENT.search(path.name)
        ):
            out.append(path)
    return sorted(out)


def _md5_or_none(path: Path) -> str | None:
    try:
        return md5_of_file(path)
    except OSError:
        return None


def md5_of_files(
    paths: Iterable[str | os.PathLike[str]], *, workers: int = WORKERS
) -> Generator[tuple[Path, str | None], None, None]:
    """Each path with its md5 -- None for one that cannot be read -- in order, read
    ``workers`` at a time. Closing the iterator early stops the files not yet read."""
    listed = [Path(p) for p in paths]
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        yield from zip(listed, pool.map(_md5_or_none, listed), strict=True)
    finally:
        pool.shutdown(cancel_futures=True)


__all__ = ["CHUNK", "NOT_POSTS", "WORKERS", "files_in", "md5_of_file", "md5_of_files"]
