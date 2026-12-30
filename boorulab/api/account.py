"""Checking an account, and topping up a database built from a site's exports.

Both were the command line's own code; here, so the app does exactly what
``boorulab auth test`` and ``boorulab api topup`` do.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import site_waits
from ..credentials import Credentials, find_credentials
from ..errors import AuthError, ConfigError
from ..events import NEVER_CANCELLED, Cancellation, Reporter
from .._aio import run as run_blocking
from .fetch import FetchReport, fetch
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options.query import QueryBase
    from ..sites.base import Site

__all__ = ["test_account", "topup"]


def test_account(site: Site | str, credentials: Credentials | None = None) -> dict[str, Any]:
    """Make one request with ``site``'s stored credentials (or those given): the
    account where the site describes one, else a one-post search. Returns where the
    credentials came from and what the site said of the account. Never the key."""
    from ..sites import get_site
    from .client import ApiClient

    site = get_site(site)
    if site.api is None:
        raise ConfigError(
            msg("{title} declares no API", title=site.title or site.name),
            field_path=("site",),
            input_value=site.name,
        )
    creds = find_credentials(site.name, credentials)
    if creds is None:
        raise AuthError(
            msg("no credentials for {title} are stored", title=site.title or site.name),
            site=site.name,
        )

    async def run() -> dict[str, Any]:
        async with ApiClient(site, creds, max_retry_after=site_waits.WHILE_WATCHED) as client:
            info = await client.account()
            if not info:
                await client.items(site.api_spec().posts, {site.api_spec().posts.limit_param: 1})
            return info

    info = run_blocking(run(), "account")
    return {
        "site": site.name,
        "source": creds.source,
        "term_limit": info.get("term_limit"),
        "user_id": info.get("user_id"),
    }


def topup(
    root: str | Path,
    *,
    search: str = "",
    query: QueryBase | None = None,
    into: str | Path | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> tuple[FetchReport, Any]:
    """Fetch the posts newer than a database's newest and add them to it, for a
    database built from the site's exports. Returns the fetch's report and the
    append's (None when nothing was new)."""
    import polars as pl

    from ..db.append import append_export
    from ..db.common import BuildReport
    from ..paths import DbPaths
    from ..sites import UNRECORDED_SITE, get_site

    paths = DbPaths.of(root)
    if not any(paths.posts.glob("*.parquet")):
        raise ConfigError(
            msg("no database under {root}; build one first", root=paths.root),
            field_path=("root",),
            input_value=str(root),
        )
    meta = BuildReport.load(paths.meta) if paths.meta.exists() else BuildReport()
    site = get_site(meta.site or UNRECORDED_SITE)
    newest = int(pl.scan_parquet(paths.posts_glob).select(pl.col("id").max()).collect().item())
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    if into:
        into = Path(into)
    else:
        # Named by the second; a top-up in the same second as another takes the next name.
        into = paths.root / "exports" / f"{site.name}-topup-{stamp}"
        count = 1
        while into.exists():
            count += 1
            into = into.with_name(f"{site.name}-topup-{stamp}-{count}")
    report = fetch(
        site,
        into,
        search=search,
        query=query,
        anonymous=anonymous,
        rate=rate,
        max_requests=max_requests,
        pools=False,
        reporter=reporter,
        cancel=cancel,
        newer_than=newest,
    )
    if not report.posts or cancel.is_cancelled:
        return report, None
    return report, append_export(paths.root, into, reporter=reporter, cancel=cancel)
