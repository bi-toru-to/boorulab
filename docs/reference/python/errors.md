---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Errors

Every error BooruLab raises on purpose is a `BooruLabError`, so one `except` catches them all. Import each name from `boorulab`, as in `from boorulab import BooruLabError`. [Progress, stopping and errors](../../python/progress-errors.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## BooruLabError {#BooruLabError}

The base class of every error this library raises on purpose.

For example:

```python
try:
    ws.collect(Query(require="no_such_tag"))
except BooruLabError as error:
    print(type(error).__name__)  # UnknownTagError
```

### BooruLabError.as_dict {#BooruLabError-as_dict}

```python
BooruLabError.as_dict() -> dict[str, Any]
```

The error as plain data, for JSON: its type's name and its message. Each
kind of error adds what it carries.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## ConfigError {#ConfigError}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

```python
ConfigError(
    message: str,
    *,
    field_path: tuple[str | int, ...] = (),
    input_value: Any = None,
)
```

A value the caller gave is not valid.

`field_path` has the shape of pydantic's
`ValidationError.errors()[i]["loc"]`, so the same UI code can show both kinds
of failure.

It is a `ValueError`, so pydantic wraps it in a `ValidationError` when
it is raised inside a validator. A caller then sees one type of error, whether
the check was pydantic's or the library's own.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## UnknownTagError {#UnknownTagError}

A kind of [`ConfigError`](#ConfigError): it has everything that class has.

```python
UnknownTagError(
    message: str,
    *,
    field_path: tuple[str | int, ...] = (),
    input_value: Any = None,
)
```

A tag in a query is not in the vocabulary, or a wildcard matched nothing.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## UnknownFilterError {#UnknownFilterError}

A kind of [`ConfigError`](#ConfigError): it has everything that class has.

```python
UnknownFilterError(
    message: str,
    *,
    field_path: tuple[str | int, ...] = (),
    input_value: Any = None,
)
```

A filter name was used that is not registered for what is being queried.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## DbNotFoundError {#DbNotFoundError}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

```python
DbNotFoundError(message: str, *, root: str = "", patterns: tuple[str, ...] = ())
```

A database export or a built Parquet file that is needed is missing.

It carries what was looked for and where, and its message says how to get it: the
command that downloads a site's export files where the site lists them, or the
folders to put files downloaded by hand in.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## PoolsNotBuiltError {#PoolsNotBuiltError}

A kind of [`DbNotFoundError`](#DbNotFoundError): it has everything that class has.

```python
PoolsNotBuiltError(message: str, *, root: str = "", patterns: tuple[str, ...] = ())
```

A pool query was run, and the pools tables have not been built.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## MalformedExportError {#MalformedExportError}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

```python
MalformedExportError(message: str, *, path: str = "", canary: float | None = None)
```

A CSV export could not be read into the shape expected.

`canary` is the share of rows whose md5 did not look like an md5. A high share
means rows were split in the wrong places.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## RunFailed {#RunFailed}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

```python
RunFailed(
    message: str,
    *,
    report: Any = None,
    batch: str = "",
    stage: str = "",
    field_path: tuple[str | int, ...] = (),
)
```

A run of a profile stopped on an error after it had started work.

`report` is the [`RunReport`](collections.md#RunReport) of everything done until
then, so a UI can show what did finish beside the error. `batch` and `stage`
say where it happened, and the original exception is the `__cause__`. An error
found before any work, such as a bad query or an unknown stage, is raised as
itself.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## Cancelled {#Cancelled}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

Raised at a safe point after a `Cancellation` has been asked to stop.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## ApiError {#ApiError}

A kind of [`BooruLabError`](#BooruLabError): it has everything that class has.

```python
ApiError(message: str, *, site: str = "", status: int = 0, endpoint: str = "")
```

A site's API refused a request, or failed it.

The message never holds a credential: a URL in it has had its key removed, and
the login is never quoted. `status` is the HTTP status (0 for a network
failure), `site` is the site asked, and `endpoint` is the route's path,
without parameters.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## AuthError {#AuthError}

A kind of [`ApiError`](#ApiError): it has everything that class has.

```python
AuthError(message: str, *, site: str = "", status: int = 0, endpoint: str = "")
```

The site needs credentials it was not given, or refused the ones it was.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)

## SearchTooLongError {#SearchTooLongError}

A kind of [`ApiError`](#ApiError): it has everything that class has.

```python
SearchTooLongError(message: str, *, site: str = "", status: int = 0, endpoint: str = "")
```

The site refused a search for using more terms than the account may.

Source: [`boorulab/errors.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/errors.py)
