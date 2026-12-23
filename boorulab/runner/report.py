"""What a run did: each batch's result, the run's report, and what is written about it
(``run.json``, the step tables, the post id files).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
import polars as pl

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PostSet
    from ..options.profile import ReportOptions


def _as_data(report: Any) -> Any:
    """A stage report as JSON-able data, by whichever method it offers."""
    for name in ("as_dict", "summary"):
        method = getattr(report, name, None)
        if callable(method):
            return method()
    if report is None or isinstance(report, (str, int, float, bool, list, dict)):
        return report
    return repr(report)


def _describe(report: Any) -> str:
    method = getattr(report, "describe", None)
    return method() if callable(method) else repr(report)


def _failures(report: Any) -> int:
    failed = getattr(report, "failed", None)
    return failed.height if isinstance(failed, pl.DataFrame) else 0


@dataclass
class BatchResult:
    """What happened to one batch: its selection, and each stage's own report."""

    name: str
    dest: str
    selected: int = 0
    already_obtained: int = 0
    stages: dict[str, Any] = field(default_factory=dict)
    not_run: tuple[str, ...] = ()
    elapsed: float = 0.0
    #: The seed of a batch in random order: the same seed gives the same posts again.
    seed: int | None = None
    #: For a batch that searches several sites: each database's part, by name, in the
    #: order the sites are preferred. A part has its own selection and stages, and all
    #: save into this batch's folder. ``stages`` then holds only what spans the parts
    #: (the other sites' tag files).
    parts: dict[str, BatchResult] = field(default_factory=dict)

    def __getitem__(self, stage_name: str) -> Any:
        return self.stages[stage_name]

    @property
    def failures(self) -> int:
        """How many items failed across the batch's stages, and its parts'."""
        return sum(_failures(r) for r in self.stages.values()) + sum(
            p.failures for p in self.parts.values()
        )

    def as_dict(self) -> dict[str, Any]:
        """The batch's result as plain data."""
        return {
            "name": self.name,
            "dest": self.dest,
            "selected": self.selected,
            "already_obtained": self.already_obtained,
            "elapsed": round(self.elapsed, 3),
            "stages": {name: _as_data(r) for name, r in self.stages.items()},
            "not_run": list(self.not_run),
            **({"seed": self.seed} if self.seed is not None else {}),
            **({"parts": {db: p.as_dict() for db, p in self.parts.items()}} if self.parts else {}),
        }

    def describe(self) -> list[str]:
        """The batch's result as lines of text: its selection, then each stage's report."""
        skipped = (
            f" ({self.already_obtained:,} already obtained, left out)"
            if self.already_obtained
            else ""
        )
        seed = f", random order with seed {self.seed}" if self.seed is not None else ""
        lines = [f"{self.name} -> {self.dest}: {self.selected:,} posts{skipped}{seed}"]
        width = max((len(n) for n in self.stages), default=0)
        for name, report in self.stages.items():
            lines.append(f"  {name:<{width}}  {_describe(report)}")
        for db, part in self.parts.items():
            lines.append(f"  from {db}: {part.selected:,} posts")
            inner = max((len(n) for n in part.stages), default=0)
            for name, report in part.stages.items():
                lines.append(f"    {name:<{inner}}  {_describe(report)}")
        if self.not_run:
            lines.append(f"  not run: {', '.join(self.not_run)}")
        return lines


