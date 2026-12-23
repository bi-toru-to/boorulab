"""BooruLab -- an imageboard's whole catalogue on your disk: query it, filter it, save
exactly what you want.

A database is built from a site's export files and holds each post's tags and details
as they were on the exports' date: no images or videos, which are downloaded only when
posts are saved. Where a site lists its exports, ``boorulab db download``
(:func:`download_database`) downloads them, and only when asked; otherwise put
``posts-*.csv.gz`` and ``tags-*.csv.gz`` in a workspace yourself. Build the parquet
once, then query it. A site with no exports -- or posts newer than the last one -- is
reached through its API instead: ``fetch("danbooru", "exports/forest",
query=Query(require="forest"))`` writes a BooruLab export, which builds into the same
kind of database (``boorulab.api``, ``boorulab.exchange``); the API key lives in the
system keychain or the environment, never in a file the library writes
(``boorulab.credentials``).

Every stage is an ordinary function that takes what it needs and returns a value, so
they compose in any order::

    from boorulab import Query

    q = Query(min_score=300, require="cat, solo", exclude="comic")
    q.explain()          # what it will do, in the order it will do it

A whole job -- several batches, each downloaded, tagged and resized -- is a
``Profile``, which is plain data a recipe, a GUI or ``boorulab run`` can execute::

    profile = Profile(name="nature", output_dir="downloads/nature",
                      query=Query(min_score=100, ratings={"safe"}),
                      batches={"forest": Query(require="forest"),
                               "sky": Query(require="sky", min_score=200)})
    ws.plan(profile)     # every batch counted and sized; nothing written
    ws.run(profile)      # every batch through download -> tag files -> resize

A selection can be looked at before it is downloaded: ``posts.thumbnail_urls()`` gives
each post's thumbnail as the site makes it, and ``write_gallery(posts, "forest.html")``
writes a page of them. A prompt is checked against the site's tags --
``check_prompt("blue sky, (forest:1.2)", ws.vocab)`` -- and a selection's tags become
prompts through ``TagPipeline.prompt()``; ``ws.associated_tags(query)`` lists what
typically goes with a character or theme.

Filters, stages, tag operations and attributes all come from registries:
``boorulab.registry.REGISTRY.for_entity("post")`` lists the filters, and ``Query``'s
fields are generated from that list, so adding a filter adds a keyword argument
automatically; ``register_stage`` adds a step any profile can name.

So do sites. The library reads a canonical schema (``boorulab.schema``), and a ``Site``
says how one booru's exports map onto it and supplies its words -- rating and category
names, which tags name an artist, its CDN layout. e621 is built in; another booru is a
profile registered with ``register_site``, not a library edit (see ``boorulab.sites``).
"""

from __future__ import annotations

import importlib
import logging
from typing import TYPE_CHECKING, Any

from . import _threads

# Before anything imports polars: the command line's --threads, and for the app, how
# soon polars' allocator gives memory back (see _threads).
if _threads.started_as_command():
    _threads.apply_thread_limit()
    _threads.apply_app_allocator()

from .registry import REGISTRY as _FILTERS  # noqa: E402 -- light: no polars


def _load_builtin_filters() -> None:
    importlib.import_module(".filters", __name__)


# The built-in filters register when their package is imported -- done the first time
# the registry is read, so neither ``import boorulab`` nor any module needs to.
_FILTERS.on_first_read(_load_builtin_filters)

#: Where each public name lives. ``import boorulab`` loads none of them: polars and the
#: rest arrive with the first name used, so ``boorulab --help`` and the light commands
#: start without them.
_WHERE = {
    "ApiError": ".errors",
    "AuthError": ".errors",
    "Batch": ".options",
    "BatchReporter": ".events",
    "BooruLabError": ".errors",
    "CacheStats": ".cache",
    "Cancellation": ".events",
    "Cancelled": ".errors",
    "CdnLayout": ".options",
    "CollectingReporter": ".events",
    "ConfigError": ".errors",
    "Credentials": ".credentials",
    "DANBOORU": ".sites",
    "DbNotFoundError": ".errors",
    "DbPaths": ".paths",
    "DownloadOptions": ".options",
    "DownloadReport": ".download",
    "E621": ".sites",
    "ExportPlan": ".api",
    "ExportReport": ".database_export",
    "FetchReport": ".api",
    "FieldSpec": ".registry",
    "FilterCache": ".cache",
    "FilterSpec": ".registry",
    "GELBOORU": ".sites",
    "GalleryReport": ".gallery",
    "History": ".history",
    "HistoryOptions": ".options",
    "ImagePolicy": ".options",
    "ItemFailed": ".events",
    "MalformedExportError": ".errors",
    "Manifest": ".exchange",
    "MemoryBudget": ".memory",
    "Note": ".events",
    "NullReporter": ".events",
    "POOL": ".registry",
    "POST": ".registry",
    "Page": ".collect",
    "PoolSet": ".collect",
    "PoolsNotBuiltError": ".errors",
    "PostSet": ".collect",
    "Profile": ".options",
    "Progress": ".events",
    "QueryBase": ".options",
    "REGISTRY": ".registry",
    "Reporter": ".events",
    "RunFailed": ".errors",
    "RunPlan": ".runner",
    "RunReport": ".runner",
    "SITES": ".sites",
    "STAGES": ".runner",
    "ScopedBlock": ".options",
    "SearchTooLongError": ".errors",
    "Site": ".sites",
    "Stage": ".events",
    "StageContext": ".runner",
    "StageFinished": ".events",
    "StageSpec": ".runner",
    "StageStarted": ".events",
    "TagFileOptions": ".options",
    "UnknownFilterError": ".errors",
    "UnknownTagError": ".errors",
    "Workspace": ".workspace",
    "__version__": "._version",
    "append_export": ".db.append",
    "build_from_export": ".db.from_export",
    "build_query_model": ".options",
    "check_prompt": ".prompts",
    "download": ".download",
    "download_async": ".download",
    "ensure_dirs": ".paths",
    "fetch": ".api",
    "format_prompt": ".prompts",
    "get_site": ".sites",
    "parse_prompt": ".prompts",
    "plan_downloads": ".download",
    "query_model": ".options",
    "read_manifest": ".exchange",
    "register_filter": ".registry",
    "register_site": ".sites",
    "register_stage": ".runner",
    "safe_name": ".paths",
    "stage": ".runner",
    "sync": ".api",
    "UpdateReport": ".api",
    "download_database": ".api",
    "plan_exports": ".api",
    "update_database": ".api",
    "write_database_export": ".database_export",
    "write_gallery": ".gallery",
}


