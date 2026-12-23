"""Saved searches: a query kept under a name, beside the database it searches.

One small JSON file per workspace (``searches.json`` in its root), because a search's
tags belong to one site's vocabulary. Each entry keeps the query as plain data -- what
:func:`~boorulab.options.query.query_data` gives -- so a search holding something the
search box cannot write (a ``.when()`` block) is kept whole, and the text it was typed
as, for showing. Written atomically and sorted by name, so the file diffs cleanly.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from pydantic import BaseModel, ConfigDict, Field

from .errors import ConfigError, UsageError
from . import formats
from .paths import atomic_write
from .i18n import msg
from .text_input import ENCODING

#: The saved-searches file's format (see :mod:`boorulab.formats`).
SEARCHES_FORMAT = 1

__all__ = ["SavedSearch", "SavedSearches"]


class SavedSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120, description="What it is called.")
    query: dict[str, Any] = Field(default_factory=dict, description="The query, as plain data.")
    text: str = Field(default="", description="The search text it was typed as.")
    saved_at: str = Field(default="", description="When it was last saved (UTC, ISO 8601).")


class SavedSearches:
    """The saved searches of one workspace. Constructing one touches nothing."""

    FILE = "searches.json"

    def __init__(self, root: str | Path) -> None:
        self.path = Path(root) / self.FILE

    def list(self) -> list[SavedSearch]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding=ENCODING))
        except (OSError, ValueError) as exc:
            raise ConfigError(
                msg(
                    "{path} is not readable: {exc}; mend it, or move it aside to start the "
                    "saved searches afresh",
                    path=self.path,
                    exc=exc,
                ),
                field_path=("searches",),
            ) from None
        formats.check(data, SEARCHES_FORMAT, self.path)
        return [SavedSearch.model_validate(item) for item in data.get("searches", [])]

    def get(self, name: str) -> SavedSearch:
        saved = self.list()
        for search in saved:
            if search.name == name:
                return search
        raise ConfigError(
            msg(
                "no saved search named {name!r}; saved: {names}",
                name=name,
                names=", ".join(sorted(s.name for s in saved)) or msg("none yet"),
            ),
            field_path=("name",),
            input_value=name,
        )

    def save(self, search: SavedSearch) -> SavedSearch:
        """Add or replace by name. The query is validated before anything is written."""
        from .options.query import query_data, query_model
        from .registry import POST

        query = query_data(query_model(POST).model_validate(search.query))
        stamped = search.model_copy(
            update={
                "query": json.loads(json.dumps(query, default=_plain)),
                "saved_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            }
        )
        kept = [s for s in self.list() if s.name != search.name] + [stamped]
        self._write(kept)
        return stamped

    def delete(self, name: str) -> bool:
        searches = self.list()
        kept = [s for s in searches if s.name != name]
        if len(kept) == len(searches):
            return False
        self._write(kept)
        return True

    def _write(self, searches: Sequence[SavedSearch]) -> None:
        payload = {
            formats.KEY: SEARCHES_FORMAT,
            "searches": [s.model_dump() for s in sorted(searches, key=lambda s: s.name)],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with atomic_write(self.path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")


def _plain(value: Any) -> Any:
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    raise UsageError(f"{type(value).__name__} is not JSON")
