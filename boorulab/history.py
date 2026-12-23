"""A durable record of what was wanted and what was got.

"What I wanted" and "what I actually got" are different records and both earn their
keep: the first reproduces a selection later or resumes a job interrupted halfway,
against a database that has since moved on; the second is what you skip next time.
Keeping only the first and using it as a skip-list conflates them -- a post that failed
every source is recorded as wanted, skipped next time, and never attempted again.

So this is one append-only log with the distinction preserved, rather than two files
that can disagree. ``selected()`` is everything ever wanted, ``obtained()`` is what
landed on disk, and ``unobtained()`` is the difference -- the retry list.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Sequence

import polars as pl

from .paths import ensure_dirs
from . import formats
from .errors import ConfigError, UsageError
from .i18n import msg

#: A ledger's format, in its parquet metadata (see :mod:`boorulab.formats`).
LEDGER_FORMAT = 1

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .collect import PostSet
    from .download import DownloadReport

#: Statuses meaning the file is on disk. ``skipped`` counts: it means the downloader
#: found the file already present and the right size, which is obtained by any useful
#: definition.
ON_DISK = frozenset({"ok", "skipped"})

#: The file landed, but the save stopped before every step after the download had run
#: for it: its tag file may not be written, its picture not resized. Deliberately not in
#: :data:`ON_DISK`, so the next save into the folder selects the post again and finishes
#: it -- the download finds the file there, and the later steps run. A save records its
#: files so as they land, and :meth:`History.finish` gives them their real status once
#: every step is done; a save stopped, failed or killed in between leaves them so.
UNFINISHED = "unfinished"

#: Statuses meaning the folder holds the post's file, finished or not: BooruLab's own
#: file, which a later save may replace.
IN_FOLDER = ON_DISK | {UNFINISHED}

SCHEMA: dict[str, Any] = {
    "id": pl.UInt32,
    "md5": pl.String,
    "status": pl.String,
    "run": pl.String,
    "recorded_at": pl.Datetime("us"),
}


class History:
    """A log of post ids and what happened to each. Rows are added as posts are saved,
    and only :meth:`forget` and :meth:`clear` remove them.

    Each name has its own file, so "nature" and "reference-sheets" keep separate
    ledgers, and a recipe can carry its own. It is not safe to use from two threads
    at once. The whole file is rewritten when rows are added, which is cheap because
    it holds five narrow columns and no post data.
    """

    def __init__(self, path: str | os.PathLike[str], name: str = "") -> None:
        self.path = Path(path)
        self.name = name or self.path.stem

    def __repr__(self) -> str:
        state = f"{len(self):,} rows" if self.exists else "empty"
        return f"<History {self.name!r} ({state})>"

    def __len__(self) -> int:
        return self.frame().height

    @property
    def exists(self) -> bool:
        """Whether the record's file has been written yet."""
        return self.path.exists()

    # -- reading ------------------------------------------------------------------

    def frame(self) -> pl.DataFrame:
        """Every row recorded, the oldest first. Each row has its post's md5 where any
        row of that post has one."""
        if not self.path.exists():
            return pl.DataFrame(schema=SCHEMA)
        formats.check(
            pl.read_parquet_metadata(self.path).get(formats.KEY), LEDGER_FORMAT, self.path
        )
        return _fill_md5(pl.read_parquet(self.path))

    def ids_in(self, run: str, statuses: Iterable[str]) -> pl.Series:
        """The distinct ids recorded in ``run`` with one of ``statuses``. Only the
        matching rows and the id column are read from the file. Every save asks this
        of its folder, and :meth:`frame` would hold the whole ledger with its md5s."""
        if not self.path.exists():
            return pl.Series("id", [], dtype=SCHEMA["id"])
        formats.check(
            pl.read_parquet_metadata(self.path).get(formats.KEY), LEDGER_FORMAT, self.path
        )
        return (
            pl.scan_parquet(self.path)
            .filter((pl.col("run") == run) & pl.col("status").is_in(sorted(statuses)))
            .select(pl.col("id").unique())
            .collect()["id"]
        )

    def selected(self) -> list[int]:
        """Every post recorded, whatever became of it: what was wanted.

        Recording an outcome means the post was wanted. So this is the distinct ids
        across all statuses, not only those written as ``selected``.
        """
        return self._ids(None)

    def obtained(self) -> list[int]:
        """The posts known to be on disk: what was saved. The next run skips these."""
        return self._ids(ON_DISK)

    def unobtained(self) -> list[int]:
        """The posts that were wanted and never saved. A retry takes these.

        A post is here only while no recorded attempt succeeded. Trying again and
        succeeding takes it off the list, with no row rewritten.
        """
        got = set(self.obtained())
        return [i for i in self.selected() if i not in got]

    def md5s(self, status: Iterable[str] | None = None) -> list[str]:
        """The md5 of each post in the record, once each, in the order they were first
        recorded. ``status`` keeps only the posts in those statuses."""
        frame = self.frame()
        if status is not None:
            frame = frame.filter(pl.col("status").is_in(sorted(status)))
        return frame["md5"].drop_nulls().unique(maintain_order=True).to_list()

    def runs(self) -> list[str]:
        """The distinct run labels recorded, in the order first seen."""
        return self.frame()["run"].unique(maintain_order=True).to_list()

    def summary(self) -> dict[str, int]:
        """How many rows of the record each status has."""
        frame = self.frame()
        if frame.is_empty():
            return {}
        grouped = frame.group_by("status").len().sort("status")
        return dict(zip(grouped["status"].to_list(), grouped["len"].to_list(), strict=True))

    def _ids(self, status: Iterable[str] | None) -> list[int]:
        frame = self.frame()
        if status is not None:
            frame = frame.filter(pl.col("status").is_in(sorted(status)))
        return frame["id"].unique(maintain_order=True).to_list()

    # -- writing ------------------------------------------------------------------

    def record(
        self,
        source: PostSet | DownloadReport | pl.DataFrame,
        *,
        run: str = "",
        status: str | None = None,
        unfinished: bool = False,
    ) -> int:
        """Add what happened. Returns the number of rows added.

        A :class:`~boorulab.collect.PostSet` records ``selected``: these are the
        posts a query chose. A :class:`~boorulab.download.DownloadReport` records the
        downloader's own outcome for each post, failures included, so the record says
        what the run did.

        ``unfinished`` records the saved files as :data:`UNFINISHED`, because the
        save still has steps to run for them. :meth:`finish` then says they are done.

        ``run`` names the run the rows belong to. ``status`` records every row with
        that status, whatever the source says.
        """
        frame = _rows_from(source, status)
        if frame.is_empty():
            return 0
        if unfinished:
            frame = frame.with_columns(
                pl.when(pl.col("status").is_in(sorted(ON_DISK)))
                .then(pl.lit(UNFINISHED))
                .otherwise(pl.col("status"))
                .alias("status")
            )
        stamp = datetime.now(timezone.utc).replace(tzinfo=None)
        frame = frame.with_columns(
            pl.lit(run, dtype=pl.String).alias("run"),
            pl.lit(stamp, dtype=pl.Datetime("us")).alias("recorded_at"),
        ).select(list(SCHEMA))

        combined = pl.concat([self.frame(), frame]) if self.path.exists() else frame
        self._write(_fill_md5(combined))
        return frame.height

    def finish(self, source: DownloadReport | pl.DataFrame, *, run: str = "") -> int:
        """Say that every step of the save has run for the saved files of ``source``.
        Each one's latest :data:`UNFINISHED` row in ``run`` takes the downloader's
        outcome (``ok`` or ``skipped``). Returns the number of rows that did.

        The row is completed, and no row is added. A finished save's record reads as
        the downloader reported it, with one row for each post.
        """
        landed = _rows_from(source, None).filter(pl.col("status").is_in(sorted(ON_DISK)))
        if landed.is_empty() or not self.path.exists():
            return 0
        frame = self.frame().with_row_index("_row")
        latest = (
            frame.filter((pl.col("run") == run) & (pl.col("status") == UNFINISHED))
            .group_by("id")
            .agg(pl.col("_row").max())
            .join(landed.select("id", pl.col("status").alias("_real")), on="id")
            .select("_row", "_real")
        )
        if latest.is_empty():
            return 0
        done = (
            frame.join(latest, on="_row", how="left")
            .with_columns(pl.coalesce("_real", "status").alias("status"))
            .select(list(SCHEMA))
        )
        self._write(done)
        return latest.height

    def forget(self, ids: Sequence[int] | None = None, *, run: str | None = None) -> int:
        """Drop the rows for these posts, so they can be selected again. With ``run``,
        only that run's rows are dropped, and a post saved into another folder stays
        recorded there. With a run and no ids, the whole run is forgotten. Returns
        the number of rows dropped.

        Apart from :meth:`clear`, which deletes the whole record, this is the one call
        that removes rows. A log that only grows is useful only if removing something
        has to be asked for.

        ``ids`` are the posts' ids.

        With neither ids nor a run, it raises a ConfigError.
        """
        if ids is None and run is None:
            raise ConfigError(msg("name the posts or the run to forget"))
        if ids is not None and not ids:
            return 0
        frame = self.frame()
        drop = pl.lit(True)
        if ids is not None:
            drop = drop & pl.col("id").is_in(list(ids))
        if run is not None:
            drop = drop & (pl.col("run") == run)
        kept = frame.filter(~drop)
        self._write(kept)
        return frame.height - kept.height

    def relabel(self, run: str, to: str) -> int:
        """Make the rows of ``run`` rows of ``to``, for a folder that was renamed with
        its saved files still in it. Returns the number of rows that changed."""
        return self._relabel(run, to)

    def _rows_of(self, run: str) -> pl.DataFrame:
        """What tells the rows of ``run`` from any others, to leave them be later."""
        return self.frame().filter(pl.col("run") == run).select("id", "recorded_at")

    def _relabel(self, run: str, to: str, stay: pl.DataFrame | None = None) -> int:
        """:meth:`relabel`, but for the rows in ``stay``."""
        if run == to or not self.path.exists():
            return 0
        frame = self.frame()
        moves = frame["run"] == run
        if stay is not None and stay.height:
            kept = set(stay.rows())
            rows = frame.select("id", "recorded_at").iter_rows()
            moves &= pl.Series([row not in kept for row in rows], dtype=pl.Boolean)
        moved = int(moves.sum())
        if moved:
            self._write(
                frame.with_columns(
                    pl.when(moves)
                    .then(pl.lit(to, dtype=pl.String))
                    .otherwise(pl.col("run"))
                    .alias("run")
                )
            )
        return moved

    def clear(self) -> None:
        """Delete the record's file. The saved files stay where they are."""
        if self.path.exists():
            self.path.unlink()

    def _write(self, frame: pl.DataFrame) -> None:
        ensure_dirs(self.path.parent)
        # Sibling temp plus rename, so an interrupted write cannot leave a truncated
        # ledger where a complete one used to be.
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        frame.write_parquet(tmp, compression="zstd", metadata={formats.KEY: str(LEDGER_FORMAT)})
        os.replace(tmp, self.path)