def __getattr__(name: str) -> Any:
    if name in ("Query", "PoolQuery"):
        from .options import query_model
        from .registry import POOL, POST

        #: Filter criteria for posts (``Query``) or pools (``PoolQuery``): their fields
        #: are generated from the registry, the same class every time for one set of them.
        # Not kept in this module's globals: a filter registered later makes a class
        # with its field, and the name must then give that class.
        return query_model(POST if name == "Query" else POOL)
    if name in _WHERE:
        value = getattr(importlib.import_module(_WHERE[name], __name__), name)
    else:
        raise AttributeError(f"module 'boorulab' has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})


if TYPE_CHECKING:  # pragma: no cover - what a type checker and an editor see
    from .errors import (
        ApiError,
        AuthError,
        Cancelled,
        ConfigError,
        DbNotFoundError,
        BooruLabError,
        MalformedExportError,
        PoolsNotBuiltError,
        RunFailed,
        SearchTooLongError,
        UnknownFilterError,
        UnknownTagError,
    )
    from .events import (
        BatchReporter,
        Cancellation,
        CollectingReporter,
        ItemFailed,
        Note,
        NullReporter,
        Progress,
        Reporter,
        Stage,
        StageFinished,
        StageStarted,
    )
    from .options import (
        Batch,
        CdnLayout,
        DownloadOptions,
        HistoryOptions,
        ImagePolicy,
        Profile,
        QueryBase,
        ScopedBlock,
        TagFileOptions,
        build_query_model,
    )
    from .cache import CacheStats, FilterCache
    from .collect import Page, PoolSet, PostSet
    from .download import DownloadReport, download, download_async, plan_downloads
    from .gallery import GalleryReport, write_gallery
    from .history import History
    from .prompts import check_prompt, format_prompt, parse_prompt
    from .memory import MemoryBudget
    from .paths import DbPaths, ensure_dirs, safe_name
    from .registry import POOL, POST, REGISTRY, FieldSpec, FilterSpec, register_filter
    from .credentials import Credentials
    from .sites import DANBOORU, E621, GELBOORU, SITES, Site, get_site, register_site
    from .workspace import Workspace
    from .api.fetch import FetchReport, fetch, sync
    from .api.site_exports import ExportPlan, plan_exports
    from .api.update import UpdateReport, download_database, update_database
    from .db.append import append_export
    from .db.from_export import build_from_export
    from .exchange import Manifest, read_manifest
    from .database_export import ExportReport, write_database_export
    from .runner import STAGES, RunPlan, RunReport, StageContext, StageSpec, register_stage, stage
    from ._version import __version__

    Query: Any
    PoolQuery: Any

# A library configures no logging: the command line does (boorulab.cli_logs).
logging.getLogger("boorulab").addHandler(logging.NullHandler())

__all__ = [
    "Workspace",
    "Query",
    "PoolQuery",
    "QueryBase",
    "PostSet",
    "PoolSet",
    "Page",
    "FilterCache",
    "CacheStats",
    "MemoryBudget",
    "ScopedBlock",
    "CdnLayout",
    "DownloadOptions",
    "DownloadReport",
    "History",
    "download",
    "download_async",
    "plan_downloads",
    "check_prompt",
    "format_prompt",
    "parse_prompt",
    "GalleryReport",
    "write_gallery",
    "TagFileOptions",
    "ImagePolicy",
    "Profile",
    "Batch",
    "HistoryOptions",
    "RunReport",
    "RunPlan",
    "STAGES",
    "StageSpec",
    "StageContext",
    "register_stage",
    "stage",
    "Site",
    "SITES",
    "E621",
    "DANBOORU",
    "GELBOORU",
    "get_site",
    "register_site",
    "Credentials",
    "FetchReport",
    "fetch",
    "sync",
    "ExportPlan",
    "UpdateReport",
    "plan_exports",
    "download_database",
    "update_database",
    "ExportReport",
    "Manifest",
    "read_manifest",
    "write_database_export",
    "build_from_export",
    "append_export",
    "build_query_model",
    "REGISTRY",
    "FilterSpec",
    "FieldSpec",
    "register_filter",
    "POST",
    "POOL",
    "Reporter",
    "BatchReporter",
    "NullReporter",
    "CollectingReporter",
    "Cancellation",
    "Stage",
    "StageStarted",
    "Progress",
    "ItemFailed",
    "StageFinished",
    "Note",
    "DbPaths",
    "ensure_dirs",
    "safe_name",
    "BooruLabError",
    "ConfigError",
    "UnknownTagError",
    "UnknownFilterError",
    "DbNotFoundError",
    "PoolsNotBuiltError",
    "MalformedExportError",
    "RunFailed",
    "Cancelled",
    "ApiError",
    "AuthError",
    "SearchTooLongError",
    "__version__",
]
