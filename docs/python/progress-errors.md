---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Progress, stopping and errors

Long work, such as a build, a fetch or a download, reports as it goes, can be stopped, and
says what went wrong in a form a script can read. This page shows all three. The samples
use the [Quick start](../get-started/quick-start.md)'s database and start like this:

```python
from boorulab import (
    Cancellation,
    CollectingReporter,
    ConfigError,
    DownloadOptions,
    Query,
    StageFinished,
    Workspace,
)

ws = Workspace("my_workspace").load_db()
posts = ws.collect(Query(require="forest, river", min_score=50))
```

## Follow progress {#progress}

Every long call takes a `reporter`. BooruLab prints nothing itself. It gives the reporter
an event when a step starts, as it moves on, when a post fails and when the step ends.
A reporter is any object with an `emit(event)` method.

```python
class Printer:
    def emit(self, event):
        if isinstance(event, StageFinished):
            print("finished", event.stage, event.done)


ws.write_tag_files(posts, dest="saved/tags", options=DownloadOptions(), reporter=Printer())
```

That prints `finished tag_files 6`. The events are `StageStarted`, `Progress`,
`ItemFailed`, `StageFinished` and `Note`, and `ws.run` also sends `RunStarted` before it
starts. [Progress and stopping](../reference/python/progress.md) lists what each one holds.

`CollectingReporter` keeps every event in a list, which is handy in a test.

```python
seen = CollectingReporter()
ws.write_tag_files(posts, dest="saved/tags", options=DownloadOptions(), reporter=seen)
names = [type(event).__name__ for event in seen.events]
print(names)  # ['StageStarted', 'Progress', 'StageFinished']
```

## Stop long work {#stop}

Every long call also takes `cancel`, a `Cancellation`. Call its `cancel()` from another
thread, such as a button's handler, and the work stops at the next safe point. What was
already done is kept, and the report says the rest was cancelled.

```python
stop = Cancellation()
stop.cancel()
report = ws.write_tag_files(posts, dest="saved/later", options=DownloadOptions(), cancel=stop)
print(report.describe()[:11])  # 6 cancelled
```

Here it was cancelled before the call, so nothing was written.

## Catch errors {#errors}

Every error BooruLab raises on purpose is a `BooruLabError`, so one `except` catches them
all. Its text is written for the person using your script.

```python
try:
    ws.count(Query(require="forrest"))
except ConfigError as error:
    print(type(error).__name__)  # UnknownTagError
    print(error.field_path)  # ('require',)
```

A `ConfigError`, such as `UnknownTagError`, has `field_path`, which names the setting
that was wrong, so a form can mark the right box. Catch `BooruLabError` for every kind
of error BooruLab raises.
`error.as_dict()` gives the same as plain data, to log or send to a page.

The kinds are narrower classes, to catch one case on its own.
[Errors](../reference/python/errors.md) lists them all. These are the common ones:

- `UnknownTagError`: a tag the database doesn't have.
- `ConfigError`: a setting that can't work.
- `DbNotFoundError`: a folder with no database.
- `ApiError` and `AuthError`: a site that refused a request, or refused the key.

A value of the wrong type, such as `min_score="high"`, is refused when the query is made,
with pydantic's `ValidationError`.

## One failed post doesn't stop a run {#failures}

A download that can't get one file goes on with the rest. The failure is in the report,
not raised: `report.failed` holds each post that failed and why, and `report.missing` each
post that no source had a file for. When your script must know that everything was saved,
check that both are empty, as in `report.failed.is_empty()`.

**Back to:** [The Python library](index.md), or look a name up in the
[reference](../reference/python/index.md).
