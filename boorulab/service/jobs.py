"""Jobs: long work run on a worker thread, with progress events and a cancel button.

A job wraps one call that takes a ``reporter`` and a ``cancel`` -- a profile run, a
download -- which every long stage in the library already accepts (contract R3/R4). The
library's events become plain dicts here and go to every listener, which is how the
web server's websocket shows progress; the last few hundred are kept, so a page that
reconnects can catch up. Finished jobs are kept, newest first, up to a bound.
"""

from __future__ import annotations

import dataclasses
import itertools
import threading
import time
import traceback
from collections import deque
import contextvars
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..errors import BooruLabError, Cancelled
from ..events import Cancellation
import logging

log = logging.getLogger(__name__)

__all__ = ["Job", "Jobs"]

#: Events kept per job, for a page that connects after the job started.
EVENTS_KEPT = 200
#: Finished jobs remembered.
JOBS_KEPT = 50


def event_dict(event: Any) -> dict[str, Any]:
    """A library event as plain data: its fields plus ``kind`` (``Progress``...)."""
    is_event = dataclasses.is_dataclass(event) and not isinstance(event, type)
    data = dataclasses.asdict(event) if is_event else dict(event)
    if "fields" in data:
        data["fields"] = [list(pair) for pair in data["fields"]]
    return {"kind": type(event).__name__, **data}


@dataclasses.dataclass
class Job:
    """An operation running on a worker: its state, progress events, result or error, and its cancel
    token."""

    id: int
    operation: str
    title: str
    state: str = "queued"  # queued, running, done, failed, cancelled
    started: float = 0.0
    finished: float = 0.0
    result: Any = None
    error: dict[str, Any] | None = None
    #: The folder the job writes into, if any: what "Open the folder" opens.
    folder: str | None = None
    #: The same work's identity across runs: the operation and its input. A resumed
    #: or repeated job shares it, with the next ``run`` number.
    key: str = ""
    run: int = 1
    #: Starts the same work again as a new job -- which carries on where this one
    #: stopped, since saving skips what is already there. None if it cannot be.
    rerun: Callable[[], "Job"] | None = dataclasses.field(default=None, repr=False)
    #: Where it is, as :class:`JobProgress` says: the step at hand and, for a run, the
    #: share of the whole done and the time left. None before its first step.
    progress: dict[str, Any] | None = None
    cancel: Cancellation = dataclasses.field(default_factory=Cancellation)
    events: deque = dataclasses.field(default_factory=lambda: deque(maxlen=EVENTS_KEPT))

    def as_dict(self, *, events: bool = False) -> dict[str, Any]:
        """The job as plain data; with ``events``, its recent progress events too."""
        from .. import i18n

        # Its words in the language of whoever asks -- or, published as it runs, of the
        # request that started it.
        data = {
            "id": self.id,
            "operation": self.operation,
            "title": i18n.translate(self.title),
            "state": self.state,
            "started": self.started,
            "finished": self.finished,
            "result": self.result,
            "error": self.error,
            "folder": self.folder,
            "can_rerun": self.rerun is not None,
            "key": self.key,
            "run": self.run,
            "progress": i18n.localize(self.progress, fields=frozenset()),
            # Asked to stop, and not stopped yet: it ends at its next check.
            "stopping": self.state in ("queued", "running") and self.cancel.is_cancelled,
        }
        if events:
            data["events"] = list(self.events)
        return data


#: How long each kind of step takes beside the others, roughly, for a run's share of the
#: whole: fetching the files is most of a save, resizing them much of the rest.
STEP_WEIGHTS = {"download": 6.0, "resize": 3.0}


