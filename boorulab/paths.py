"""Filesystem helpers.

This module is the *only* place that creates directories. Validation never touches
the disk (UI contract R1): a UI re-validating a form on every keystroke must not
litter it with half-typed folder names, so callers that actually write call
``ensure_dirs`` explicitly at the point of writing.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, IO, Iterator, TypeVar
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    import polars as pl

T = TypeVar("T")

#: How long, in seconds, to go on trying a file another program has open on Windows.
BLOCKED_WAIT = 2.0

# Characters Windows forbids outright, plus both path separators. Pool names in the
# export routinely contain "/" (e.g. "My_Pool_by_Tom/Fun_Circle"), which would
# otherwise silently create a nested directory.
#
# Spelled as a set rather than a regex character class deliberately: getting a
# literal backslash into a class is easy to typo, and a silently non-matching
# pattern here means unsanitised names reaching the filesystem.
_UNSAFE_CHARS = frozenset('<>:"/|?*' + chr(92)) | {chr(c) for c in range(32)}
_TRAILING = re.compile(r"[. ]+$")


def _scrub(text: str) -> str:
    return "".join("_" if ch in _UNSAFE_CHARS else ch for ch in text)


# Reserved device names on Windows, which cannot be used even with an extension -- nor
# with spaces before it ("con .txt"). Windows counts the superscript digits too.
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    "CONIN$",
    "CONOUT$",
    *(
        f"{device}{n}"
        for device in ("COM", "LPT")
        for n in [*"123456789", "\u00b9", "\u00b2", "\u00b3"]
    ),
}


def safe_name(name: str, *, fallback: str = "unnamed", max_length: int = 120) -> str:
    """Turn any text into one safe part of a path.

    For example::

        print(safe_name("a/b: c?"))  # a_b_ c_

    It never returns empty text, a reserved device name, or anything with a path
    separator, so the result cannot leave its parent folder.

    ``fallback`` is returned when nothing of ``name`` is left, and the result is cut
    to ``max_length`` characters.
    """
    cleaned = unicodedata.normalize("NFC", name).strip()
    cleaned = _scrub(cleaned)
    cleaned = _TRAILING.sub("", cleaned).strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(". ")
    if not cleaned or set(cleaned) <= {"."}:
        return fallback
    if cleaned.upper().split(".")[0].rstrip(" ") in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


#: Every character Python's ``str.strip()`` removes. Spelled out because the vectorised
#: sanitiser has to strip exactly the same set, and Rust's notion of whitespace is not
#: Python's: ``str.isspace()`` is true for the separators U+001C to U+001F, Rust's
#: ``char::is_whitespace`` is not. Left implicit, a name with a leading U+001C would
#: sanitise to "x" one way and "_x" the other.
_PY_WHITESPACE = "".join(ch for ch in map(chr, range(0x3001)) if ch.isspace())


def safe_name_expr(expr: pl.Expr, *, fallback: str = "unnamed", max_length: int = 120) -> pl.Expr:
    """:func:`safe_name` as a polars expression, for sanitising a whole column at once.

    Naming thousands of files through the scalar function would be a Python call per
    post; this is one pass. It is built from the same ``_UNSAFE_CHARS`` and
    ``_RESERVED`` sets and applies the same steps in the same order, and a test holds
    the two to identical output -- a filename must not depend on which path named it.
    A null becomes the fallback rather than propagating, since no file can be named
    null.

    Evaluate it in a lazy query. Its branches each repeat the cleaned expression, and
    only the lazy engine's common-subexpression elimination computes that once: on
    861,420 names an eager ``select`` took 2.34 s and a lazy one 0.64 s.
    """
    import polars as pl

    cleaned = expr.cast(pl.String).str.normalize("NFC").str.strip_chars(_PY_WHITESPACE)
    cleaned = cleaned.str.replace_many({ch: "_" for ch in sorted(_UNSAFE_CHARS)})
    cleaned = cleaned.str.replace(r"[. ]+$", "").str.strip_chars(_PY_WHITESPACE)
    cleaned = (
        pl.when(cleaned.str.len_chars() > max_length)
        .then(cleaned.str.slice(0, max_length).str.strip_chars_end(". "))
        .otherwise(cleaned)
    )
    stem = cleaned.str.to_uppercase().str.split(".").list.first().str.strip_chars_end(" ")
    result = (
        pl.when(cleaned.is_null() | (cleaned.str.len_chars() == 0))
        .then(pl.lit(fallback))
        .when(stem.is_in(sorted(_RESERVED)))
        .then(pl.lit("_") + cleaned)
        .otherwise(cleaned)
    )
    # A when/then chain takes its name from the first branch -- here a literal -- so
    # without this the sanitised column would come back called "literal".
    name = expr.meta.output_name(raise_if_undetermined=False)
    return result.alias(name) if name else result


#: A file extension a file may be saved under. Sites name extensions in their data, so
#: one that could carry a path (``png/../../x``) is never used as one.
_EXTENSION = re.compile(r"[a-z0-9]{1,8}")


def safe_extension(ext: str | None) -> str:
    """``ext`` in lower case if it is a plain file extension, else ``bin``."""
    text = (ext or "").lower()
    return text if _EXTENSION.fullmatch(text) else "bin"


def safe_extension_expr(expr: pl.Expr) -> pl.Expr:
    """:func:`safe_extension` as a polars expression, for a whole column at once."""
    import polars as pl

    lowered = expr.str.to_lowercase()
    return (
        pl.when(lowered.str.contains(f"^{_EXTENSION.pattern}$"))
        .then(lowered)
        .otherwise(pl.lit("bin"))
    )


def path_expr(root: str | os.PathLike[str], *parts: pl.Expr) -> pl.Expr:
    """``root/part/...`` as a polars expression of forward-slash text.

    The one place paths are built from columns: pathlib works a row at a time, and a
    selection's paths are made all at once. Windows takes the forward slashes.
    """
    import polars as pl

    base = Path(root).as_posix().rstrip("/") if str(root) else ""
    return pl.concat_str([pl.lit(base), *parts], separator="/")


def files_under(
    root: str | os.PathLike[str], relative: pl.Series, ext: pl.Series
) -> pl.Series | None:
    """``root/relative.ext`` for each row, refusing any that would land outside ``root``.

    The parts are sanitised already (:func:`safe_name`, :func:`safe_extension`), so this
    is the last check: a path that escapes is an error, never a write.
    """
    import polars as pl

    from .errors import ConfigError

    frame = pl.DataFrame({"rel": relative, "ext": ext}, schema={"rel": pl.String, "ext": pl.String})
    escapes = frame.select(
        pl.col("rel").str.contains(r"(^|[/\\])\.\.([/\\]|$)")
        | pl.col("rel").str.contains(r"^([/\\]|[A-Za-z]:)")
        | ~pl.col("ext").str.contains(f"^{_EXTENSION.pattern}$")
    ).to_series()
    if escapes.any():
        row = frame.filter(escapes).row(0)
        raise ConfigError(
            msg(
                "the file name {row}.{row2} would be saved outside {root}; check the naming template",
                row=row[0],
                row2=row[1],
                root=Path(root).as_posix(),
            ),
            field_path=("filename",),
            input_value=f"{row[0]}.{row[1]}",
        )
    return (
        frame.select(path_expr(root, pl.concat_str(["rel", pl.lit("."), "ext"])))
        .to_series()
        .rename("path")
    )


def _nearest_existing(path: str | os.PathLike[str]) -> Path:
    at = Path(path).absolute()
    while not at.exists() and at.parent != at:
        at = at.parent
    return at


def free_space(path: str | os.PathLike[str]) -> int:
    """The bytes free on the disk ``path`` is on -- or will be on: a folder not made yet
    is measured at the nearest one of its parents that exists. So is one the system
    cannot measure: a device such as ``nul`` on Windows exists, and is no folder."""
    at = _nearest_existing(path)
    while True:
        try:
            return shutil.disk_usage(at).free
        except OSError:
            if at.parent == at:  # the disk itself
                raise
            at = at.parent


def disk_of(path: str | os.PathLike[str]) -> int:
    """The same number for every path on one disk, a folder not made yet included."""
    return os.stat(_nearest_existing(path)).st_dev


def file_sizes(folder: str | os.PathLike[str]) -> dict[str, int]:
    """Every file under ``folder``, by its path written with ``/``, with its size; empty
    for a folder that does not exist. It costs what the folder holds, however many
    files are planned for it."""
    out: dict[str, int] = {}
    for dirpath, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(dirpath, name)
            try:
                out[Path(path).as_posix()] = os.stat(path).st_size
            except OSError:  # gone, or unreadable, since the walk listed it: not there
                continue
    return out


def ensure_dirs(*paths: str | os.PathLike[str]) -> None:
    """Create folders, with their parents. It is the only place the library creates one.

    ``paths`` are the folders.
    """
    for path in paths:
        Path(path).mkdir(parents=True, exist_ok=True)


def _try_writing(folder: Path) -> None:
    """Make ``folder`` and write a file in it, then leave everything as it was."""
    made = []
    for path in (folder, *folder.parents):
        if path.exists():
            break
        made.append(path)
    try:
        ensure_dirs(folder)
        probe = folder / f".boorulab-{os.getpid()}.tmp"
        with open(probe, "xb"):
            pass
        probe.unlink()
    finally:
        for path in made:  # the deepest first; one that isn't empty stays, and those above it
            try:
                path.rmdir()
            except OSError:
                break


def check_writable(
    folder: str | os.PathLike[str], *, field_path: tuple[str | int, ...] = ("output_dir",)
) -> Path:
    """Check ``folder`` can be made and a file written in it, before any work is done.

    Whether a folder may be written is the system's to say, and on Windows only trying
    tells: the folder is made, a file written and both removed again, so a run that
    then saves nothing leaves no folder. A refusal is a
    :class:`~boorulab.errors.ConfigError` naming the folder, what is wrong and what to
    do -- raised for ``field_path``, the setting that names the folder -- rather than a
    ``PermissionError`` from the middle of a download.
    """
    from .errors import ConfigError

    folder = Path(folder)
    try:
        _try_writing(folder)
    except PermissionError as exc:
        raise ConfigError(
            msg(
                "can't write into {folder}: the system refused access to it. Choose a folder that is yours to write to, such as one in your Documents, or change that folder's permissions",
                folder=str(folder),
            ),
            field_path=field_path,
            input_value=str(folder),
        ) from exc
    except (FileExistsError, NotADirectoryError) as exc:
        taken = next((p for p in (folder, *folder.parents) if p.is_file()), folder)
        raise ConfigError(
            msg(
                "can't make the folder {folder}: {taken} is a file, not a folder; choose another folder, or move that file",
                folder=str(folder),
                taken=str(taken),
            ),
            field_path=field_path,
            input_value=str(folder),
        ) from exc
    except OSError as exc:
        raise ConfigError(
            msg(
                "can't make the folder {folder}: {reason}; choose another folder",
                folder=str(folder),
                reason=exc.strerror or str(exc),
            ),
            field_path=field_path,
            input_value=str(folder),
        ) from exc
    return folder


def retry_while_blocked(action: Callable[[], T]) -> T:
    """What ``action`` returns, trying again while another program is in its way.

    Windows refuses to replace, delete or even open a file at the moment another program
    has it open or is replacing it: a second BooruLab, an antivirus, the search indexer.
    Such a moment passes, so a PermissionError there is let out only after
    :data:`BLOCKED_WAIT` seconds of them. Elsewhere an open file is in nobody's way, and
    the error is about permissions: it comes out at once.
    """
    deadline = time.monotonic() + BLOCKED_WAIT
    while True:
        try:
            return action()
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() >= deadline:
                raise
        time.sleep(0.01)


def replace_file(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
    """``os.replace``, trying again for a moment while another program has either file
    open (:func:`retry_while_blocked`)."""
    retry_while_blocked(lambda: os.replace(source, target))


def _temporary(target: Path) -> Path:
    """The file to write before it takes ``target``'s place: beside it, and this thread's
    own, so that two threads or programs writing one file never write into each other's."""
    return target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")


