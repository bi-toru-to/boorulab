"""Which file in a saved folder is which post, and the folders a workspace has saved into.

A save records the posts it put in a folder (the ledger), not the files' names, which
the save's naming chose and resizing may have changed. So the folder is read: a file
whose content's md5 is a post's is that post -- an original, as the site published it;
a file left over whose name holds a post's id or md5 as a word (``123.webp``,
``cat_123.jpg``, ``<md5>.png``) is that post resized or converted. Only the posts the
folder's record knows are matched, each to one file, or to all its files on request: a
picture saved and its resized copy are the same post.

For an extension working on what was saved -- rewriting tag files, an index of the
pictures -- rather than on what the database lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from .events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from .filehash import files_in, md5_of_files
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import Workspace

__all__ = ["SavedFolder", "match_files", "saved_folders"]

_WORDS = re.compile(r"[0-9A-Za-z]+")


def match_files(
    folder: Path,
    posts: pl.DataFrame,
    *,
    copies: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> tuple[pl.DataFrame, list[Path]]:
    """``(id, path)`` for each post of ``posts`` (``id``, ``md5``) found in ``folder``,
    and the files no post was found for. ``copies`` finds every file of a post, its
    resized copy in a folder inside say, the original first; without it, one a post."""
    reporter = reporter or NullReporter()
    files = files_in(folder)
    by_md5 = {str(m).lower(): int(i) for i, m in posts.select("id", "md5").iter_rows() if m}
    by_id = {str(int(i)): int(i) for i in posts["id"].to_list()}
    found: dict[int, list[Path]] = {}
    left: list[Path] = []
    with Stage(
        msg("read the files"), reporter, total=len(files), unit=msg("files"), cancel=cancel
    ) as stage:
        for path, digest in md5_of_files(files):
            cancel.check()
            post = by_md5.get(digest or "")
            if post is not None and (copies or post not in found):
                found.setdefault(post, []).append(path)
            else:
                left.append(path)
            stage.advance(1)
    unmatched = []
    for path in left:
        words = _WORDS.findall(path.stem)
        post = next(
            (
                p
                for w in words
                for p in (by_id.get(w), by_md5.get(w.lower()))
                if p is not None and (copies or p not in found)
            ),
            None,
        )
        if post is None:
            unmatched.append(path)
        else:
            found.setdefault(post, []).append(path)
    rows = [(post, str(path)) for post, paths in found.items() for path in paths]
    frame = pl.DataFrame(
        {"id": [r[0] for r in rows], "path": [r[1] for r in rows]},
        schema={"id": pl.Int64, "path": pl.String},
    )
    return frame, unmatched


@dataclass(frozen=True)
class SavedFolder:
    """A folder a ledger has saved into, and the posts it says landed there."""

    ledger: str
    run: str
    folder: Path
    #: ``(id, md5)`` of the posts recorded on disk there.
    posts: pl.DataFrame


def saved_folders(ws: Workspace) -> list[SavedFolder]:
    """Every folder any of the workspace's ledgers has saved into that is still there,
    with the posts recorded on disk in it -- a relative folder read from the workspace."""
    # A save stopped before its later steps left files too: they are the folder's.
    from .history import IN_FOLDER

    out = []
    root = Path(ws.paths.root)
    for name in ws.histories():
        frame = ws.history(name).frame().filter(pl.col("status").is_in(sorted(IN_FOLDER)))
        for (run,), rows in frame.group_by("run", maintain_order=True):
            folder = Path(run)
            folder = folder if folder.is_absolute() else root / folder
            if run and folder.is_dir():
                posts = rows.select(pl.col("id").cast(pl.Int64), "md5").unique("id", keep="last")
                out.append(SavedFolder(name, run, folder, posts.sort("id")))
    return out
