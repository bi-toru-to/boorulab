---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Progress and cancelling

Long work reports what it is doing as events, to any `Reporter`, and stops at a safe point when its `Cancellation` is set. Import each name from `boorulab`, as in `from boorulab import Reporter`. [Progress, stopping and errors](../../python/progress-errors.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Reporter {#Reporter}

Anything that takes events: a progress display, a log, a job's event list.

### Reporter.emit {#Reporter-emit}

```python
Reporter.emit(event: Event) -> None
```

Take one event.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## BatchReporter {#BatchReporter}

```python
BatchReporter(inner: Reporter, batch: str)
```

Marks every event with the batch it belongs to, then passes it on.

Stages know nothing about batches. So the runner wraps the reporter it gives each
stage, and no stage has to take a batch name.

### BatchReporter.emit {#BatchReporter-emit}

```python
BatchReporter.emit(event: Event) -> None
```

Pass the event on, marked with this batch.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## NullReporter {#NullReporter}

```python
NullReporter()
```

Drops every event. It is the default, so no stage needs a reporter.

### NullReporter.emit {#NullReporter-emit}

```python
NullReporter.emit(event: Event) -> None
```

Drop the event.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## CollectingReporter {#CollectingReporter}

```python
CollectingReporter()
```

Keeps every event. Tests use it, and so can a UI that wants a log.

### CollectingReporter.emit {#CollectingReporter-emit}

```python
CollectingReporter.emit(event: Event) -> None
```

Keep the event.

### CollectingReporter.of_type {#CollectingReporter-of_type}

```python
CollectingReporter.of_type(kind: type[T]) -> list[T]
```

The events kept of one kind, in order.

### CollectingReporter.notes {#CollectingReporter-notes}

```python
CollectingReporter.notes() -> list[Note]
```

The notes kept, in order.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## Cancellation {#Cancellation}

```python
Cancellation()
```

A signal to stop, which the work checks for itself. It is safe across threads and
asyncio tasks.

For example:

```python
cancel = Cancellation()
cancel.cancel()
print(cancel.is_cancelled)  # True
```

It is built on `threading.Event`, not on an asyncio type, so the same object
works for the stages that run in threads (resize, tag files) and for the async
downloader.

### Cancellation.cancel {#Cancellation-cancel}

```python
Cancellation.cancel() -> None
```

Ask the work to stop. It stops at its next check.

### Cancellation.is_cancelled {#Cancellation-is_cancelled}

```python
Cancellation.is_cancelled: bool
```

Whether a stop has been asked for.

### Cancellation.check {#Cancellation-check}

```python
Cancellation.check() -> None
```

Raise [`Cancelled`](errors.md#Cancelled) if a stop has been asked for.

### Cancellation.wait {#Cancellation-wait}

```python
Cancellation.wait(timeout: float | None = None) -> bool
```

Wait up to `timeout` seconds for a stop to be asked for. Returns whether
one was.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## Stage {#Stage}

```python
Stage(
    name: str,
    reporter: Reporter = NullReporter(),
    total: int | None = None,
    unit: str = "items",
    cancel: Cancellation = NEVER_CANCELLED,
    min_interval: float = 0.1,
)
```

A context manager that reports the start and the finish of a piece of work.

`advance` spaces out Progress events by time, not by count. A fast stage then
does not flood a reporter, and a slow one still reports.

### Stage.advance {#Stage-advance}

```python
Stage.advance(n: int = 1, detail: str = "") -> None
```

Count `n` more units done, and report progress at intervals.

`detail` is a few words shown with the progress, such as a file's name.

### Stage.fail {#Stage-fail}

```python
Stage.fail(item: str, reason: str) -> None
```

Count a failed item and report it. The stage goes on.

### Stage.note {#Stage-note}

```python
Stage.note(message: str, **fields: object) -> None
```

Report something worth knowing about the stage, with optional data fields.

`fields` are keyword arguments.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## StageStarted {#StageStarted}

```python
StageStarted(stage: str, total: int | None = None, unit: str = "items", batch: str = "")
```

A stage began: its name, how many units it expects if known, and its batch.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## Progress {#Progress}

```python
Progress(
    stage: str,
    done: int,
    total: int | None = None,
    unit: str = "items",
    detail: str = "",
    batch: str = "",
)
```

A stage's progress: units done of the total, with a word on where it is.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## ItemFailed {#ItemFailed}

```python
ItemFailed(stage: str, item: str, reason: str, batch: str = "")
```

One item of a stage failed, and why. The stage goes on.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## StageFinished {#StageFinished}

```python
StageFinished(
    stage: str,
    elapsed: float,
    done: int = 0,
    failed: int = 0,
    batch: str = "",
)
```

A stage ended: how long it took, and how many items it did and failed.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## Note {#Note}

```python
Note(
    stage: str,
    message: str,
    fields: tuple[tuple[str, object], ...] = (),
    batch: str = "",
)
```

A line of information with its data, such as a row of a build report.

`fields` keeps the numbers as data, so a UI can show a table without reading
them back out of the message.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)
