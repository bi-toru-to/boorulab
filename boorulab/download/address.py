"""A file's address asked of the site as the file is about to be fetched: the
``file_address`` hook of a site whose addresses cannot be built from a post's columns.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Mapping
from urllib.parse import urlsplit

import polars as pl

from ..errors import ApiError, BooruLabError, ConfigError
from ..i18n import msg
from .urls import is_local_host, safe_source_link

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..api.client import ApiClient
    from ..sites.base import Site
    from .files import _Item


@dataclass(frozen=True, slots=True)
class FileAsk:
    """What a site's ``file_address`` hook is asked: one post's file, in one variant."""

    #: The post's columns, as the database holds them.
    post: Mapping[str, Any]
    #: ``"original"``, or another of the site's variants (its thumbnail, say).
    variant: str = "original"
    _tables: Any = None

    def table(self, name: str) -> pl.DataFrame | None:
        """One of the database's extra tables, where the site keeps what a post's
        columns do not (its own id for the post, say); None when the posts come from
        no database (a live search) or the database has no such table."""
        if self._tables is None:
            return None
        try:
            return self._tables.get(name)
        except ConfigError:
            return None


def address_asker(
    site: Site, client: ApiClient, frame: pl.DataFrame, variant: str, tables: Any = None
) -> Callable[[_Item], Awaitable[tuple[str, ...] | None]]:
    """What the downloader calls for each post still to fetch: the site's hook, asked
    through ``client`` (paced as the site's API is), and its answer made safe to fetch."""
    hook = site.file_address
    row_of = {int(post_id): row for row, post_id in enumerate(frame["id"].to_list())}
    local = is_local_host(urlsplit(client.api.base_url).hostname or "")

    async def ask(item: _Item) -> tuple[str, ...] | None:
        post = frame.row(row_of[item.post_id], named=True)
        try:
            address = await hook(client, FileAsk(post, variant, tables))
        except (BooruLabError, asyncio.CancelledError):
            raise
        except Exception as exc:  # noqa: BLE001 -- a site module's code: named, never a traceback
            failed = client.redact(f"{type(exc).__name__}: {exc}")
            raise ApiError(
                msg(
                    "{name}'s own code (file_address) failed for post {id}: {error}",
                    name=site.name,
                    id=item.post_id,
                    error=failed,
                ),
                site=site.name,
            ) from exc
        if address is None:
            return None
        link = safe_source_link(str(address), allow_local=local)
        if link is None:
            raise ApiError(
                msg(
                    "{name}'s own code (file_address) gave no web address for post {id}",
                    name=site.name,
                    id=item.post_id,
                ),
                site=site.name,
            )
        return (link,)

    return ask