def _remove_temporary(tmp: Path) -> None:
    try:
        tmp.unlink(missing_ok=True)
    except OSError:  # held by another program: a stray .tmp is harmless
        pass


@contextmanager
def atomic_write(
    path: str | os.PathLike[str], mode: str = "wb", *, permissions: int | None = None, **kwargs: Any
) -> Iterator[IO]:
    """Write via a sibling ``.tmp`` file and rename, so readers never see a partial file.

    The temporary file is a sibling rather than in the system temp directory so the
    rename stays on one filesystem and is therefore atomic. ``permissions`` (0o600 for
    credentials) is the mode the file is created with, so it is never readable by others
    even for a moment; the rename keeps it.
    """
    target = Path(path)
    ensure_dirs(target.parent)
    tmp = _temporary(target)
    try:
        if permissions is None:
            handle = open(tmp, mode, **kwargs)
        else:
            tmp.unlink(missing_ok=True)  # a crashed run's leftover would keep its mode
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            handle = os.fdopen(os.open(tmp, flags, permissions), mode, **kwargs)
        with handle:
            yield handle
        replace_file(tmp, target)
    finally:
        _remove_temporary(tmp)


def write_parquet_atomic(frame: pl.DataFrame, path: str | os.PathLike[str], **options: Any) -> Path:
    """``frame.write_parquet(path, **options)`` through a sibling temporary file and a
    rename, so a crash or a full disk never leaves a truncated table where one was.
    Returns the path written."""
    target = Path(path)
    ensure_dirs(target.parent)
    tmp = _temporary(target)
    try:
        frame.write_parquet(tmp, **options)
        replace_file(tmp, target)
    finally:
        _remove_temporary(tmp)
    return target


