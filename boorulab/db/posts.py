"""Building ``posts.parquet`` from the posts export.

The export is roughly 5.7 GB uncompressed and about 9 million rows, so nothing here
materialises the whole CSV. The build runs in two stages because the two orderings it
needs conflict: repairing blank dates wants rows in ``id`` order, and the final layout
wants them in ``score`` order so that row-group statistics let a ``min_score``
predicate skip most of the file without decoding it.

Three decisions are worth knowing about.

**Nothing is inferred.** Every column is read as text and cast deliberately, because
inference on a file this size fails late and silently.

**Unknown values never delete a row.** ``is_deleted`` is filtered with ``ne_missing``
rather than ``== 'f'``. A blank cell parses as null, and under three-valued logic both
``null == 'f'`` and ``null != 't'`` are null, so either comparison drops the row --
irreversibly here, in a way the query-time equivalent is not, because a row that never
reaches the parquet cannot be recovered by any later policy. A value that is neither
blank, ``t`` nor ``f`` stops the build: whether such a post is deleted isn't known.

**Expensive passes are conditional.** Both the tag-vocabulary union scan and the date
interpolation are skipped when a cheap check shows they are unnecessary, which on the
real export is the common case.

**The site says how to read it.** Which header holds each column, how its text is
written and which rows to leave out all come from the workspace's
:class:`~boorulab.sites.Site`; this module only applies them. The e621 profile states
them, and this module has nothing of e621's own.
"""

from __future__ import annotations

import time
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Sequence

import polars as pl

