"""What a :class:`~boorulab.workspace.Workspace` gives the mixins it is made of.

``Querying``, ``Pools`` and ``Saving`` each use the workspace's paths, vocabulary, cache
and locks, and one another's methods. This class says so to a type checker; at run time
it is empty, and the workspace supplies everything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    import threading
    from collections import OrderedDict

    import polars as pl

    from ..cache import FilterCache
    from ..db.extra import ExtraTables
    from ..db.pools import PoolIndex
    from ..db.tags import TagVocab
    from ..options import QueryBase
    from ..paths import DbPaths
    from ..registry import FilterContext
    from ..sites.base import Site
    from . import Workspace


class WorkspaceHost:
    """The workspace's own state and methods, as its mixins see them."""

    __slots__ = ()

    @property
    def _workspace(self) -> Workspace:
        """This object as the :class:`Workspace` it is part of: every mixin is one."""
        return self  # type: ignore[return-value]

    if TYPE_CHECKING:  # pragma: no cover - typing only
        paths: DbPaths
        #: Set by ``load_db``; every method that reads it calls ``_require_loaded`` first.
        vocab: TagVocab
        cache: FilterCache
        _lock: threading.RLock
        _order_memo: OrderedDict[tuple, pl.DataFrame]
        _window_memo: OrderedDict[tuple, pl.DataFrame]
        _count_memo: OrderedDict[tuple, int]
        _memo_generation: int
        _bridge_memo: OrderedDict[tuple, pl.DataFrame]
        _pool_index: PoolIndex | None
        _extra_tables: ExtraTables | None

        @property
        def site(self) -> Site: ...

        @property
        def pools(self) -> PoolIndex: ...

        def _require_loaded(self) -> None: ...

        def site_post_total(self) -> int: ...

        def scan(self) -> pl.LazyFrame: ...

        def context(self, query: QueryBase | None = None) -> FilterContext: ...
