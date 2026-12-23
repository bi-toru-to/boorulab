"""The service's operations: one registry of named calls with JSON-Schema'd inputs.

Every way into BooruLab that is not Python -- the web app's HTTP routes, the ComfyUI
nodes, the MCP tools -- is a thin adapter over these. Each :class:`Operation` names a
pydantic model for its input (so its JSON Schema, validation and error paths come free)
and returns plain JSON data. A long one is a *job*: it runs on a worker with progress
events and a cancel token, and its call returns the job instead of the result.

The operations live by what they serve -- :mod:`.query`, :mod:`.saving`,
:mod:`.collections`, :mod:`.app` -- each registering its own on import; their inputs are
in :mod:`.args`. An extension adds an operation with :func:`operation`, and every adapter
offers it with no edit of its own.
"""

from __future__ import annotations

from ...operations import OPERATIONS, Operation, jsonable, operation
from . import app, collections, query, saving, updating  # noqa: F401 -- each registers its operations

# Where the service's other modules find what they share:
from .args import _ARGS, DbArgs, NoArgs, QueryArgs, RowArgs, _first_error  # noqa: F401
from .query import post_rows  # noqa: F401

__all__ = ["OPERATIONS", "Operation", "jsonable", "operation"]
