"""Query and options models.

``Query`` and ``PoolQuery`` are *generated from the registry*, so registering a filter
adds a keyword with no edit here. Everything is a pydantic model, which buys three
things the UI contract needs at once: values round-trip through plain data (R2), a
JSON Schema describes every field for form generation (R3), and validation failures
carry a field path (R4).

Validation never touches the filesystem (R1). Nothing in this package creates a
directory, opens a file, or reads the database -- a UI can re-validate a half-typed
form on every keystroke without side effects.

Three parts; the profile builds on the other two, which are independent of each other:

* :mod:`~boorulab.options.query` -- the query models and how a query is read from text and
  stored as data;
* :mod:`~boorulab.options.stage_options` -- what the download, tag-file and resize stages
  take;
* :mod:`~boorulab.options.profile` -- :class:`Profile`, a whole job as data.

Everything is importable from here, as it always was: ``from boorulab.options import
DownloadOptions, Profile, query_model``.
"""

from __future__ import annotations

from ..errors import UnknownFilterError
from .query import (
    PoolSortBy,
    QueryBase,
    ScopedBlock,
    SortBy,
    as_query_dict,
    build_query_model,
    coerce_text,
    parse_criteria,
    query_data,
    query_model,
)
from .stage_options import (
    CdnLayout,
    DownloadOptions,
    ImagePolicy,
    TagFileOptions,
)
from .profile import (
    Batch,
    DEFAULT_STAGES,
    HistoryOptions,
    ReportOptions,
    Profile,
    stored_query,
)

__all__ = [
    "Batch",
    "CdnLayout",
    "DEFAULT_STAGES",
    "DownloadOptions",
    "HistoryOptions",
    "ReportOptions",
    "ImagePolicy",
    "PoolSortBy",
    "Profile",
    "QueryBase",
    "ScopedBlock",
    "SortBy",
    "TagFileOptions",
    "UnknownFilterError",
    "as_query_dict",
    "build_query_model",
    "coerce_text",
    "parse_criteria",
    "query_data",
    "query_model",
    "stored_query",
]