@dataclass(frozen=True, slots=True)
class DbPaths:
    """Where a workspace's built Parquet files are.

    It only works out paths: making one creates nothing.
    """

    root: Path

    @classmethod
    def of(cls, root: str | os.PathLike[str]) -> DbPaths:
        """The paths of the database under ``root``."""
        return cls(Path(root).expanduser().resolve())

    @property
    def db_dir(self) -> Path:
        """The folder of the built tables."""
        return self.root / "db"

    @property
    def posts(self) -> Path:
        """The folder of the posts' Parquet files, each holding one range of scores.

        It is a folder, not one file, for two reasons. The build writes within a
        memory limit and cannot add to a single Parquet file. And polars skips whole
        files by their statistics, which skips more than it can inside one file.
        """
        return self.db_dir / "posts"

    @property
    def posts_glob(self) -> Path:
        """What to give ``scan_parquet`` to read every post."""
        return self.posts / "*.parquet"

    @property
    def tags(self) -> Path:
        """The tag vocabulary table."""
        return self.db_dir / "tags.parquet"

    @property
    def pools(self) -> Path:
        """The pools table."""
        return self.db_dir / "pools.parquet"

    @property
    def pool_members(self) -> Path:
        """The table of each pool's posts, in order."""
        return self.db_dir / "pool_members.parquet"

    @property
    def pool_stats(self) -> Path:
        """The table of each pool's statistics."""
        return self.db_dir / "pool_stats.parquet"

    @property
    def tag_aliases(self) -> Path:
        """Old tag names and the tags they now mean. The table is optional."""
        return self.db_dir / "tag_aliases.parquet"

    @property
    def extra_dir(self) -> Path:
        """Where the extra tables a site or an extension declares are built."""
        return self.db_dir / "extra"

    def extra_table(self, name: str) -> Path:
        """One extra table (:mod:`boorulab.db.extra`)."""
        return self.extra_dir / f"{name}.parquet"

    @property
    def history_dir(self) -> Path:
        """Where the ledgers are, one Parquet file for each name."""
        return self.db_dir / "history"

    def history(self, name: str) -> Path:
        """The ledger named ``name``."""
        from .paths import safe_name  # local import: same module, keeps the API obvious

        return self.history_dir / f"{safe_name(name)}.parquet"

    @property
    def meta(self) -> Path:
        """The build's report: the values each column was seen to hold, how many were
        missing, and the check for badly split rows."""
        return self.db_dir / "build_meta.json"

    @property
    def work_dir(self) -> Path:
        """Working space for unpacked CSV files and Parquet files in the making."""
        return self.root / ".work"

    @property
    def cache_dir(self) -> Path:
        """Files kept to save fetching them again. Anything here may be deleted."""
        return self.root / ".cache"

    def thumbnails(self, site: str) -> Path:
        """The shared thumbnail cache for one site: ``<md5[:2]>/<md5>.<ext>``."""
        return self.cache_dir / "thumbnails" / safe_name(site)
