"""Writing tag files: a sidecar ``.txt`` beside each post's file, and the counts.

The only part of tag files with side effects. Sidecars are named after the file that
actually landed (from a download report) or after the naming options; posts are rendered
a chunk at a time, so memory is set by the chunk, not the selection -- measured at
+370 MB above the loaded selection for 91,158 posts. The files themselves are the slow
part -- about 0.4 ms each to create on Windows -- which is why a file whose content is
unchanged is left alone.
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Mapping

import polars as pl

from .errors import Cancelled, ConfigError, UsageError
from .events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from .paths import path_expr
from .tagfiles.pipeline import TagPipeline, distinct_tags
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    from .collect import PostSet
    from .download.report import DownloadReport
    from .options.stage_options import DownloadOptions
    from .options import TagFileOptions


STAGE = "tag_files"  # the name it has in a profile's stages, so a UI matches them


# --------------------------------------------------------------------- the writer


@dataclass
class TagFileReport:
    """What the tag file writer did for each post, and what the files contain.

    ``df`` is ``(id, path, status)``. The status is ``written``, ``unchanged``,
    ``no_file`` (the post's file was never saved, so no tag file was written),
    ``separate`` (written to the ``tag_files_no_post`` folder) or ``cancelled`` (the
    run was stopped before reaching it, and running again finishes the job).

    ``counts`` is ``(tag, category, count)`` over every file written or found
    unchanged, taken from the entries the lines were joined from. ``category`` is
    null for a tag that a step put before or after the others, which belongs to no
    category.
    """

    df: pl.DataFrame
    counts: pl.DataFrame
    elapsed: float = 0.0
    dest: str = ""
    #: The site whose category names the counts are filed under.
    site: Any = None

    def __len__(self) -> int:
        return self.df.height

    def summary(self) -> dict[str, int]:
        """How many posts ended in each status."""
        grouped = self.df.group_by("status").len().sort("status")
        return dict(zip(grouped["status"].to_list(), grouped["len"].to_list(), strict=True))

    def describe(self) -> str:
        """The report in one line: the count of each status, and the time taken."""
        parts = ", ".join(f"{n:,} {status}" for status, n in self.summary().items())
        return f"{parts or 'nothing to do'} in {self.elapsed:.1f}s"

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data: the folder, the count of each status, how many
        distinct tags, and the time taken."""
        return {
            "dest": self.dest,
            "counts": self.summary(),
            "distinct_tags": self.counts["tag"].n_unique() if self.counts.height else 0,
            "elapsed": self.elapsed,
        }

    def save(self, path: str | os.PathLike[str]) -> Path:
        """Write each post's outcome to a parquet file at ``path``, in the shape the
        other reports save."""
        from .paths import write_parquet_atomic

        return write_parquet_atomic(self.df, path, compression="zstd")

    def tag_counts(self, category: str | None = None) -> pl.DataFrame:
        """``(tag, count)``, most common first. With ``category``, only that category's
        tags."""
        frame = self.counts
        if category is not None:
            from .sites import site_of

            code = site_of(self.site).category_code(category)
            frame = frame.filter(pl.col("category") == code)
        return (
            frame.group_by("tag")
            .agg(pl.col("count").sum())
            .sort(["count", "tag"], descending=[True, False])
        )

    def save_counts(self, directory: str | os.PathLike[str]) -> list[Path]:
        """Write ``tags.csv``, and one ``<category>.csv`` for each category present,
        into ``directory``.

        Rows are sorted by count, highest first, then by name. Every file is made
        from the same counts, so ``tags.csv`` and the category files always agree.
        """
        from .paths import ensure_dirs
        from .sites import site_of

        site = site_of(self.site)
        target = Path(directory)
        ensure_dirs(target)
        written = []
        overall = self.tag_counts()
        if overall.height:
            path = target / "tags.csv"
            overall.write_csv(path)
            written.append(path)
        for code in sorted(self.counts["category"].drop_nulls().unique().to_list()):
            name = site.category_name(int(code))
            path = target / f"{name}.csv"
            self.tag_counts(name).rename({"tag": name}).write_csv(path)
            written.append(path)
        return written


def _sidecar(path: pl.Expr) -> pl.Expr:
    """``a/b/123.png`` -> ``a/b/123.txt``, for a whole column at once. The stem is
    everything before the last dot, since the planner always ends a name with its
    extension; a path with no dot keeps all of itself."""
    head = path.str.replace(r"\.[^.]*$", "")
    return pl.when(head == "").then(path).otherwise(head) + pl.lit(".txt")


def _targets(
    posts: PostSet | pl.DataFrame,
    frame: pl.DataFrame,
    *,
    dest: str | os.PathLike[str] | None,
    report: DownloadReport | None,
    options: DownloadOptions,
    vocab: TagVocab,
    extra: Mapping[str, Any] | None,
    missing: str,
    named: bool = False,
) -> pl.DataFrame:
    """``(id, path, status)``: where each post's sidecar goes, if anywhere."""
    from .download import plan_downloads

    if (dest is None) == (report is None):
        raise ConfigError(
            msg("give exactly one of dest= (a directory) or report= (a DownloadReport)"),
            field_path=("dest",),
        )
    if dest is not None:  # and so no report: exactly one was given
        plan = plan_downloads(
            posts if hasattr(posts, "df") else frame, dest, options, vocab=vocab, extra=extra
        )
        return plan.select(
            "id",
            _sidecar(pl.col("path")).alias("path"),
            pl.lit("pending").alias("status"),
        )

    landed = pl.col("status").is_in(["ok", "skipped"])
    if report is None:  # unreachable: exactly one of dest and report was given
        raise UsageError("give dest= or report=")
    rows = report.df.select("id", "status", "path")
    if not named:
        rows = rows.with_columns(_sidecar(pl.col("path")).alias("path"))
    root = Path(report.dest).as_posix().rstrip("/") if report.dest else ""
    if missing == "separate":
        elsewhere = path_expr(
            root, pl.lit("tag_files_no_post"), pl.col("path").str.extract(r"([^/\\]+)$")
        )
        return rows.select(
            "id",
            pl.when(landed).then(pl.col("path")).otherwise(elsewhere).alias("path"),
            pl.when(landed).then(pl.lit("pending")).otherwise(pl.lit("separate")).alias("status"),
        )
    return rows.select(
        "id",
        "path",
        pl.when(landed).then(pl.lit("pending")).otherwise(pl.lit("no_file")).alias("status"),
    )


def _write_one(path: str, data: bytes) -> str:
    """Write one sidecar, unless it already says exactly this.

    Rendering 91,158 lines takes about a second; writing them is the other seventy, at
    roughly 0.7 ms per file on Windows. The common case -- a file that does not exist
    yet -- is therefore an exclusive create, one call, which measured 0.36 ms per file
    against 0.70 for stat-then-write-then-rename. That is safe without the rename: a
    run interrupted mid-write leaves a short file, which the next run sees as
    different and replaces atomically through the slower path below.
    """
    target = Path(path)
    try:
        with open(target, "xb") as handle:
            handle.write(data)
        return "written"
    except FileExistsError:  # there already: compared below
        pass
    except FileNotFoundError:
        target.parent.mkdir(parents=True, exist_ok=True)
        return _write_one(path, data)
    try:
        if target.stat().st_size == len(data) and target.read_bytes() == data:
            return "unchanged"
    except OSError:  # unreadable: written again below
        pass
    partial = target.with_name(target.name + ".part")
    partial.write_bytes(data)
    os.replace(partial, target)
    return "written"


def write_tag_files(
    posts: PostSet | pl.DataFrame,
    pipeline: TagPipeline | Any = None,
    *,
    dest: str | os.PathLike[str] | None = None,
    report: DownloadReport | None = None,
    options: DownloadOptions | None = None,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    missing: Literal["skip", "separate"] = "skip",
    named: bool = False,
    chunk: int = 20_000,
    newline: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> TagFileReport:
    """Write a sidecar ``.txt`` beside each post's file.

    Give ``report=`` -- the :class:`~boorulab.download.DownloadReport` of the download --
    and sidecars are named after what actually landed, so a post recovered from its
    source as ``.jpg`` gets a ``.txt`` beside the ``.jpg``; posts that never landed get
    no file, or ``missing="separate"`` writes them to ``tag_files_no_post/``. Or give ``dest=`` and
    ``options=`` to name sidecars by the same
    filename template a download would use, whether or not anything was downloaded.

    ``named=True`` takes the report's paths as the tag files' own, not their
    pictures': another site's tag file beside a picture, named by a template.

    ``pipeline`` is a :class:`TagPipeline`, or a ``TagFileOptions`` (the simple form a
    GUI edits), or ``None`` for :meth:`TagPipeline.default`.

    Works in chunks of ``chunk`` posts, so memory is set by the chunk, not the
    selection. A file whose content is unchanged is not rewritten.
    """
    from .options import DownloadOptions

    started = time.perf_counter()
    pipeline = _as_pipeline(pipeline)
    frame = posts.df if hasattr(posts, "df") else posts
    vocab = vocab or getattr(getattr(posts, "workspace", None), "vocab", None)
    if vocab is None:
        raise ConfigError(
            msg(
                "writing tag files needs the tag vocabulary; pass a PostSet from a loaded workspace, or vocab="
            ),
            field_path=("vocab",),
        )
    if chunk < 1:
        raise ConfigError(msg("chunk must be at least 1"), field_path=("chunk",))

    targets = _targets(
        posts,
        frame,
        dest=dest,
        report=report,
        options=options or DownloadOptions(),
        vocab=vocab,
        extra=extra,
        missing=missing,
        named=named,
    )
    to_write = targets.filter(pl.col("status") != "no_file")
    frame = frame.with_columns(pl.col("id").cast(pl.UInt32)).join(
        to_write.select("id"), on="id", how="semi", maintain_order="left"
    )

    outcomes, counts = _write_chunks(
        frame,
        pipeline,
        vocab,
        to_write.select("id", "path"),
        extra=extra,
        chunk=chunk,
        suffix="\n" if newline else "",
        reporter=reporter or NullReporter(),
        cancel=cancel,
    )
    written = (
        pl.concat(outcomes)
        if outcomes
        else pl.DataFrame(schema={"id": pl.UInt32, "path": pl.String, "written": pl.String})
    )
    result = targets.join(written.select("id", "written"), on="id", how="left").select(
        "id",
        "path",
        pl.when(pl.col("status") == "separate")
        .then(pl.lit("separate"))
        # Still pending at the end means the run was cancelled before reaching it.
        .when(pl.col("written").is_null() & (pl.col("status") == "pending"))
        .then(pl.lit("cancelled"))
        .otherwise(pl.coalesce("written", "status"))
        .alias("status"),
    )
    tally = (
        pl.concat(counts).group_by("tag", "category").agg(pl.col("count").sum())
        if counts
        else pl.DataFrame(schema={"tag": pl.String, "category": pl.Int16, "count": pl.UInt32})
    )
    return TagFileReport(
        df=result,
        counts=tally,
        elapsed=time.perf_counter() - started,
        dest=str(dest if dest is not None else getattr(report, "dest", "")),
        site=getattr(vocab, "site", None),
    )


def _as_pipeline(pipeline: TagPipeline | TagFileOptions | None) -> TagPipeline:
    """A :class:`TagPipeline` from what ``write_tag_files`` takes for one."""
    from .options import TagFileOptions

    if pipeline is None:
        return TagPipeline.default()
    if isinstance(pipeline, TagFileOptions):
        return pipeline.to_pipeline()
    if isinstance(pipeline, TagPipeline):
        return pipeline
    hint = (
        " -- to choose the folder, pass dest=" if isinstance(pipeline, (str, os.PathLike)) else ""
    )
    raise ConfigError(
        msg(
            "pipeline must be a TagPipeline, TagFileOptions or None, not {name}{hint}",
            name=type(pipeline).__name__,
            hint=hint,
        ),
        field_path=("pipeline",),
        input_value=str(pipeline),
    )


#: Files written at once: writing is mostly waiting on the disk.
_WRITERS = 16


def _write_chunks(
    frame: pl.DataFrame,
    pipeline: TagPipeline,
    vocab: TagVocab,
    paths: pl.DataFrame,
    *,
    extra: Mapping[str, Any] | None,
    chunk: int,
    suffix: str,
    reporter: Reporter,
    cancel: Cancellation,
) -> tuple[list[pl.DataFrame], list[pl.DataFrame]]:
    """Render and write the files ``chunk`` posts at a time: each chunk's outcomes (id,
    path, written) and its tag counts."""
    table = pipeline.tag_table(distinct_tags(frame, pipeline.ops, vocab), vocab)
    counts: list[pl.DataFrame] = []
    outcomes: list[pl.DataFrame] = []
    total = frame.height
    with (
        Stage(STAGE, reporter, total=total, unit=msg("files"), cancel=cancel) as stage,
        ThreadPoolExecutor(max_workers=_WRITERS) as pool,
    ):
        for start in range(0, total, chunk):
            if cancel.is_cancelled:
                break
            part = frame.slice(start, chunk)
            lines, elements = pipeline.render(
                part, table, vocab, extra=extra, offset=start, total=total
            )
            joined = lines.join(paths, on="id", how="inner", maintain_order="left")
            data = [(line + suffix).encode("utf-8") for line in joined["line"]]
            statuses = list(pool.map(_write_one, joined["path"].to_list(), data))
            outcomes.append(
                joined.select("id", "path", pl.Series("written", statuses, dtype=pl.String))
            )
            counts.append(
                elements.group_by("text", "category").len().rename({"text": "tag", "len": "count"})
            )
            try:
                stage.advance(part.height)
            except Cancelled:
                break
    return outcomes, counts


__all__ = [
    "STAGE",
    "TagFileReport",
    "write_tag_files",
]