from .. import schema
from ..errors import MalformedExportError
from ..events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from ..memory import AdaptiveBatch, MemoryBudget
from ..paths import DbPaths, ensure_dirs
from ..units import GIB, MB
from .common import (
    POSTS_BUILD_ROOM,
    BuildReport,
    count_physical_lines,
    decompress,
    iter_csv_batches,
    require_space,
)
from .post_rows import (
    _observe_domains,
    _transform_batch,
    _typed_batch,
)
from .post_bands import (
    _clear_parts,
    _drop_parts,
    _finalise,
    _part_dir,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


def build_posts_parquet(
    source: Path,
    paths: DbPaths,
    tag_vocab_path: Path,
    *,
    work_dir: Path | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    keep_csv: bool = False,
    keep_intermediate: bool = False,
    row_group_size: int = 262_144,
    count_lines: bool = True,
    budget: MemoryBudget | None = None,
    site: Site | str | None = None,
) -> BuildReport:
    """Read the posts export and write ``posts.parquet``, reading it as ``site`` says."""
    from ..sites import get_site

    site = get_site(site)
    reporter = reporter or NullReporter()
    work_dir = work_dir or paths.work_dir
    report = BuildReport(source=source.name, site=site.name)
    started = time.monotonic()

    with Stage(msg("build posts"), reporter, cancel=cancel) as stage:
        ensure_dirs(paths.db_dir, work_dir)

        csv_path = source
        if source.suffix == ".gz":
            # Roughly 3.2x expansion on the real export, plus room for the
            # intermediate parquet; fail early rather than halfway through.
            require_space(
                work_dir,
                int(source.stat().st_size * POSTS_BUILD_ROOM),
                "the decompressed export",
            )
            csv_path = decompress(
                source, work_dir / source.name[:-3], reporter=reporter, cancel=cancel
            )

        vocab = pl.read_parquet(tag_vocab_path, columns=["local_id", "name"]).sort("local_id")
        tag_names = vocab["name"].to_list()
        stage.note(f"tag vocabulary: {len(tag_names):,} names", vocab_size=len(tag_names))
        cancel.check()

        budget = budget or MemoryBudget()
        budget_bytes = budget.resolve()
        stage.note(f"memory budget: {budget.describe()}", budget_bytes=budget_bytes)

        intermediate = work_dir / "posts_stage1.parquet"
        try:
            report_domains, rows = _write_intermediate(
                csv_path,
                intermediate,
                tag_names,
                stage,
                cancel,
                report,
                row_group_size=row_group_size,
                budget_bytes=budget_bytes,
                site=site,
                source=source,
            )
        except MalformedExportError:
            if not keep_intermediate:
                _drop_parts(_part_dir(intermediate))
            raise
        report.rows = rows
        report.domains.update(report_domains)
        cancel.check()

        if count_lines:
            physical = count_physical_lines(csv_path)
            report.physical_lines = physical
            stage.note(
                f"{physical - rows - 1:,} extra physical lines came from multi-line "
                f"quoted fields (description, source)",
                embedded_newlines=physical - rows - 1,
            )

        _finalise(
            intermediate,
            paths.posts,
            stage,
            cancel,
            report,
            row_group_size=row_group_size,
            budget_bytes=budget_bytes,
            site=site,
        )

        report.output_bytes = sum(f.stat().st_size for f in paths.posts.glob("*.parquet"))
        report.notes["posts.parquet_rows"] = report.rows
        report.notes["posts.parquet size"] = f"{report.output_bytes / MB:.1f} MB"
        report.elapsed = time.monotonic() - started
        report.emit(stage)

        if not keep_intermediate:
            _drop_parts(_part_dir(intermediate))
        if csv_path != source and not keep_csv:
            csv_path.unlink(missing_ok=True)

    return report


def build_posts_from_frames(
    batches: Iterable[pl.DataFrame],
    paths: DbPaths,
    tag_vocab_path: Path,
    *,
    source_name: str,
    total_rows: int | None = None,
    blank: Iterable[str] = (),
    work_dir: Path | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    keep_intermediate: bool = False,
    row_group_size: int = 262_144,
    budget: MemoryBudget | None = None,
    site: Site | str | None = None,
) -> BuildReport:
    """Write ``posts/`` from canonical, typed batches -- a BooruLab export's posts.

    The same two stages as the export build: encode tags and write parts, then repair
    blank dates and write score bands. Only the parsing differs: these columns are
    already typed. ``blank`` names the columns the source holds no values for.
    """
    from ..sites import get_site

    site = get_site(site)
    reporter = reporter or NullReporter()
    work_dir = work_dir or paths.work_dir
    report = BuildReport(source=source_name, site=site.name)
    started = time.monotonic()

    with Stage(msg("build posts"), reporter, cancel=cancel) as stage:
        ensure_dirs(paths.db_dir, work_dir)
        tag_names = (
            pl.read_parquet(tag_vocab_path, columns=["local_id", "name"])
            .sort("local_id")["name"]
            .to_list()
        )
        tag_enum = pl.Enum(tag_names)
        budget = budget or MemoryBudget()
        budget_bytes = budget.resolve()
        intermediate = work_dir / "posts_stage1.parquet"
        part_dir = _part_dir(intermediate)
        _clear_parts(part_dir)
        ensure_dirs(part_dir)

        rows = parts = missing_refs = rows_with_missing = 0
        with Stage(
            msg("read posts"), stage.reporter, total=total_rows, unit=msg("posts"), cancel=cancel
        ) as reading:
            for batch in batches:
                cancel.check()
                frame = _typed_batch(batch, tag_enum, site)
                if frame.height:
                    missing_refs += int(frame["_n_missing"].sum() or 0)
                    rows_with_missing += int((frame["_n_missing"] > 0).sum() or 0)
                    frame.drop("_n_missing", "_bad_date").write_parquet(
                        part_dir / f"part_{parts:05d}.parquet",
                        compression="zstd",
                        row_group_size=row_group_size,
                    )
                    rows += frame.height
                    parts += 1
                reading.advance(batch.height)
                del batch, frame
        if not rows:
            raise MalformedExportError(
                msg("{source_name} holds no posts to build from", source_name=source_name)
            )
        report.rows = rows
        report.blank_columns["posts"] = [c for c in dict.fromkeys(blank) if c in schema.POSTS]
        report.notes["missing tag references"] = missing_refs
        report.notes["posts with missing tags"] = rows_with_missing
        if missing_refs:
            stage.note(
                f"WARNING {missing_refs:,} tag references across "
                f"{rows_with_missing:,} posts are absent from the export's tags "
                "table and were dropped",
                missing_tag_refs=missing_refs,
            )
        report.domains.update(_observe_domains(part_dir, stage, site))
        _finalise(
            intermediate,
            paths.posts,
            stage,
            cancel,
            report,
            row_group_size=row_group_size,
            budget_bytes=budget_bytes,
            site=site,
        )
        report.output_bytes = sum(f.stat().st_size for f in paths.posts.glob("*.parquet"))
        report.notes["posts.parquet_rows"] = report.rows
        report.notes["posts.parquet size"] = f"{report.output_bytes / MB:.1f} MB"
        report.elapsed = time.monotonic() - started
        report.emit(stage)
        if not keep_intermediate:
            _drop_parts(part_dir)
    return report


def _write_intermediate(
    csv_path: Path,
    target: Path,
    tag_names: list[str],
    stage: Stage,
    cancel: Cancellation,
    report: BuildReport,
    *,
    row_group_size: int,
    budget_bytes: int,
    site: Site,
    source: Path,
) -> tuple[dict[str, list[str]], int]:
    """Stage 1: parse, cast, encode tags, and write parts in the export's own id order.

    Reads through :func:`iter_csv_batches` rather than polars. Polars cannot stream a
    CSV whose quoted fields contain newlines -- there are no findable record boundaries
    without parsing from the start, so the file cannot be split and the reader buffers
    it whole. Measured on the real 6.17 GB export, even
    ``scan_csv(...).select(three columns).collect()`` peaked above 5 GB, and neither
    projection pushdown nor ``collect_batches`` helped. The file size sets the floor.

    Each batch becomes its own parquet part; stage 2 reads them back with a glob. Peak
    memory is then set by ``batch_rows``, not by the export, and cancellation lands
    between batches.

    Returns the observed categorical domains and the kept row count.
    """
    tag_enum = pl.Enum(tag_names)
    sizer = AdaptiveBatch(budget_bytes)
    part_dir = _part_dir(target)
    _clear_parts(part_dir)
    ensure_dirs(part_dir)

    total_bytes = csv_path.stat().st_size
    parts = _Parts(part_dir, row_group_size)
    mapped = []

    def select(header: list[str]) -> tuple[Sequence[str], Sequence[str]]:
        """Line the export's header up with the site's declaration, once it is read."""
        mapping = site.export_spec().posts.map_header(
            header, table="posts", site=site.name, path=str(source)
        )
        mapped.append(mapping)
        return mapping.read(), mapping.names()

    with Stage(
        msg("parse posts"), stage.reporter, total=total_bytes, unit=msg("bytes"), cancel=cancel
    ) as parsing:
        last_offset = 0

        def progress(offset: int, _total: int) -> None:
            nonlocal last_offset
            parsing.advance(offset - last_offset, detail=msg("{rows:,} rows kept", rows=parts.rows))
            last_offset = offset

        batches = iter_csv_batches(
            csv_path,
            select,
            batch_rows=sizer.rows,
            sizer=sizer,
            cancel=cancel,
            on_progress=progress,
            on_resize=lambda note: parsing.note(note),
        )
        with closing(batches):  # so that a refused export's file can be deleted at once
            for batch in batches:
                frame = _transform_batch(batch, tag_enum, mapped[0], site)
                sizer.sample()
                parts.write(batch.height, frame)
                del batch, frame

    if mapped:
        report.blank_columns["posts"] = list(mapped[0].nulls())
        report.notes.update(mapped[0].notes())
        for key, value in mapped[0].notes().items():
            stage.note(f"{key}: {value}")
    left_out = "left out"
    if mapped and mapped[0].drop_rows is not None:  # by the name this file has for it
        left_out = f"left out by {mapped[0].rule} in {list(mapped[0].drop_rows.values)}"
    stage.note(
        f"{parts.seen:,} rows read, {parts.rows:,} kept in {parts.count:,} parts "
        f"({parts.seen - parts.rows:,} {left_out})",
        rows_read=parts.seen,
        rows_kept=parts.rows,
        parts=parts.count,
    )
    stage.note(
        f"settled on {sizer.rows:,}-row batches; peak "
        f"{sizer.peak / GIB:.2f} GB of a {budget_bytes / GIB:.2f} GB budget",
        final_batch_rows=sizer.rows,
        peak_bytes=sizer.peak,
    )
    parts.say_damage(stage, report)
    return _observe_domains(part_dir, stage, site), parts.rows


class _Parts:
    """Stage 1's parts as they are written, and what was counted on the way."""

    def __init__(self, directory: Path, row_group_size: int) -> None:
        self.directory, self.row_group_size = directory, row_group_size
        self.seen = self.rows = self.count = 0
        self.missing_refs = self.rows_with_missing = self.bad_dates = 0

    def write(self, read: int, frame: pl.DataFrame) -> None:
        """Write the rows kept of a batch of ``read`` rows as the next part."""
        self.seen += read
        if not frame.height:
            return
        self.missing_refs += int(frame["_n_missing"].sum() or 0)
        self.rows_with_missing += int((frame["_n_missing"] > 0).sum() or 0)
        self.bad_dates += int(frame["_bad_date"].sum() or 0)
        frame.drop("_n_missing", "_bad_date").write_parquet(
            self.directory / f"part_{self.count:05d}.parquet",
            compression="zstd",
            row_group_size=self.row_group_size,
        )
        self.rows += frame.height
        self.count += 1

    def say_damage(self, stage: Stage, report: BuildReport) -> None:
        """Note the tag references and dates the export got wrong, or that none were."""
        if self.missing_refs:
            stage.note(
                f"WARNING {self.missing_refs:,} tag references across "
                f"{self.rows_with_missing:,} posts are absent from the tags export and "
                "were dropped; rebuild with a matching export pair",
                missing_tag_refs=self.missing_refs,
            )
        else:
            stage.note("every tag reference resolved against the vocabulary")
        report.notes["missing tag references"] = self.missing_refs
        report.notes["posts with missing tags"] = self.rows_with_missing
        if self.bad_dates:
            stage.note(
                f"WARNING {self.bad_dates:,} created_at values could not be read and were "
                "estimated from neighbouring ids, as blanks are; the export's timestamp "
                "format may have changed",
                unparseable_created_at=self.bad_dates,
            )
        report.notes["unparseable created_at"] = self.bad_dates
