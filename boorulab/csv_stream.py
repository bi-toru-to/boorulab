"""Streaming a CSV export into small text frames, in constant memory.

Python's ``csv`` module reads quoted newlines line by line, where polars' reader buffers
the whole file; see :func:`iter_csv_batches`. Both the database build and reading a
BooruLab export in CSV use it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Generator, Iterable, Iterator, Sequence

import polars as pl

from .errors import MalformedExportError
from .events import NEVER_CANCELLED, Cancellation
from .memory import AdaptiveBatch
from .i18n import msg

#: Which headers to read and what to call them, decided once the header is known: a
#: list of headers kept under their own names, or a function of the header returning
#: ``(headers to read, names to give them)`` -- a site's header map.
Selection = Sequence[str] | Callable[[list[str]], tuple[Sequence[str], Sequence[str]]]


def iter_csv_batches(
    path: Path,
    keep: Selection,
    *,
    batch_rows: int = 100_000,
    sizer: AdaptiveBatch | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    on_progress: Callable[[int, int], None] | None = None,
    on_resize: Callable[[str], None] | None = None,
) -> Generator[pl.DataFrame, None, None]:
    """Stream a CSV into small text DataFrames, using constant memory.

    Polars' own CSV reader cannot stream this file. A CSV whose quoted fields contain
    newlines has no findable record boundaries without parsing from the start, so it
    cannot be split or memory-mapped, and polars buffers the whole thing. Measured on
    the real 6.17 GB export, ``scan_csv(...).select(three columns).collect()`` peaked
    above 5 GB, and neither projection
    pushdown nor ``collect_batches`` changed that. The file size sets the floor.

    Python's ``csv`` module has no such problem: it is a C implementation that reads
    line by line and handles quoted newlines by construction. It is slower per byte
    than polars, which is the trade being made -- a one-off build that stays resident
    beats a faster one that pushes a 15 GB machine into swap.

    Only ``keep`` columns are materialised. Dropping ``description`` alone removes the
    largest field in the export before it ever reaches a DataFrame. ``keep`` may be a
    function of the header returning ``(headers, names)``, which is how a site's
    header map renames each column to its canonical name as it is read.

    Pass a :class:`~boorulab.memory.AdaptiveBatch` as ``sizer`` to let the batch size
    follow a memory budget: memory is measured during every batch, so a machine with room
    converges on larger batches and a constrained one shrinks instead of swapping. A
    caller whose own work on a batch takes more memory calls its ``sample()`` there.
    """
    import csv

    # Descriptions are long free text; the default field cap is far too small.
    csv.field_size_limit(2**31 - 1)

    total = path.stat().st_size
    consumed = [0]
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(
            _counted(handle, consumed), quotechar='"', doublequote=True, strict=False
        )
        header = next(reader, None)
        if header is None:
            return
        pick, names = _picker(header, keep, path)
        width = len(header)
        batch: list[tuple[str, ...]] = []
        append = batch.append
        for row in reader:
            # A short row means the boundary went wrong; padding keeps the build alive
            # so the md5 canary can report the damage rather than raising here.
            if len(row) != width:
                row = (row + [""] * width)[:width]
            append(pick(row))
            if len(batch) < batch_rows:
                continue
            cancel.check()
            yield _frame_and_clear(batch, names, sizer)
            if on_progress is not None:
                on_progress(consumed[0], total)
            if sizer is not None:
                batch_rows = _resized_batch(sizer, on_resize)
        if batch:
            yield _frame_and_clear(batch, names, sizer)
        if on_progress is not None:
            on_progress(total, total)


def _frame_and_clear(
    batch: list[tuple[str, ...]], names: list[str], sizer: AdaptiveBatch | None
) -> pl.DataFrame:
    """The rows as a DataFrame, and the list emptied, so the caller works on the frame
    without the rows it came from. The two are held together only here: ``sizer``
    measures it."""
    frame = _text_frame(batch, names)
    if sizer is not None:
        sizer.sample()
    batch.clear()
    return frame


def _counted(handle: Iterable[str], consumed: list[int]) -> Iterator[str]:
    """Yield lines while tracking how far through the file we are.

    ``handle.tell()`` cannot be used: iterating a text file with ``next()`` -- which is
    exactly what csv.reader does -- disables it, raising "telling position disabled by
    next() call". Counting characters as they go past is the way to get a progress
    figure out of a streaming parse. It is approximate for non-ASCII text, since the
    total is a byte count, which is fine for a progress bar.
    """
    for line in handle:
        consumed[0] += len(line)
        yield line


def _picker(
    header: list[str], keep: Selection, path: Path
) -> tuple[Callable[[list[str]], tuple[str, ...]], list[str]]:
    """What picks the kept fields out of a row, and the names they are given."""
    from operator import itemgetter

    if callable(keep):
        wanted, names = (list(x) for x in keep(header))
    else:
        wanted, names = list(keep), list(keep)
    index = {name: i for i, name in enumerate(header)}
    missing = [name for name in wanted if name not in index]
    if missing:
        raise MalformedExportError(
            msg("export is missing expected column(s): {missing}", missing=", ".join(missing)),
            path=str(path),
        )
    positions = [index[name] for name in wanted]
    # itemgetter of one index returns the bare value, not a 1-tuple.
    pick = (
        itemgetter(*positions) if len(positions) > 1 else (lambda row, _i=positions[0]: (row[_i],))
    )
    return pick, names


def _text_frame(batch: list[tuple[str, ...]], names: list[str]) -> pl.DataFrame:
    return pl.DataFrame(
        dict(zip(names, zip(*batch, strict=True), strict=True)),
        schema={name: pl.String for name in names},
    )


def _resized_batch(sizer: AdaptiveBatch, on_resize: Callable[[str], None] | None) -> int:
    """The next batch's size, as the memory budget now allows; a change is said."""
    rows, note = sizer.observe()
    if note and on_resize is not None:
        on_resize(note)
    return rows


__all__ = ["Selection", "iter_csv_batches"]