@dataclass
class RunReport:
    """Everything a run did, batch by batch, as data for a UI and as text for a person.

    ``cancelled`` is true when a :class:`~boorulab.events.Cancellation` stopped the
    run, and ``not_run`` lists the batches it never reached. Running the same profile
    again carries on from where it stopped: files already on disk are skipped, and
    partial ones are resumed.
    """

    profile: str
    batches: list[BatchResult] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)
    cancelled: bool = False
    elapsed: float = 0.0
    started_at: str = ""

    def __getitem__(self, name: str) -> BatchResult:
        for batch in self.batches:
            if batch.name == name:
                return batch
        raise KeyError(name)

    def __len__(self) -> int:
        return len(self.batches)

    @property
    def failures(self) -> int:
        """The items any stage reported as failed. ``missing`` posts are not failures."""
        return sum(b.failures for b in self.batches)

    @property
    def ok(self) -> bool:
        """Whether the run finished every batch with nothing failed."""
        return not self.cancelled and not self.not_run and self.failures == 0

    def as_dict(self) -> dict[str, Any]:
        """The run's report as plain data."""
        return {
            "profile": self.profile,
            "started_at": self.started_at,
            "elapsed": round(self.elapsed, 3),
            "cancelled": self.cancelled,
            "ok": self.ok,
            "batches": [b.as_dict() for b in self.batches],
            "not_run": list(self.not_run),
        }

    def describe(self) -> str:
        """The run as text for a person: each batch and what its stages did, then the
        batches that were not started."""
        state = " (cancelled)" if self.cancelled else ""
        lines = [
            f"profile {self.profile!r}: {len(self.batches)} batch"
            f"{'es' if len(self.batches) != 1 else ''} in {self.elapsed:.1f}s{state}"
        ]
        for batch in self.batches:
            lines += ["  " + line for line in batch.describe()]
        if self.not_run:
            lines.append(f"  not started: {', '.join(self.not_run)}")
        return "\n".join(lines)

    def save(self, path: str | os.PathLike[str]) -> Path:
        """Write the report as JSON at ``path``."""
        from ..paths import ensure_dirs

        target = Path(path)
        ensure_dirs(target.parent)
        target.write_text(json.dumps(self.as_dict(), indent=2, default=str), encoding="utf-8")
        return target


def _save_quietly(report: RunReport, reports_root: Path | None) -> None:
    """Write ``run.json``; a report that cannot be written must not hide the run's own
    outcome -- least of all the error a failed run is about to raise."""
    if reports_root is None or not report.batches:
        return
    try:
        report.save(reports_root / "run.json")
    except OSError:  # pragma: no cover - a full or read-only disk
        pass


def _save_table(outcome: Any, stem: Path, kind: str) -> None:
    """A step's outcome as a table: parquet as the outcome saves itself, or csv, with
    list columns joined by spaces (csv holds no lists)."""
    if kind == "none":
        return
    if kind == "parquet":
        save = getattr(outcome, "save", None)
        if callable(save):
            save(stem.with_suffix(".parquet"))
        return
    frame = getattr(outcome, "df", None)
    if isinstance(frame, pl.DataFrame):
        flat = frame.with_columns(
            pl.col(c).cast(pl.List(pl.String)).list.join(" ")
            for c, dtype in frame.schema.items()
            if isinstance(dtype, pl.List)
        )
        stem.parent.mkdir(parents=True, exist_ok=True)
        flat.write_csv(stem.with_suffix(".csv"))


def _write_post_ids(
    options: ReportOptions, posts: PostSet, download: Any, reports: Path | None, folder: Path
) -> None:
    """The batch's post id files: ``<list>_ids.txt`` (or ``_md5s``), a line each --
    beside its reports, or in its own folder when asked or when there are no reports."""
    if not options.post_ids:
        return
    where = reports if options.post_ids_in == "reports" and reports is not None else folder
    frame = posts.df.select(pl.col("id").cast(pl.Int64), "md5")
    status = (
        download.df.select(pl.col("id").cast(pl.Int64), "status")
        if download is not None and hasattr(download, "df")
        else None
    )
    wanted = {
        "selected": None,
        "saved": ("ok",),
        "already_there": ("skipped",),
        "failed": ("missing", "failed"),
    }
    where.mkdir(parents=True, exist_ok=True)
    for kind in sorted(options.post_ids):
        statuses = wanted[kind]
        if statuses is None:
            chosen = frame
        elif status is None:
            continue  # nothing was fetched, so nothing saved or failed
        else:
            chosen = frame.join(
                status.filter(pl.col("status").is_in(statuses)), on="id", how="semi"
            )
        column = "id" if options.post_ids_as == "id" else "md5"
        lines = [str(v) for v in chosen[column].to_list() if v is not None]
        (where / f"{kind}_{column}s.txt").write_text(
            "".join(f"{v}\n" for v in lines), encoding="utf-8"
        )
