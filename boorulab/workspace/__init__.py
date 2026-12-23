"""The Workspace: one handle for a built database.

Everything mutable lives here -- the loaded vocabulary, the filter cache, the paths --
rather than in module globals. That is what makes the library importable and usable
more than once in a process: no state sits in globals.

It also means a future UI can hold several workspaces, or drop one and its caches, by
letting go of the object.

Its methods come by concern from :mod:`.querying`, :mod:`.pools` and :mod:`.saving`;
this module holds the loading, the caches and what describes the database.
"""

from __future__ import annotations

import logging

import threading
from collections import OrderedDict
from pathlib import Path

import polars as pl

from ..cache import CacheStats, FilterCache
from ..errors import DbNotFoundError, NewerFormatError
from ..memory import MemoryBudget
from ..paths import DbPaths
from .pools import Pools
from .querying import Querying
from .saving import Saving, thumbnail_options  # noqa: F401
from typing import TYPE_CHECKING, Any
from ..i18n import msg

log = logging.getLogger(__name__)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..db.extra import ExtraTables
    from ..db.pools import PoolIndex
    from ..db.resolve import DbStatus


class Workspace(Querying, Pools, Saving):
    """A built database, ready to query.

    For example::

        ws = Workspace("my_workspace").load_db()
        print(ws.total_posts())  # 12

    Making a Workspace touches nothing, so a UI can make one for a path the user is
    still typing. ``load_db`` then reads the database.

    A workspace holds ``paths`` (a ``DbPaths``: where its files are), ``cache`` (the
    ``FilterCache`` of filtered posts) and, once ``load_db`` has run, ``vocab`` (the
    site's tags, which ``check_prompt`` takes).
    """

    def __init__(
        self,
        root: str | Path,
        *,
        cache_budget: str | int | MemoryBudget | None = "15%",
        site: Site | None = None,
    ) -> None:
        self.paths = DbPaths.of(root)
        # Set by load_db; every reader calls _require_loaded first (WorkspaceHost).
        self.vocab = None  # type: ignore[assignment]
        # The site asked for, if any; load_db settles it against what the database
        # records. Until then `site` answers with the best guess, so a UI can show a
        # site's ratings for a workspace not loaded yet.
        self._site_wanted = site
        self._site: Site | None = None
        self._blank: dict[str, tuple[str, ...]] | None = None
        #: What is worth saying about the site, e.g. a database that predates sites.
        self.site_notes: list[str] = []
        # Built on first use: a workspace that never asks about pools reads nothing.
        self._pool_index: PoolIndex | None = None
        self._extra_tables: ExtraTables | None = None
        self._total_posts: int | None = None
        # Ordered ids of recently paged queries, by the query's identity (page()).
        self._order_memo: OrderedDict[tuple, pl.DataFrame] = OrderedDict()
        self._window_memo: OrderedDict[tuple, pl.DataFrame] = OrderedDict()
        # Match counts of recently counted queries, by the query's identity (count()).
        self._count_memo: OrderedDict[tuple, int] = OrderedDict()
        # Bumped whenever the memos are cleared, so a count begun before is not kept.
        self._memo_generation = 0
        # Per-pool match counts for a bridge's inner query, by the query's identity.
        self._bridge_memo: OrderedDict[tuple, pl.DataFrame] = OrderedDict()
        # The last several-site match this database came first in (Catalog.assign): the
        # Save dialog plans on every edit, and most edits don't change which posts.
        self._assign_memo: OrderedDict[tuple, Any] = OrderedDict()
        # Which pictures a search selects here, as other sites' pages asked
        # (catalog_pages._copies): a scroll asks about each picture once.
        self._copies_memo: OrderedDict[tuple, Any] = OrderedDict()
        # Guards the lazily-built pool index and the bridge memo, so a run on a worker
        # thread and a query on the UI thread cannot build or evict them twice at once.
        self._lock = threading.RLock()
        budget = (
            cache_budget
            if isinstance(cache_budget, MemoryBudget)
            else MemoryBudget.parse(cache_budget)
        )
        self.cache = FilterCache(max_bytes=budget.resolve())
        self._loaded = False

    def __repr__(self) -> str:
        state = "loaded" if self._loaded else "not loaded"
        return f"<Workspace {self.paths.root} ({state})>"

    # -- lifecycle ----------------------------------------------------------------

    def load_db(self) -> Workspace:
        """Load the tag vocabulary and check that the posts table is there.

        The posts table itself is not read into memory. It is scanned as each query
        needs it, so polars can skip whole files by their score range. That keeps
        ``count`` fast on a 6-million-row table.

        When the database has not been built, a :class:`DbNotFoundError` says so.
        """
        from ..db.replacing import recover
        from ..db.tags import TagVocab

        # A build that was stopped halfway is undone first, so its partial tables are
        # never read as the database.
        recover(self.paths)
        if not self.paths.tags.exists():
            raise DbNotFoundError(
                msg("{tags} is missing; run 'boorulab db build' first", tags=self.paths.tags),
                root=str(self.paths.root),
                patterns=("tags.parquet",),
            )
        if not any(self.paths.posts.glob("*.parquet")):
            raise DbNotFoundError(
                msg(
                    "no post parts under {posts}; run 'boorulab db build' first",
                    posts=self.paths.posts,
                ),
                root=str(self.paths.root),
                patterns=("posts/*.parquet",),
            )
        self._site, self.site_notes, self._blank = self._settle_site()
        self.vocab = TagVocab.load(self.paths.tags, site=self._site, aliases=self.paths.tag_aliases)
        # Extra tables reach whatever is handed the vocabulary: a tag step, a template.
        self._extra_tables = None  # read as the site now settled
        self.vocab.tables = self.tables
        self._total_posts = None
        with self._lock:
            self._order_memo.clear()
            self._window_memo.clear()
            self._count_memo.clear()
            self._assign_memo.clear()
            self._copies_memo.clear()
            self._memo_generation += 1
        self._loaded = True
        return self

    # -- the site -----------------------------------------------------------------

    @property
    def site(self) -> Site:
        """The :class:`~boorulab.sites.Site` this database was built from.

        Everything that depends on the booru is asked of it: rating and category
        names, tag attributes and the CDN. The build records the site. A database
        built before sites were recorded came from e621, and is read as e621.
        """
        if self._site is not None:
            return self._site
        from ..sites import get_site

        return get_site(self._site_wanted)

    def _settle_site(self) -> tuple[Site, list[str], dict[str, tuple[str, ...]]]:
        """``(site, notes, blank columns)``: the recorded site, checked against the
        one asked for."""
        from ..db.common import BuildReport
        from ..errors import ConfigError
        from ..sites import SITES, UNRECORDED_SITE, get_site

        recorded = BuildReport()
        if self.paths.meta.exists():
            try:
                recorded = BuildReport.load(self.paths.meta)
            except NewerFormatError:
                raise  # built by a newer BooruLab: not one to open
            except (ValueError, TypeError):  # an unreadable record of the build: none
                pass
        wanted = get_site(self._site_wanted) if self._site_wanted is not None else None
        notes: list[str] = []
        name = recorded.site
        if not name:
            name = UNRECORDED_SITE
            notes.append(
                f"this database records no site (built before sites were "
                f"recorded); reading it as {UNRECORDED_SITE}"
            )
        if wanted is not None:
            if wanted.name != name:
                raise ConfigError(
                    msg(
                        "this database was built as {name!r}, not {name2!r}; rebuild it with 'boorulab db build --site {name2}', or open it without site=",
                        name=name,
                        name2=wanted.name,
                    ),
                    field_path=("site",),
                    input_value=wanted.name,
                )
            site = wanted
        elif name in SITES:
            site = SITES.lookup(name)
        else:
            raise ConfigError(
                msg(
                    "this database was built as {name!r}, which is not registered in this process; import the module that registers it, or pass Workspace(root, site=...)",
                    name=name,
                ),
                field_path=("site",),
                input_value=name,
            )
        if recorded.site_fingerprint and recorded.site_fingerprint != site.fingerprint():
            notes.append(
                f"the {site.name} profile has changed since this database was "
                "built; rebuild if the change affects how exports are read"
            )
        blank = {}
        for table in ("posts", "tags", "pools", "tag_aliases"):
            declared = site.absent(table) if site.table_spec(table) else ()
            recorded_blank = tuple(recorded.blank_columns.get(table, ()))
            blank[table] = tuple(dict.fromkeys(recorded_blank + declared))
        return site, notes, blank

    def blank_columns(self, table: str = "posts") -> tuple[str, ...]:
        """Optional columns that hold no values in this database. Either the site does
        not supply them, or its export lacked them when the database was built.

        ``table`` names the table, and is the posts table by default.
        """
        if self._blank is None:
            return self.site.absent(table)
        return self._blank.get(table, ())

    def _require_loaded(self) -> None:
        if not self._loaded:
            raise DbNotFoundError(
                msg("workspace is not loaded; call load_db() first"),
                root=str(self.paths.root),
            )

    # -- querying -----------------------------------------------------------------

    def total_posts(self) -> int:
        """How many posts the database holds. It is counted once, from what the Parquet
        files record about themselves."""
        if self._total_posts is None:
            self._total_posts = int(self.scan().select(pl.len()).collect().item())
        return self._total_posts

    def _build_notes(self) -> dict:
        from ..db.common import BuildReport

        if not self.paths.meta.exists():
            return {}
        try:
            return BuildReport.load(self.paths.meta).notes
        except (ValueError, TypeError) as error:  # the notes only add detail
            log.warning("the build record %s could not be read: %s", self.paths.meta, error)
            return {}

    def site_post_total(self) -> int:
        """How many posts the site has: the total its tag counts are out of.

        A database built from the site's exports holds every post, so this is
        :meth:`total_posts`. A database built from an API fetch holds part of the
        site, with tag counts for the whole site. The fetch recorded the site's
        total, and a ranking of related tags must compare against that total.
        """
        recorded = self._build_notes().get("site posts")
        return int(recorded) if recorded else self.total_posts()

    def site_posts_estimated(self) -> bool:
        """Whether :meth:`site_post_total` is an estimate. e621 gives no exact count."""
        return bool(self._build_notes().get("site posts estimated"))

    # -- introspection ------------------------------------------------------------

    @property
    def cache_stats(self) -> CacheStats:
        """What the cache of filtered posts has done: its lookups, its hits and the
        filter steps it reused."""
        return self.cache.stats

    def clear_caches(self) -> None:
        """Let go of everything kept for speed: filtered posts, bridge counts, page
        orders, counts and the pool index. Results stay correct, and the next queries
        start from nothing. It is for a UI switching jobs, or a machine that needs
        the memory back."""
        self.cache.clear()
        with self._lock:
            self._bridge_memo.clear()
            self._order_memo.clear()
            self._window_memo.clear()
            self._count_memo.clear()
            self._assign_memo.clear()
            self._copies_memo.clear()
            self._memo_generation += 1
            self._pool_index = None
            self._extra_tables = None
        if self.vocab is not None:
            self.vocab.tables = self.tables

    @property
    def tables(self) -> ExtraTables:
        """The database's extra tables, for an extension (:mod:`boorulab.db.extra`).
        They are exports the library has no use for itself, such as tag implications."""
        from ..db.extra import ExtraTables

        with self._lock:
            if self._extra_tables is None:
                self._extra_tables = ExtraTables(self.paths, self._site)
            return self._extra_tables

    def table(self, name: str) -> pl.DataFrame:
        """One extra table, such as ``ws.table("tag_implications")``. When the database
        has no such table, a ConfigError says which export to download."""
        return self.tables.get(name)

    def db_status(self) -> DbStatus:
        """Which exports and built tables this workspace has, and whether it is ready
        to query: what ``boorulab db status`` prints, as data."""
        from ..db import db_status

        return db_status(self.paths.root)
