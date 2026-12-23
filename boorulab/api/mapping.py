"""From an API's JSON to canonical frames, by the site's declaration.

A page is a few hundred items, so values are pulled out in Python -- one path lookup
per column per item -- and then every column is cast by the site's parser as a whole,
exactly as an export's text would be. JSON becomes that text the way an export writes
it: ``true``/``false`` as ``t``/``f``, a list one item per line, an object as JSON.
"""

from __future__ import annotations

from ..json_paths import get_path, json_text  # noqa: F401 -- also where they always were

import html
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Mapping, cast

import polars as pl

from .. import schema
from ..errors import ConfigError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..sites.api import ApiTags


def items_at(response: Any, path: str) -> list:
    """The list of items in a response.

    An empty ``path`` means the response is the list -- or, as e621 answers a search
    with no results, an object holding one empty list (``{"tags": []}``). A missing
    key is an empty page: Gelbooru leaves ``post`` out when nothing matched.
    """
    if path and isinstance(response, list):
        # The site answers in another shape than the one read here: said, never an
        # empty page (e621's search became a bare list in 2026).
        raise ConfigError(msg("expected {path} in an object, got a list", path=path))
    value = get_path(response, path) if path else response
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, Mapping) and not path:
        lists = [v for v in value.values() if isinstance(v, list)]
        if len(lists) == 1 and not lists[0]:
            return []
    raise ConfigError(
        msg(
            "expected a list at {path}, got {name}",
            path=path or "the top level",
            name=type(value).__name__,
        )
    )


#: Where a site writes what went wrong, when it answers an error as a successful response.
_ERROR_KEYS = ("error", "message", "reason")


def error_in(response: Any, path: str) -> str | None:
    """What a response says went wrong, where it says that in place of the list.

    A site may answer an error with a 200: an object with a message (``error``,
    ``message`` or ``reason``) or ``success: false``, and no list. Read as an empty page
    that is "the search found nothing", which is not what the site said. None when the
    list is there or nothing says the request failed; an empty string when it failed
    without a reason. An XML answer's root attributes are under ``@attributes``
    (:func:`boorulab.api.client.xml_answer`), so they are read too.
    """
    if not isinstance(response, Mapping):
        return None
    if path:
        if get_path(response, path) is not None:
            return None
    elif any(isinstance(value, list) for value in response.values()):
        return None
    attributes = response.get("@attributes")
    for holder in (response, attributes if isinstance(attributes, Mapping) else {}):
        values = [holder.get(key) for key in _ERROR_KEYS]
        said = [value for value in values if value and value is not True]
        if said:
            text = next((value for value in said if isinstance(value, str)), None)
            return text if text is not None else (json_text(said[0]) or "").replace("\n", ", ")
        # ``"error": true`` or ``"success": false`` alone says only that it failed.
        if any(value is True for value in values) or str(holder.get("success")).lower() == "false":
            return ""
    return None


def next_cursor(response: Any, paging: Any) -> str | None:
    """Where the site says the next page starts, for a site paged by its own cursor
    (``Paging.kind == "cursor"``); None when it says there is none, or pages another way."""
    if paging is None or paging.kind != "cursor" or not isinstance(response, Mapping):
        return None
    if paging.more and not get_path(response, paging.more):
        return None
    value = get_path(response, paging.next)
    return None if value is None or value == "" else str(value)


def frame_from(items: list, columns: Mapping[str, Any], table: str, site: Site) -> pl.DataFrame:
    """The mapped ``columns`` of ``table`` for ``items``, parsed and typed."""
    canon = schema.TABLES[table]
    texts = {
        name: [json_text(get_path(item, f.path)) for item in items] for name, f in columns.items()
    }
    text = pl.DataFrame(texts, schema={name: pl.String for name in columns})
    return text.select(
        [
            f.parse.expr(name, canon[name].dtype, site)
            .cast(canon[name].dtype, strict=False)
            .alias(name)
            for name, f in columns.items()
        ]
    )


@dataclass
class PostsPage:
    """One page of posts, mapped."""

    frame: pl.DataFrame
    #: tag name -> category code, from a site that groups a post's tags by category
    categories: dict[str, int] = field(default_factory=dict)
    pool_ids: set[int] = field(default_factory=set)
    #: The lowest id on the page, whatever was kept: where the next page starts.
    min_id: int | None = None
    max_id: int | None = None
    #: Posts the site listed without a file -- Danbooru hides some from accounts below
    #: Gold -- which cannot be downloaded or identified, so are left out.
    hidden: int = 0
    items: int = 0


def posts_page(items: list, site: Site) -> PostsPage:
    """Map one page of an API's post search."""
    spec = site.api_spec().posts
    frame = frame_from(items, spec.columns, "posts", site)
    names, categories = _post_tags(items, spec.tags, site)
    frame = frame.with_columns(pl.Series("tags", names, dtype=pl.List(pl.String())))
    pool_ids: set[int] = set()
    if spec.pools:
        for item in items:
            for value in get_path(item, spec.pools) or ():
                try:
                    pool_ids.add(int(value))
                except (TypeError, ValueError):  # not a number: not a pool id
                    continue
    ids = frame["id"].drop_nulls()
    usable = (
        pl.col("id").is_not_null()
        & pl.col("md5").is_not_null()
        & (pl.col("md5").str.len_chars() > 0)
    )
    kept = frame.filter(usable)
    return PostsPage(
        frame=kept,
        categories=categories,
        pool_ids=pool_ids,
        min_id=int(cast(int, ids.min())) if ids.len() else None,
        max_id=int(cast(int, ids.max())) if ids.len() else None,
        hidden=frame.height - kept.height,
        items=len(items),
    )


def _post_tags(items: list, spec: ApiTags, site: Site) -> tuple[list[list[str]], dict[str, int]]:
    codes = site.category_codes()
    names_per_post: list[list[str]] = []
    categories: dict[str, int] = {}
    unescape = html.unescape if spec.unescape_html else (lambda s: s)
    groups = spec.groups.items() if spec.groups else ((None, spec.path),)
    for item in items:
        names: list[str] = []
        for category, path in groups:
            if path is None:  # neither groups nor a path: nothing says where the tags are
                continue
            value = get_path(item, path)
            if value is None:
                continue
            found = (
                [str(v) for v in value] if isinstance(value, list) else str(value).split(spec.sep)
            )
            for name in found:
                name = unescape(name)
                if not name:
                    continue
                names.append(name)
                if category is not None:
                    categories.setdefault(name, codes[category])
        names_per_post.append(names)
    return names_per_post, categories


def lookup_batches(
    names: Iterable[str], *, limit: int, sep: str, max_chars: int
) -> list[list[str]]:
    """Cut ``names`` into requests: at most ``limit`` each, and short enough that the
    joined, URL-encoded list stays under ``max_chars``."""
    from urllib.parse import quote

    batches: list[list[str]] = []
    current: list[str] = []
    size = 0
    for name in names:
        cost = len(quote(name, safe="")) + len(quote(sep, safe=""))
        if current and (len(current) >= limit or size + cost > max_chars):
            batches.append(current)
            current, size = [], 0
        current.append(name)
        size += cost
    if current:
        batches.append(current)
    return batches


__all__ = [
    "PostsPage",
    "error_in",
    "frame_from",
    "get_path",
    "items_at",
    "json_text",
    "lookup_batches",
    "next_cursor",
    "posts_page",
]