def _fill_md5(frame: pl.DataFrame) -> pl.DataFrame:
    """Each row without an md5 takes its post's from the post's other rows.

    A download's rows carry no md5; the post's ``selected`` row, recorded before them,
    does, and it's the same post, so the same picture. The nearest earlier md5 wins (a
    post whose file the site replaced keeps the md5 it was saved with), else the next
    one. Done on reading too, so a ledger written before this keeps format 1 and still
    answers by md5.
    """
    if frame.is_empty() or not frame["md5"].has_nulls():
        return frame
    return frame.with_columns(pl.col("md5").forward_fill().backward_fill().over("id"))


def _rows_from(source: Any, status: str | None) -> pl.DataFrame:
    """Normalise a PostSet, a DownloadReport or a frame into (id, md5, status)."""
    frame = getattr(source, "df", source)
    if not isinstance(frame, pl.DataFrame):
        raise UsageError(
            f"cannot record {type(source).__name__}; pass a PostSet, a DownloadReport "
            "or a DataFrame with an 'id' column"
        )
    if frame.is_empty():
        return pl.DataFrame(schema={k: SCHEMA[k] for k in ("id", "md5", "status")})

    has_status = "status" in frame.columns
    if status is not None:
        status_expr = pl.lit(status, dtype=pl.String)
    elif has_status:
        status_expr = pl.col("status").cast(pl.String)
    else:
        status_expr = pl.lit("selected", dtype=pl.String)

    md5 = pl.col("md5").cast(pl.String) if "md5" in frame.columns else pl.lit(None, dtype=pl.String)
    return frame.select(
        pl.col("id").cast(pl.UInt32),
        md5.alias("md5"),
        status_expr.alias("status"),
    )


__all__ = ["History", "IN_FOLDER", "ON_DISK", "UNFINISHED"]
