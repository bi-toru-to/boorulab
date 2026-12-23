"""The registry of named operations every front end shares -- the web app's routes, the
ComfyUI pack, the MCP tools -- and the JSON their answers are made of.

A core module: the service (:mod:`boorulab.service`) registers its operations here, and
an extension adds its own with :func:`operation`, so nothing below the service imports
the service to find them.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Any, Callable, Mapping

import polars as pl
from pydantic import BaseModel

from ._registry import Registry
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pydantic import TypeAdapter

__all__ = ["OPERATIONS", "Operation", "jsonable", "operation"]


@dataclass(frozen=True)
class Operation:
    name: str
    help: str
    input: type[BaseModel]
    run: Callable[..., Any]
    job: bool = False
    group: str = ""
    #: For a job: its title in a jobs list, from the validated input.
    title: Callable[[Any], str] | None = None
    #: Cheap and bounded (no scan of the posts): may run beside other calls. Anything
    #: else runs one at a time, so parallel scans never add up past the memory budget.
    light: bool = False
    #: For a job: the folder it writes into, from the service and the validated input.
    folder: Callable[[Any, Any], Any] | None = None
    #: For a job: raises if it cannot start, so the caller hears at once rather than
    #: from a failed job.
    check: Callable[[Any, Any], Any] | None = None
    #: Its answer describes the app: words for a person under these keys -- labels, help
    #: -- are translated at the service's boundary as well as its messages
    #: (:func:`boorulab.i18n.localize`). True means the usual keys (``TEXT_FIELDS``); a
    #: set names exactly the keys. Never for data a person wrote, such as posts.
    words: bool | frozenset[str] = False

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "help": self.help,
            "job": self.job,
            "group": self.group,
            "light": self.light,
            "input": self.input.model_json_schema(),
        }


OPERATIONS: Registry[Operation] = Registry("operation")


def operation(
    name: str,
    input: type[BaseModel],
    *,
    job: bool = False,
    group: str = "",
    title: Callable[[Any], str] | None = None,
    help: str | None = None,
    light: bool = False,
    folder: Callable[[Any, Any], Any] | None = None,
    check: Callable[[Any, Any], Any] | None = None,
    words: bool | frozenset[str] = False,
) -> Callable:
    """Register ``fn(service, args)`` -- or ``fn(service, args, reporter, cancel)`` for a
    job -- as an operation. Its docstring's first paragraph is its help. ``light``
    marks one that reads no posts; a job only starts when called, so it is light.
    ``words`` one whose answer is translated into the language of the request."""

    def register(fn: Callable[..., Any]) -> Callable[..., Any]:
        text = help or (fn.__doc__ or "").strip().split("\n\n")[0]
        OPERATIONS.add(
            Operation(
                name=name,
                help=" ".join(text.split()),
                input=input,
                run=fn,
                job=job,
                group=group,
                title=title,
                light=light or job,
                folder=folder,
                check=check,
                words=words,
            )
        )
        return fn

    return register


@cache
def _any_value() -> TypeAdapter:
    from pydantic import TypeAdapter

    return TypeAdapter(Any)


def jsonable(value: Any) -> Any:
    """Plain JSON data: frames become lists of rows, sets sorted lists, dates ISO text;
    texts made with :func:`boorulab.i18n.msg` in the language of the request."""
    from .i18n import localize

    if isinstance(value, pl.DataFrame):
        value = value.to_dicts()
    value = localize(value, fields=frozenset())

    def fallback(obj: Any) -> Any:
        if isinstance(obj, (set, frozenset)):
            return sorted(obj, key=str)
        if isinstance(obj, pl.DataFrame):
            return obj.to_dicts()
        if hasattr(obj, "as_dict"):
            return obj.as_dict()
        return str(obj)

    return _any_value().dump_python(_sets_sorted(value), mode="json", fallback=fallback)


def _sets_sorted(value: Any) -> Any:
    """Sets as sorted lists, at any depth: pydantic writes a set in its own iteration
    order, which changes from run to run, so the same query would read differently."""
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    if isinstance(value, Mapping):
        return {k: _sets_sorted(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sets_sorted(v) for v in value]
    return value
