"""The posts table's final form: the intermediate parts sorted by score into bands sized
to the memory budget, dates repaired, and the census of what the build wrote.
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Iterator
import polars as pl
from ..events import Cancellation, Stage
from ..paths import ensure_dirs
from .common import (
    BuildReport,
    check_canary,
    null_census,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


def _part_dir(target: Path) -> Path:
    return target.parent / f"{target.stem}_parts"


def _clear_parts(part_dir: Path) -> None:
    if part_dir.is_dir():
        for old in part_dir.glob("*.parquet"):
            old.unlink()


def _drop_parts(part_dir: Path) -> None:
    """Delete a build's parts and their folder. What is in use, or isn't a part, stays: the
    build is done or refused by now, and that is what is said."""
    with suppress(OSError):
        _clear_parts(part_dir)
        part_dir.rmdir()


def _finalise(
    intermediate: Path,
    target: Path,
    stage: Stage,
    cancel: Cancellation,
    report: BuildReport,
    *,
    row_group_size: int,
    budget_bytes: int,
    site: Site,
) -> None:
    """Stage 2: repair blank dates, then write score-ordered without a global sort.

    A single ``sort('score').sink_parquet(...)`` would materialise every row -- on the
    real export roughly 3 GB before the sort's own working copy, which on a 15.4 GB
    machine is the difference between resident and swapping. Both steps here are
    therefore bounded:

    * dates are repaired in a two-column frame, ~100 MB rather than the whole table;
    * rows are written in score bands, one band in memory at a time.

    The output is a directory of parquet parts, each covering a contiguous score range.
    That prunes better than row groups inside one file -- polars can skip an entire
    file from its statistics -- and it is what makes the bounded write possible at all,
    since parquet cannot be appended to.
    """
    parts = _part_dir(intermediate) / "*.parquet"
    dates = _repair_dates(parts, stage, report, site)
    cancel.check()

    histogram, total_rows = _score_histogram(parts)
    sizer = _BandSizer(budget_bytes, total_rows, stage)
    bands = list(_walk_bands(histogram, sizer))
    cancel.check()

    _clear_parts(target)
    ensure_dirs(target)
    written = 0

    with Stage(
        msg("write posts"), stage.reporter, total=total_rows, unit=msg("rows"), cancel=cancel
    ) as writing:
        for index, (high, low, band_rows) in enumerate(bands):
            chunk = (
                pl.scan_parquet(parts)
                .filter(
                    pl.col("score").is_between(low, high, closed="both")
                    if index < len(bands) - 1
                    else pl.col("score").le(high) | pl.col("score").is_null()
                )
                .collect()
            )
            if chunk.height:
                flagged = "created_at_estimated" in chunk.columns
                if dates is None:
                    # Nothing needed repairing, so the dates already in the band are
                    # correct. Skipping the join is not a micro-optimisation: it builds
                    # a hash table over every row of the table once per band, and on an
                    # export with no blank dates it buys nothing at all. A BooruLab
                    # export may already say which of its dates were estimated.
                    chunk = chunk.with_columns(
                        pl.col("created_at_estimated").fill_null(False)
                        if flagged
                        else pl.lit(False).alias("created_at_estimated")
                    )
                else:
                    chunk = chunk.drop(
                        "created_at", *(["created_at_estimated"] if flagged else [])
                    ).join(dates, on="id", how="left")
                chunk = chunk.sort("score", descending=True, nulls_last=True)
                chunk.write_parquet(
                    target / f"part_{index:04d}.parquet",
                    compression="zstd",
                    statistics=True,
                    row_group_size=row_group_size,
                )
                written += chunk.height
            writing.advance(band_rows, detail=msg("score {high}..{low}", high=high, low=low))
            del chunk

    report.notes["output parts"] = len(bands)
    report.notes["band rows"] = sizer.target
    _collect_census(target, report, site)


def _repair_dates(
    parts: Path, stage: Stage, report: BuildReport, site: Site
) -> pl.DataFrame | None:
    """Interpolate blank ``created_at`` values in a narrow two-column frame.

    Pulling only ``id`` and ``created_at`` keeps this near 100 MB on the real export
    instead of the several gigabytes a whole-table sort would need. The repaired
    values are joined back per band. Only for a site whose ids follow upload time;
    otherwise a blank date stays blank -- unknown, which every filter keeps.
    """
    scanned = pl.scan_parquet(parts)
    # A BooruLab export carries the flags of dates its source estimated; they stay set.
    flagged = "created_at_estimated" in scanned.collect_schema().names()
    dates = scanned.select(
        "id", "created_at", *(["created_at_estimated"] if flagged else [])
    ).collect()
    if not flagged:
        dates = dates.with_columns(pl.lit(False).alias("created_at_estimated"))
    blank = int(dates["created_at"].null_count())
    report.notes["blank created_at"] = blank

    if not blank:
        stage.note("no blank created_at values; skipping interpolation and the join")
        return None
    if not site.ids_follow_time:
        stage.note(
            f"{blank:,} blank created_at values left blank: {site.name}'s ids "
            "do not follow upload time, so no date can be estimated from them"
        )
        return None

    stage.note(
        f"interpolating {blank:,} blank created_at values from neighbouring ids",
        blank_created_at=blank,
    )
    # id increases monotonically with upload time, so a blank date is recoverable by
    # interpolating between the nearest posts that have one, weighted by how far apart
    # their ids are. Runs of blanks at either end of the id range have no neighbour on
    # one side, so the fills clamp them to the nearest known value.
    return (
        dates.sort("id")
        .with_columns(
            (
                pl.col("created_at").is_null() | pl.col("created_at_estimated").fill_null(False)
            ).alias("created_at_estimated")
        )
        .with_columns(
            pl.col("created_at")
            .cast(pl.Int64)
            .interpolate_by(pl.col("id"))
            .forward_fill()
            .backward_fill()
            .round()
            .cast(pl.Datetime("us"))
            .alias("created_at")
        )
    )


#: Working bytes per row while a band is held in memory, used to turn a memory budget
#: into a band size.
#:
#: Measured, not derived. Estimating it from the compressed parquet (147 B/row) gave
#: 500 and was wrong by roughly eight times: a 735,181-row band actually peaked around
#: 3.1 GB above baseline. Re-measured after the join was made conditional; the band
#: is still decompressed and then sorted, each step holding its own copy.
_STAGE2_BYTES_PER_ROW = 6144


#: Never go below this many rows per band, or the part count explodes for no gain.
_MIN_BAND_ROWS = 50_000


#: Never go above one sixteenth of the table, so a min_score query can always skip most
#: of the output. Without this a generous budget produces a handful of huge parts and
#: quietly undoes the pruning the banding exists to provide.
_MIN_BAND_COUNT = 16


def _score_histogram(parts: Path) -> tuple[pl.DataFrame, int]:
    """Row count per distinct score, highest first.

    Score is a small-domain integer -- 5,889 distinct values across 5.9 million rows on
    the real export -- so one narrow scan gives exact band sizes, with no need for
    approximate quantiles.
    """
    histogram = (
        pl.scan_parquet(parts)
        .select("score")
        .group_by("score")
        .len()
        .collect()
        .sort("score", descending=True, nulls_last=True)
    )
    return histogram, int(histogram["len"].sum())


class _BandSizer:
    """Chooses how many rows go in a band, correcting from what each band really cost.

    The band size follows the budget, but be clear about what that does and does not
    control. Measured across four real builds, shrinking bands from 735k to 367k to
    291k rows moved the stage peak only 3.71 -> 3.05 -> 2.78 GB: strongly sub-linear,
    because the peak is dominated by polars scanning dozens of stage-1 parts in
    parallel, not by the band. ``--threads`` is the lever for that; the band size sets
    the floor.

    Measuring a band's cost from resident memory and recutting the rest was tried and
    made things *worse* -- 4.02 GB. The baseline is captured after stage 1, when the
    allocator arena is already warm, so band allocations reuse it, the measured growth
    reads low, and the correction grows the bands instead of shrinking them. Process
    RSS deltas do not measure one operation's cost against a warm allocator.
    """

    __slots__ = ("budget", "total_rows", "stage", "target")

    def __init__(self, budget: int, total_rows: int, stage: Stage) -> None:
        self.budget = budget
        self.total_rows = total_rows
        self.stage = stage
        self.target = self._clamp(budget // _STAGE2_BYTES_PER_ROW)

    def _clamp(self, rows: int) -> int:
        # Bounded at both ends: by the budget, and by a minimum part count, so a
        # generous budget cannot quietly collapse the output into a few huge files and
        # undo the pruning the banding exists to provide.
        upper = max(self.total_rows // _MIN_BAND_COUNT, 1)
        return max(_MIN_BAND_ROWS, min(rows, upper))


def _walk_bands(histogram: pl.DataFrame, sizer: _BandSizer) -> Iterator[tuple[int, int, int]]:
    """Cut the score range into (high, low, rows) bands of about ``sizer.target`` rows.

    Reads the target fresh on every band, so a correction mid-stage takes effect on the
    bands that follow.
    """
    high: int | None = None
    running = 0
    lowest: int | None = None
    unscored = 0
    for score, count in zip(histogram["score"].to_list(), histogram["len"].to_list(), strict=True):
        if score is None:
            unscored = count
            continue
        lowest = score
        if high is None:
            high = score
        running += count
        if running >= sizer.target:
            yield (high, score, running)
            high = None
            running = 0
    if high is not None and lowest is not None:
        yield (high, lowest, running)
    elif lowest is None and unscored:
        # A site that gives no scores at all (Safebooru): one band, as the last band
        # always holds the posts with no score.
        yield (0, 0, unscored)


def _collect_census(target: Path, report: BuildReport, site: Site) -> None:
    """Null census and md5 canary, measured on the finished output.

    Columns the site does not supply at all are left out of the census: a column that
    is blank by declaration says nothing about the export.
    """
    absent = set(site.absent("posts"))
    columns = [
        c
        for c in (
            "md5",
            "created_at",
            "score",
            "fav_count",
            "image_width",
            "image_height",
            "duration",
            "parent_id",
            "file_size",
            "up_score",
        )
        if c not in absent
    ]
    # Every row, streamed: the census is counted, the table never held whole.
    posts = pl.scan_parquet(target / "*.parquet").select(columns)
    report.nulls = null_census(posts)
    report.canary_bad_md5 = check_canary(posts, pattern=site.md5_pattern)
