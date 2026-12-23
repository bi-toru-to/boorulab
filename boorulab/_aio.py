"""Blocking forms of BooruLab's coroutines, for scripts and the command line.

Each async entry point (``download_async``, ``fetch_async``...) has a blocking twin made
by :func:`blocking`: the same signature and the same work, run to its end -- and refused
inside a running event loop, where the coroutine should be awaited instead.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
from typing import Any, Callable, Coroutine

from .errors import StateError
from .i18n import msg


def run(coro: Coroutine[Any, Any, Any], name: str = "this call") -> Any:
    """Run ``coro`` to its end; inside a running event loop, refuse (and close it)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:  # no loop running: this call may start one
        return asyncio.run(coro)
    coro.close()
    raise StateError(
        msg(
            "{name}() cannot be called from inside a running event loop; await {coro}() instead",
            name=name,
            coro=getattr(coro, "__name__", "the coroutine"),
        )
    )


def blocking(coroutine_function: Callable[..., Coroutine[Any, Any, Any]]) -> Callable[..., Any]:
    """The blocking twin of ``coroutine_function``, named without its ``_async``."""
    name = coroutine_function.__name__.removesuffix("_async")

    @functools.wraps(coroutine_function)
    def call(*args: Any, **kwargs: Any) -> Any:
        return run(coroutine_function(*args, **kwargs), name)

    call.__name__ = name
    call.__qualname__ = coroutine_function.__qualname__.removesuffix("_async")
    # cleandoc: before Python 3.13 a docstring keeps its indentation, which after the
    # line added here would no longer be taken off by help() or by the reference's pages.
    call.__doc__ = (
        f"The blocking form of :func:`{coroutine_function.__name__}`, for "
        f"scripts and the command line.\n\n{inspect.cleandoc(coroutine_function.__doc__ or '')}"
    )
    return call