class JobProgress:
    """A job's progress, from its events: the step at hand (``stage``, ``batch``,
    ``done``, ``total``, ``unit``, ``detail``) and its ``fraction`` done. For a run that
    said its plan (:class:`~boorulab.events.RunStarted`) the fraction is of the whole run
    (``overall``), never going back, with ``eta``, the seconds left -- an estimate, each
    step weighed by :data:`STEP_WEIGHTS`. Otherwise it is the step's own."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.plan: dict[tuple[str, str], float] = {}
        self.done: dict[tuple[str, str], float] = {}
        self.share = 0.0
        self.latest: dict[str, Any] | None = None

    def feed(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """Take one event (as :func:`event_dict` gives it); the progress now, or None if
        it has none yet."""
        kind = event.get("kind")
        key = (event.get("batch") or "", event.get("stage") or "")
        if kind == "RunStarted":
            self.plan = {
                (b, s): STEP_WEIGHTS.get(s, 1.0)
                for b in event.get("batches") or ()
                for s in event.get("stages") or ()
            }
        elif kind == "StageFinished":
            self.done[key] = 1.0
        elif kind in ("StageStarted", "Progress"):
            done, total = event.get("done") or 0, event.get("total")
            self.done[key] = min(1.0, done / total) if total else 0.0
            self.latest = {
                "stage": key[1],
                "batch": key[0],
                "done": done,
                "total": total,
                "unit": event.get("unit") or "",
                "detail": event.get("detail") or "",
            }
        if self.plan:
            whole = sum(self.plan.values())
            self.share = max(
                self.share,
                sum(weight * self.done.get(k, 0.0) for k, weight in self.plan.items()) / whole,
            )
        return self.as_dict()

    def as_dict(self) -> dict[str, Any] | None:
        if self.latest is None:
            return None
        out = dict(self.latest)
        if self.plan:
            elapsed = time.monotonic() - self.started
            known = self.share >= 0.02 and elapsed >= 3
            out.update(
                overall=True,
                fraction=round(self.share, 4),
                eta=round(elapsed * (1 - self.share) / self.share) if known else None,
            )
        else:
            total = out["total"]
            out.update(
                overall=False,
                eta=None,
                fraction=round(min(1.0, out["done"] / total), 4) if total else None,
            )
        return out


class _JobReporter:
    def __init__(self, jobs: Jobs, job: Job) -> None:
        self.jobs, self.job = jobs, job
        self.progress = JobProgress()

    def emit(self, event: Any) -> None:
        data = event_dict(event)
        self.job.events.append(data)
        self.job.progress = self.progress.feed(data) or self.job.progress
        self.jobs._publish(
            {"type": "event", "job": self.job.id, "event": data, "progress": self.job.progress}
        )


class Jobs:
    """Runs jobs ``workers`` at a time and tells listeners what happens to them."""

    def __init__(self, workers: int = 1) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
        self._jobs: dict[int, Job] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []

    def listen(self, callback: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Call ``callback`` with every job message, from a worker thread; returns the
        function that stops it."""
        with self._lock:
            self._listeners.append(callback)

        def stop() -> None:
            with self._lock:
                if callback in self._listeners:
                    self._listeners.remove(callback)

        return stop

    def _publish(self, message: dict[str, Any]) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for callback in listeners:
            try:
                callback(message)
            except Exception:  # a listener's failure must not stop the job
                log.exception("a job listener failed")

    def start(
        self,
        operation: str,
        title: str,
        work: Callable[[Any, Cancellation], Any],
        *,
        folder: str | None = None,
        key: str = "",
    ) -> Job:
        """Run ``work(reporter, cancel)`` on a worker; its return value, made plain, is
        the job's result. Jobs with the same ``key`` are runs of the same work."""
        with self._lock:
            earlier = [j.run for j in self._jobs.values() if key and j.key == key]
        job = Job(
            id=next(self._ids),
            operation=operation,
            title=title,
            folder=folder,
            key=key or "",
            run=max(earlier, default=0) + 1,
        )
        with self._lock:
            self._jobs[job.id] = job
            finished = sorted(
                (j for j in self._jobs.values() if j.state in ("done", "failed", "cancelled")),
                key=lambda j: j.id,
            )
            for old in finished[: max(0, len(finished) - JOBS_KEPT)]:
                self._jobs.pop(old.id, None)
        self._publish({"type": "job", "job": job.as_dict()})
        # It speaks the language of the request that started it.
        self._pool.submit(contextvars.copy_context().run, self._run, job, work)
        return job

    def _run(self, job: Job, work: Callable) -> None:
        job.state, job.started = "running", time.time()
        self._publish({"type": "job", "job": job.as_dict()})
        try:
            job.result = work(_JobReporter(self, job), job.cancel)
            job.state = "cancelled" if job.cancel.is_cancelled else "done"
        except Cancelled:
            job.state = "cancelled"
        except BooruLabError as exc:
            job.state, job.error = "failed", exc.as_dict()
        except Exception as exc:
            log.exception("job %s failed", job.title)
            job.state = "failed"
            job.error = {
                "type": type(exc).__name__,
                "message": str(exc),
                "trace": traceback.format_exc(limit=8),
            }
        job.finished = time.time()
        self._publish({"type": "job", "job": job.as_dict()})

    def get(self, job_id: int) -> Job:
        """The job with this id, or a KeyError."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def list(self) -> list[Job]:
        """Every job kept, newest first."""
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: -j.id)

    def cancel(self, job_id: int) -> Job:
        """Ask a job to stop; it ends at its next check."""
        job = self.get(job_id)
        job.cancel.cancel()
        return job

    def shutdown(self) -> None:
        """Cancel what is queued or running and stop the workers."""
        for job in self.list():
            if job.state in ("queued", "running"):
                job.cancel.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)
