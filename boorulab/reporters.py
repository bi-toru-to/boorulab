"""Reporters that render events for a terminal.

This is the only module besides ``__main__`` allowed to write to stdout. Library code
emits typed events; how they are displayed is the caller's choice, which is what lets
a GUI substitute its own reporter without the library knowing.
"""

from __future__ import annotations

from typing import Any

from .events import Event, ItemFailed, Note, Progress, StageFinished, StageStarted
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from types import TracebackType

_MINUTE = 60  # seconds, and minutes in an hour


class RichReporter:
    """Live progress bars and a running log, via rich.

    Falls back to plain lines when rich is unavailable or the output is not a
    terminal, so piping to a file produces something readable rather than escape
    codes.
    """

    def __init__(self, *, quiet: bool = False, console: Any = None) -> None:
        self.quiet = quiet
        self._tasks: dict[tuple[str, str], Any] = {}
        self._progress: Any = None
        self._console = console
        self._plain = False
        try:
            from rich.console import Console
            from rich.progress import (
                BarColumn,
                MofNCompleteColumn,
                Progress as RichProgress,
                SpinnerColumn,
                TextColumn,
                TimeElapsedColumn,
                TimeRemainingColumn,
            )
        except ImportError:  # pragma: no cover - rich is a hard dependency
            self._plain = True
            return

        self._console = console or Console(stderr=True)
        if not self._console.is_terminal:
            self._plain = True
            return
        self._progress = RichProgress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=self._console,
            transient=False,
        )

    def __enter__(self) -> RichReporter:
        if self._progress is not None:
            self._progress.start()
        return self

    def __exit__(
        self, exc_type: type | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._progress is not None:
            self._progress.stop()
            self._progress = None

    def _write(self, text: str) -> None:
        if self.quiet:
            return
        if self._console is not None:
            self._console.print(text)
        else:
            print(text)

    def emit(self, event: Event) -> None:
        # Tasks are keyed by batch as well as stage: two batches each have a
        # "download", and one must not update the other's bar.
        key = (event.batch, event.stage)
        label = _label(event)
        match event:
            case StageStarted(total=total, unit=unit):
                if self._progress is not None:
                    self._tasks[key] = self._progress.add_task(label, total=total, unit=unit)
                elif not self.quiet:
                    suffix = f" ({total} {unit})" if total else ""
                    self._write(f"-> {label}{suffix}")

            case Progress(done=done, detail=detail):
                if self._progress is not None and key in self._tasks:
                    self._progress.update(
                        self._tasks[key],
                        completed=done,
                        description=f"{label} {detail}".strip(),
                    )

            case ItemFailed(item=item, reason=reason):
                self._write(f"[yellow]! {label}: {item} - {reason}[/yellow]")

            case StageFinished(elapsed=elapsed, done=done, failed=failed):
                if self._progress is not None and key in self._tasks:
                    self._progress.remove_task(self._tasks.pop(key))
                note = f" ({failed} failed)" if failed else ""
                self._write(f"[green]done[/green] {label}: {done} in {_hms(elapsed)}{note}")

            case Note(message=message, fields=fields):
                extra = "  ".join(f"{k}={v}" for k, v in fields)
                where = f"{event.batch}: " if event.batch else ""
                self._write(f"   {where}{message}{'  ' + extra if extra else ''}")


class PlainReporter:
    """Line-per-event output with no dependencies. Useful for logs and CI."""

    def __init__(self, stream: Any = None) -> None:
        import sys

        self.stream = stream or sys.stderr

    def emit(self, event: Event) -> None:
        label = _label(event)
        match event:
            case StageStarted(total=total, unit=unit):
                suffix = f" ({total} {unit})" if total else ""
                print(f"-> {label}{suffix}", file=self.stream)
            case Progress():
                return
            case ItemFailed(item=item, reason=reason):
                print(f"!  {label}: {item} - {reason}", file=self.stream)
            case StageFinished(elapsed=elapsed, done=done, failed=failed):
                note = f" ({failed} failed)" if failed else ""
                print(f"ok {label}: {done} in {_hms(elapsed)}{note}", file=self.stream)
            case Note(message=message, fields=fields):
                extra = "  ".join(f"{k}={v}" for k, v in fields)
                where = f"{event.batch}: " if event.batch else ""
                print(f"   {where}{message}{'  ' + extra if extra else ''}", file=self.stream)


def _label(event: Event) -> str:
    """``download``, or ``forest / download`` when the event belongs to a batch."""
    return f"{event.batch} / {event.stage}" if event.batch else event.stage


def _hms(seconds: float) -> str:
    if seconds < _MINUTE:
        return f"{seconds:.1f}s"
    minutes, secs = divmod(int(seconds), _MINUTE)
    hours, minutes = divmod(minutes, _MINUTE)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
