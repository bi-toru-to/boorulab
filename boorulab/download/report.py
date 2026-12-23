"""What happened to every post of a download, as data."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence
import polars as pl
from ..paths import write_parquet_atomic
from ..units import MB


#: How the reason of a kept but unverified file begins.
UNVERIFIED = "unverified: "
#: The reason given for a post whose name is held by another picture's file, which a
#: download checking existing files' md5 (``check_existing_md5``) leaves as it is.
ANOTHER_FILE = "another file is in the way: "

_REPORT_SCHEMA = {
    "id": pl.UInt32,
    "status": pl.String,
    "path": pl.String,
    "bytes": pl.UInt64,
    "url": pl.String,
    "reason": pl.String,
}


@dataclass
class DownloadReport:
    """What happened to every post, as data.

    It is held as a polars frame, so it stays small for a large run and joins back
    onto the posts. The tag-file and resize stages both need to know which file was
    saved, and with which extension.

    The statuses are ``ok`` (fetched), ``skipped`` (already there and the right
    size), ``missing`` (the CDN and every other source answered 404), ``failed`` (an
    error that outlasted the retries) and ``cancelled`` (never tried).

    An ``ok`` file from another source whose md5 is not the site's is another host's
    copy. Its reason starts with :data:`UNVERIFIED` (see :attr:`unverified`).
    """

    df: pl.DataFrame
    elapsed: float = 0.0
    bytes_downloaded: int = 0
    requested: int = 0
    cancelled: bool = False
    dest: str = ""

    @classmethod
    def empty(cls, dest: str = "") -> DownloadReport:
        """A report of a download that had nothing to do.

        ``dest`` is the folder the report is for.
        """
        return cls(df=pl.DataFrame(schema=_REPORT_SCHEMA), dest=dest)

    def __len__(self) -> int:
        return self.df.height

    def __repr__(self) -> str:
        return (
            f"<DownloadReport {self.counts()} "
            f"{self.bytes_downloaded / MB:,.1f}MB in {self.elapsed:.1f}s>"
        )

    def counts(self) -> dict[str, int]:
        """How many posts ended in each status."""
        if self.df.is_empty():
            return {}
        grouped = self.df.group_by("status").len().sort("status")
        return dict(zip(grouped["status"].to_list(), grouped["len"].to_list(), strict=True))

    def ids(self, status: str) -> list[int]:
        """The ids of the posts that ended in ``status``."""
        return self.df.filter(pl.col("status") == status)["id"].to_list()

    @property
    def ok(self) -> pl.DataFrame:
        """The posts whose file is on disk, whether fetched now or already there."""
        return self.df.filter(pl.col("status").is_in(["ok", "skipped"]))

    @property
    def unverified(self) -> pl.DataFrame:
        """The posts whose file came from another host and is not known to be the
        site's: kept, but not checked against the site's md5."""
        return self.df.filter(
            (pl.col("status") == "ok") & pl.col("reason").str.starts_with(UNVERIFIED)
        )

    @property
    def missing(self) -> pl.DataFrame:
        """The posts no source had a file for."""
        return self.df.filter(pl.col("status") == "missing")

    @property
    def failed(self) -> pl.DataFrame:
        """The posts whose download failed. Running again tries them again."""
        return self.df.filter(pl.col("status") == "failed")

    def accounts_for_all(self) -> bool:
        """Whether every requested post has exactly one outcome.

        A failure in any batch is reported, never only the last batch's.
        """
        return self.df.height == self.requested and self.df["id"].n_unique() == self.requested

    def paths(self) -> list[str]:
        """The paths of the files that were saved."""
        return self.ok["path"].to_list()

    def merge(self, other: DownloadReport) -> DownloadReport:
        """Add a later pass to this report. For the posts that pass tried again, its
        outcome replaces this one's."""
        if other.df.is_empty():
            return self
        kept = self.df.filter(~pl.col("id").is_in(other.df["id"].to_list()))
        return DownloadReport(
            df=pl.concat([kept, other.df]).sort("id"),
            elapsed=self.elapsed + other.elapsed,
            bytes_downloaded=self.bytes_downloaded + other.bytes_downloaded,
            requested=self.requested,
            cancelled=self.cancelled or other.cancelled,
            dest=self.dest or other.dest,
        )

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data, with each status's count."""
        return {
            "dest": self.dest,
            "requested": self.requested,
            "counts": self.counts(),
            "bytes_downloaded": self.bytes_downloaded,
            "elapsed": self.elapsed,
            "cancelled": self.cancelled,
            "complete": self.accounts_for_all(),
        }

    def describe(self) -> str:
        """One line for a person: how many posts ended in each status, how much was
        downloaded and how fast."""
        parts = ", ".join(f"{n} {status}" for status, n in sorted(self.counts().items()))
        rate = self.bytes_downloaded / self.elapsed / MB if self.elapsed > 0 else 0.0
        return (
            f"{parts or 'nothing to do'}; {self.bytes_downloaded / MB:,.1f} MB "
            f"in {self.elapsed:.1f}s ({rate:,.1f} MB/s)"
        )

    def save(self, path: str | os.PathLike[str]) -> Path:
        """Write the per-post outcomes to a parquet file at ``path``."""
        return write_parquet_atomic(self.df, path, compression="zstd")


@dataclass(slots=True)
class _Outcome:
    post_id: int
    status: str
    path: str
    nbytes: int
    url: str
    reason: str


def _report(
    outcomes: list[_Outcome],
    ids: Sequence[int],
    dest: str,
    elapsed: float,
    nbytes: int,
    cancelled: bool,
) -> DownloadReport:
    """Assemble the outcomes, filling in anything the run never reached."""
    seen = {o.post_id for o in outcomes}
    rows = list(outcomes)
    rows.extend(
        _Outcome(int(pid), "cancelled", "", 0, "", "not attempted")
        for pid in ids
        if int(pid) not in seen
    )
    frame = (
        pl.DataFrame(
            {
                "id": [r.post_id for r in rows],
                "status": [r.status for r in rows],
                "path": [r.path for r in rows],
                "bytes": [r.nbytes for r in rows],
                "url": [r.url for r in rows],
                "reason": [r.reason for r in rows],
            },
            schema=_REPORT_SCHEMA,
        ).sort("id")
        if rows
        else pl.DataFrame(schema=_REPORT_SCHEMA)
    )
    return DownloadReport(
        df=frame,
        elapsed=elapsed,
        bytes_downloaded=nbytes,
        requested=len(ids),
        cancelled=cancelled,
        dest=dest,
    )
