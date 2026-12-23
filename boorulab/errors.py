"""Domain errors.

Every error carries machine-readable fields alongside its message so a UI can attach
it to the widget that caused it instead of showing a traceback (UI contract R4).
"""

from __future__ import annotations

from typing import Any, Mapping


def message_of(exc: BaseException) -> str:
    """An error's message for a person: in the language of the request when it was
    made with :func:`boorulab.i18n.msg`, else as it was written."""
    from .i18n import Message, translate

    first = exc.args[0] if len(exc.args) == 1 else None
    return translate(first) if isinstance(first, Message) else str(exc)


def message_arg(exc: BaseException) -> str:
    """The message ``exc`` was made with, as it was -- a :func:`~boorulab.i18n.msg` still
    one -- to raise again with another field path, translatable as before."""
    return exc.args[0] if len(exc.args) == 1 and isinstance(exc.args[0], str) else str(exc)


class BooruLabError(Exception):
    """The base class of every error this library raises on purpose.

    For example::

        try:
            ws.collect(Query(require="no_such_tag"))
        except BooruLabError as error:
            print(type(error).__name__)  # UnknownTagError
    """

    def as_dict(self) -> dict[str, Any]:
        """The error as plain data, for JSON: its type's name and its message. Each
        kind of error adds what it carries."""
        return {"type": type(self).__name__, "message": message_of(self)}


class ConfigError(BooruLabError, ValueError):
    """A value the caller gave is not valid.

    ``field_path`` has the shape of pydantic's
    ``ValidationError.errors()[i]["loc"]``, so the same UI code can show both kinds
    of failure.

    It is a :class:`ValueError`, so pydantic wraps it in a ``ValidationError`` when
    it is raised inside a validator. A caller then sees one type of error, whether
    the check was pydantic's or the library's own.
    """

    def __init__(
        self,
        message: str,
        *,
        field_path: tuple[str | int, ...] = (),
        input_value: Any = None,
    ) -> None:
        super().__init__(message)
        self.field_path = field_path
        self.input_value = input_value

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": type(self).__name__,
            "message": message_of(self),
            "field_path": list(self.field_path),
            "input_value": self.input_value,
        }


class UsageError(BooruLabError, TypeError):
    """BooruLab was called in a way it does not support -- a mistake in the calling code,
    such as registering two filters under one name, rather than in a value someone typed.

    Inherits from :class:`TypeError`, which is what such mistakes raised before.
    """


class StateError(BooruLabError, RuntimeError):
    """BooruLab was called where it cannot work: a blocking call from inside a running
    event loop, or cancelling the shared token nobody may cancel.

    Inherits from :class:`RuntimeError`, which is what these raised before.
    """


class NotEnoughSpaceError(BooruLabError):
    """A save the destination's disk cannot hold, refused before anything is fetched.

    ``needed`` and ``free`` are bytes; ``path`` is the folder.
    """

    def __init__(self, message: str, *, needed: int, free: int, path: str) -> None:
        super().__init__(message)
        self.needed, self.free, self.path = needed, free, path


class NewerFormatError(ConfigError):
    """A file was written by a newer BooruLab, in a format this one does not read."""


class UnknownTagError(ConfigError):
    """A tag in a query is not in the vocabulary, or a wildcard matched nothing."""


class UnknownFilterError(ConfigError):
    """A filter name was used that is not registered for what is being queried."""


class DbNotFoundError(BooruLabError):
    """A database export or a built Parquet file that is needed is missing.

    It carries what was looked for and where, and its message says how to get it: the
    command that downloads a site's export files where the site lists them, or the
    folders to put files downloaded by hand in.
    """

    def __init__(self, message: str, *, root: str = "", patterns: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.root = root
        self.patterns = patterns

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": type(self).__name__,
            "message": message_of(self),
            "root": self.root,
            "patterns": list(self.patterns),
        }


class PoolsNotBuiltError(DbNotFoundError):
    """A pool query was run, and the pools tables have not been built."""


class MalformedExportError(BooruLabError):
    """A CSV export could not be read into the shape expected.

    ``canary`` is the share of rows whose md5 did not look like an md5. A high share
    means rows were split in the wrong places.
    """

    def __init__(self, message: str, *, path: str = "", canary: float | None = None) -> None:
        super().__init__(message)
        self.path = path
        self.canary = canary

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": type(self).__name__,
            "message": message_of(self),
            "path": self.path,
            "canary": self.canary,
        }


class Cancelled(BooruLabError):
    """Raised at a safe point after a ``Cancellation`` has been asked to stop."""


class ApiError(BooruLabError):
    """A site's API refused a request, or failed it.

    The message never holds a credential: a URL in it has had its key removed, and
    the login is never quoted. ``status`` is the HTTP status (0 for a network
    failure), ``site`` is the site asked, and ``endpoint`` is the route's path,
    without parameters.
    """

    def __init__(
        self, message: str, *, site: str = "", status: int = 0, endpoint: str = ""
    ) -> None:
        super().__init__(message)
        self.site = site
        self.status = status
        self.endpoint = endpoint

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": type(self).__name__,
            "message": message_of(self),
            "site": self.site,
            "status": self.status,
            "endpoint": self.endpoint,
        }


class AuthError(ApiError):
    """The site needs credentials it was not given, or refused the ones it was."""


class SearchTooLongError(ApiError):
    """The site refused a search for using more terms than the account may."""


class RunFailed(BooruLabError):
    """A run of a profile stopped on an error after it had started work.

    ``report`` is the :class:`~boorulab.runner.RunReport` of everything done until
    then, so a UI can show what did finish beside the error. ``batch`` and ``stage``
    say where it happened, and the original exception is the ``__cause__``. An error
    found before any work, such as a bad query or an unknown stage, is raised as
    itself.
    """

    def __init__(
        self,
        message: str,
        *,
        report: Any = None,
        batch: str = "",
        stage: str = "",
        field_path: tuple[str | int, ...] = (),
    ) -> None:
        super().__init__(message)
        self.report = report
        self.batch = batch
        self.stage = stage
        self.field_path = field_path

    def as_dict(self) -> dict[str, Any]:
        cause = self.__cause__
        return {
            "type": type(self).__name__,
            "message": message_of(self),
            "batch": self.batch,
            "stage": self.stage,
            "field_path": list(self.field_path),
            "cause": type(cause).__name__ if cause is not None else None,
            "report": self.report.as_dict() if self.report is not None else None,
        }


def validation_message(item: Mapping[str, Any]) -> str:
    """A pydantic error item said for a person, not a programmer.

    "Extra inputs are not permitted" is what a query says about a key it has no field
    for -- usually a filter added by an extension that is not loaded in this run. A
    validator's own message comes as it was made, so it can still be translated.
    """
    own = (item.get("ctx") or {}).get("error")
    if isinstance(own, ValueError) and _is_message(message_arg(own)):
        return message_arg(own)
    if item.get("type") == "extra_forbidden":
        return (
            "not a filter or setting BooruLab knows; if an extension adds it, that "
            "extension is not loaded"
        )
    return str(item.get("msg", "")).removeprefix("Value error, ")


def located_message(item: Mapping[str, Any]) -> str:
    """:func:`validation_message` after where in the data it is; one a validator made to
    be translated says where itself, in the words a form shows."""
    said = validation_message(item)
    where = ".".join(map(str, item.get("loc", ())))
    return f"{where}: {said}" if where and not _is_message(said) else said


def _is_message(text: str) -> bool:
    from .i18n import Message

    return isinstance(text, Message)
