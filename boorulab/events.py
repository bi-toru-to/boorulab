"""Progress reporting and cancellation.

Nothing in this library prints (UI contract R5). Long-running stages emit typed
events to an injected ``Reporter``; the CLI renders them with rich, tests collect
them, and a GUI can do whatever it likes. Stages also accept a ``Cancellation``
token and check it at safe points (R6).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, replace
from typing import Protocol, TypeVar, runtime_checkable

from .errors import Cancelled, StateError
from typing import TYPE_CHECKING
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from types import TracebackType

T = TypeVar("T")

# --------------------------------------------------------------------------- events


# Every event carries ``batch``: empty for a stage run on its own, the batch's name when
# a profile runs several (``boorulab.runner``). A UI groups progress by it, and it is a
# field rather than a prefix on ``stage`` so nothing has to parse it back out.


@dataclass(frozen=True, slots=True)
class RunStarted:
    """A run began: its batches, and the stages each goes through, in order -- so a UI can
    say how far the whole run is, not only the stage at hand."""

    stage: str = "run"
    batches: tuple[str, ...] = ()
    stages: tuple[str, ...] = ()
    batch: str = ""


@dataclass(frozen=True, slots=True)
class StageStarted:
    """A stage began: its name, how many units it expects if known, and its batch."""

    stage: str
    total: int | None = None
    unit: str = "items"
    batch: str = ""


@dataclass(frozen=True, slots=True)
class Progress:
    """A stage's progress: units done of the total, with a word on where it is."""

    stage: str
    done: int
    total: int | None = None
    unit: str = "items"
    detail: str = ""
    batch: str = ""


@dataclass(frozen=True, slots=True)
class ItemFailed:
    """One item of a stage failed, and why. The stage goes on."""

    stage: str
    item: str
    reason: str
    batch: str = ""


@dataclass(frozen=True, slots=True)
class StageFinished:
    """A stage ended: how long it took, and how many items it did and failed."""

    stage: str
    elapsed: float
    done: int = 0
    failed: int = 0
    batch: str = ""


@dataclass(frozen=True, slots=True)
class Note:
    """A line of information with its data, such as a row of a build report.

    ``fields`` keeps the numbers as data, so a UI can show a table without reading
    them back out of the message.
    """

    stage: str
    message: str
    fields: tuple[tuple[str, object], ...] = ()
    batch: str = ""


Event = RunStarted | StageStarted | Progress | ItemFailed | StageFinished | Note


# ------------------------------------------------------------------------ reporters


@runtime_checkable
class Reporter(Protocol):
    """Anything that takes events: a progress display, a log, a job's event list."""

    def emit(self, event: Event) -> None:
        """Take one event."""
        ...


class NullReporter:
    """Drops every event. It is the default, so no stage needs a reporter."""

    def emit(self, event: Event) -> None:  # noqa: D102
        """Drop the event."""
        return None


class CollectingReporter:
    """Keeps every event. Tests use it, and so can a UI that wants a log."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self._lock = threading.Lock()

    def emit(self, event: Event) -> None:
        """Keep the event."""
        with self._lock:
            self.events.append(event)

    def of_type(self, kind: type[T]) -> list[T]:
        """The events kept of one kind, in order."""
        with self._lock:
            return [e for e in self.events if isinstance(e, kind)]

    def notes(self) -> list[Note]:
        """The notes kept, in order."""
        return self.of_type(Note)


class BatchReporter:
    """Marks every event with the batch it belongs to, then passes it on.

    Stages know nothing about batches. So the runner wraps the reporter it gives each
    stage, and no stage has to take a batch name.
    """

    __slots__ = ("inner", "batch")

    def __init__(self, inner: Reporter, batch: str) -> None:
        self.inner = inner
        self.batch = batch

    def emit(self, event: Event) -> None:
        """Pass the event on, marked with this batch."""
        self.inner.emit(replace(event, batch=self.batch))


# --------------------------------------------------------------------- cancellation


class Cancellation:
    """A signal to stop, which the work checks for itself. It is safe across threads and
    asyncio tasks.

    For example::

        cancel = Cancellation()
        cancel.cancel()
        print(cancel.is_cancelled)  # True

    It is built on ``threading.Event``, not on an asyncio type, so the same object
    works for the stages that run in threads (resize, tag files) and for the async
    downloader.
    """

    __slots__ = ("_event",)

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Ask the work to stop. It stops at its next check."""
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        """Whether a stop has been asked for."""
        return self._event.is_set()

    def check(self) -> None:
        """Raise :class:`Cancelled` if a stop has been asked for."""
        if self._event.is_set():
            raise Cancelled(msg("operation cancelled"))

    def wait(self, timeout: float | None = None) -> bool:
        """Wait up to ``timeout`` seconds for a stop to be asked for. Returns whether
        one was."""
        return self._event.wait(timeout)


