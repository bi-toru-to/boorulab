"""Reading a site's JSON: a value at a dotted path, and a JSON value as export text.

Used by the API client and by the database build's extra tables, so a module of its own
beneath both.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


def json_text(value: Any) -> str | None:
    """A JSON value as the text an export would hold."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "t" if value else "f"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(t for v in value if (t := json_text(v)) is not None)
    return json.dumps(value, ensure_ascii=False)


def get_path(item: Any, path: str) -> Any:
    """``item["file"]["md5"]`` for ``"file.md5"``; a number indexes a list; anything
    missing is None."""
    value = item
    for part in path.split("."):
        if isinstance(value, Mapping):
            value = value.get(part)
        elif isinstance(value, list) and part.lstrip("-").isdigit():
            index = int(part)
            value = value[index] if -len(value) <= index < len(value) else None
        else:
            return None
        if value is None:
            return None
    return value
