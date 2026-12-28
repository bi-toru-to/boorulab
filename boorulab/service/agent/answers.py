"""What the tools share: reading a search, short answers -- sizes in words, a post in
brief -- and the confirmation that binds a run to its plan.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any
from pydantic import BaseModel

if TYPE_CHECKING:
    from .. import Service
from .registry import ToolError


def _live(db: str | None) -> bool:
    return (db or "").startswith("live:")


#: The tools a live source answers: said by ``sources`` and by each refusal.
LIVE_TOOLS = "search_syntax, find_posts and get_post"

#: The order a search is read in when it names none, as find_posts lists a database's
#: posts: the query's ``sort_by``, and the search's own word for it.
NEWEST = ("date_desc", "order:date")


def _database_only(db: str | None, what: str) -> None:
    if _live(db):
        raise ToolError(
            f"{what} needs a database on this computer; a live source answers {LIVE_TOOLS}"
        )


def _read(svc: Service, db: str | None, search: str) -> tuple[dict[str, Any], list[str], str]:
    """The search as a query, what is worth saying about how it was read, and the search
    as text. A term that cannot be read is refused: dropping it would widen the search.

    Where the order decides which posts are meant -- ``limit:N``, the first N -- and the
    search names none, it is newest first, as find_posts lists a database's posts: else
    a save of ``limit:3`` took the database's first three, its best-scored, not the three
    find_posts had shown for the same words. A shaping step (``top_percent:``,
    ``limit_per:``) ranks posts by its own measure, score unless it names another, so
    the order does not decide what it keeps, and is left as written.
    """
    parsed = svc.call("parse", {"db": db, "text": search})
    problems = parsed.get("problems") or []
    for problem in problems:
        if problem.get("severity") == "error":
            raise ToolError(
                f"{problem['message']} (in {problem.get('term')!r}): correct or "
                "remove that term; search_syntax lists what a search can say"
            )
    query, notes = parsed["query"], [p["message"] for p in problems]
    if not _live(db) and not query.get("sort_by") and query.get("top_n"):
        query = {**query, "sort_by": NEWEST[0]}
        search = f"{search} {NEWEST[1]}"
        notes.append(
            "the search names no order, so its posts are taken newest first, as find_posts "
            "lists them: limit:N keeps the N newest (order:score limit:N, the N best)"
        )
    return query, notes, search


def _query(svc: Service, db: str | None, search: str) -> tuple[dict[str, Any], list[str]]:
    """The search as a query, and what is worth saying about how it was read
    (:func:`_read`)."""
    query, notes, _ = _read(svc, db, search)
    return query, notes


def _size(n: int | None) -> str | None:
    if n is None:
        return None
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1000
    return None  # pragma: no cover


def _total_size(plan: dict[str, Any]) -> str | None:
    """The size of a plan's, a batch's or a search's posts in words. Where the site gives no
    file sizes it says so: "0 bytes" would pass for a save that takes no room."""
    unsized = plan.get("unsized") or 0
    if unsized and unsized >= plan["posts"]:
        return "unknown: the site gives no file sizes"
    size = _size(plan.get("bytes"))
    if unsized:
        return (
            f"{size} for those with a known size; the site gives no size for the other {unsized:,}"
        )
    return size


def _with_notes(out: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    if notes:
        out["notes"] = notes
    return out


def _post(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "rating": row.get("rating"),
        "score": row.get("score"),
        "favs": row.get("fav_count"),
        "media": row.get("media"),
        "ext": row.get("ext"),
        "size": (
            f"{row['width']}x{row['height']}" if row.get("width") and row.get("height") else None
        ),
        "date": (str(row["created_at"])[:10] if row.get("created_at") else None),
        "page": row.get("page"),
    }
    return {k: v for k, v in out.items() if v is not None}


def _confirmation(kind: str, args: BaseModel, plan: dict[str, Any]) -> str:
    """What binds a run to the plan the user saw: these arguments, these posts, this size.
    Not a secret; a changed search, folder or database gives another."""
    data = args.model_dump(exclude={"confirmation"})
    data.update(kind=kind, posts=plan.get("posts"), bytes=plan.get("bytes"))
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _stale(what: str) -> ToolError:
    return ToolError(
        f"that confirmation is not for this {what} as it is now -- its "
        "arguments or its posts changed: plan it again and show the user the "
        "new plan"
    )
