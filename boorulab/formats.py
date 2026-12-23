"""Versions of the files BooruLab keeps -- settings, collections, saved searches, the list
of databases, ledgers, a build's record, a running server's file -- so that one written by
a newer BooruLab is refused in words rather than misread, or overwritten.

Each JSON file carries ``format_version``; a ledger, a parquet file, carries it in its
metadata. A file from before versions were kept reads as version 1.
"""

from __future__ import annotations

from typing import Any

from .errors import NewerFormatError
from .i18n import msg

#: The key every versioned file carries.
KEY = "format_version"


def check(data: Any, current: int, where: Any) -> int:
    """The version of ``data`` (a file's loaded object, or the value of its key), refused
    with :class:`NewerFormatError` when newer than ``current``."""
    found = data.get(KEY, 1) if isinstance(data, dict) else 1 if data is None else data
    if isinstance(found, str) and found.isdigit():
        found = int(found)
    if not isinstance(found, int) or isinstance(found, bool) or found < 1:
        raise NewerFormatError(
            msg(
                "{where}: {key} must be a whole number, not {found!r}",
                where=where,
                key=KEY,
                found=found,
            ),
            field_path=(KEY,),
            input_value=found,
        )
    if found > current:
        raise NewerFormatError(
            msg(
                "{where} was written by a newer BooruLab (format {found}; this one reads up to {current}): update BooruLab to use it",
                where=where,
                found=found,
                current=current,
            ),
            field_path=(KEY,),
            input_value=found,
        )
    return found


def without(data: dict[str, Any], current: int, where: Any) -> dict[str, Any]:
    """``data`` checked, and without its version: what a model built from it expects."""
    check(data, current, where)
    return {k: v for k, v in data.items() if k != KEY}
