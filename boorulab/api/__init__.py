"""What is asked of a site: its API, and the list it gives of its export files.

:func:`fetch` runs a search into a BooruLab export (:mod:`boorulab.exchange`); ``boorulab db
build --from`` makes a database of it, and everything else in the library works on it
as on one built from the site's exports. :func:`sync` continues an export with what the
site has gained since. How each site's API is asked and read is the site's declaration
(:class:`~boorulab.sites.ApiSpec`); where the key lives is :mod:`boorulab.credentials`.

Where a site lists its export files (:class:`~boorulab.sites.ExportList`),
:func:`plan_exports` says what a workspace lacks of them, :func:`download_database`
downloads them and builds, and :func:`update_database` brings a database up to date,
using whatever its site offers. All of it is each post's tags and details: no image or video
is fetched here.
"""

from __future__ import annotations

from .client import ApiClient
from .fetch import FetchReport, fetch, fetch_async, sync, sync_async
from .search import SearchPlan, page_filter, translate
from .site_exports import (
    ExportDownload,
    ExportListing,
    ExportPlan,
    download_exports,
    download_exports_async,
    list_exports,
    list_exports_async,
    plan_exports,
    plan_exports_async,
)
from .update import UpdateReport, UpdateWay, download_database, update_database, update_way

__all__ = [
    "ApiClient",
    "ExportDownload",
    "ExportListing",
    "ExportPlan",
    "FetchReport",
    "SearchPlan",
    "UpdateReport",
    "UpdateWay",
    "download_database",
    "download_exports",
    "download_exports_async",
    "fetch",
    "fetch_async",
    "list_exports",
    "list_exports_async",
    "page_filter",
    "plan_exports",
    "plan_exports_async",
    "sync",
    "sync_async",
    "translate",
    "update_database",
    "update_way",
]