class _NeverCancelled(Cancellation):
    """The shared "no cancellation requested" token.

    A plain Cancellation here would be a live grenade: it is the default for every
    stage that is not given one, so a single stray ``NEVER_CANCELLED.cancel()``
    anywhere in a process would make every future stage abort at its first checkpoint,
    with nothing to point at. A GUI running many stages is exactly where that would
    happen and be impossible to diagnose. Cancelling it is refused instead.
    """

    __slots__ = ()

    def cancel(self) -> None:
        raise StateError(
            msg(
                "NEVER_CANCELLED is the shared default token and cannot be cancelled; pass your own Cancellation() to the stage you want to stop"
            )
        )


#: Default for stages given no token. Never trips.
NEVER_CANCELLED = _NeverCancelled()


# ----------------------------------------------------------------------- stage helper


@dataclass
class Stage:
    """A context manager that reports the start and the finish of a piece of work.

    ``advance`` spaces out Progress events by time, not by count. A fast stage then
    does not flood a reporter, and a slow one still reports.
    """

    name: str
    reporter: Reporter = field(default_factory=NullReporter)
    total: int | None = None
    unit: str = "items"
    cancel: Cancellation = NEVER_CANCELLED
    min_interval: float = 0.1

    _done: int = field(default=0, init=False)
    _failed: int = field(default=0, init=False)
    _started: float = field(default=0.0, init=False)
    _last_emit: float = field(default=0.0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def __enter__(self) -> Stage:
        self._started = time.monotonic()
        self.reporter.emit(StageStarted(self.name, self.total, self.unit))
        return self

    def advance(self, n: int = 1, detail: str = "") -> None:
        """Count ``n`` more units done, and report progress at intervals.

        ``detail`` is a few words shown with the progress, such as a file's name.
        """
        with self._lock:
            self._done += n
            now = time.monotonic()
            due = (now - self._last_emit) >= self.min_interval
            if due or self._done == self.total:
                self._last_emit = now
                done = self._done
            else:
                return
        self.reporter.emit(Progress(self.name, done, self.total, self.unit, detail))
        self.cancel.check()

    def fail(self, item: str, reason: str) -> None:
        """Count a failed item and report it. The stage goes on."""
        with self._lock:
            self._failed += 1
        self.reporter.emit(ItemFailed(self.name, item, reason))

    def note(self, message: str, **fields: object) -> None:
        """Report something worth knowing about the stage, with optional data fields.

        ``fields`` are keyword arguments.
        """
        self.reporter.emit(Note(self.name, message, tuple(fields.items())))

    def __exit__(
        self, exc_type: type | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        # Do not claim success while an exception is unwinding. Emitting a normal
        # StageFinished here made a failed build print "ok build posts" immediately
        # above its own traceback.
        if exc_type is not None:
            self.reporter.emit(ItemFailed(self.name, self.name, f"{exc_type.__name__}: {exc}"))
            return
        self.reporter.emit(
            StageFinished(self.name, time.monotonic() - self._started, self._done, self._failed)
        )
