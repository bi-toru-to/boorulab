"""What a :class:`~boorulab.service.Service` gives the mixins it is made of.

``FileFolders``, ``LivePosts`` and ``Themes`` use the service's folders, lock and caches
and its methods. This class says so to a type checker; at run time it is empty.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    import threading
    from collections import OrderedDict
    from pathlib import Path

    from ..sites.base import Site
    from ..workspace import Workspace
    from .settings import SettingsStore


class ServiceHost:
    """The service's own state and methods, as its mixins see them."""

    __slots__ = ()

    if TYPE_CHECKING:  # pragma: no cover - typing only
        config_dir: Path
        settings: SettingsStore
        _lock: threading.Lock
        _live: OrderedDict[tuple[str, int], tuple[Any, dict]]
        _categories: dict[str, dict[str, int]]
        _extensions_of: dict[str, list[str]]

        def db_name(self, db: str | None) -> str: ...

        def workspace(self, db: str | None = None) -> Workspace: ...

        def site(self, db: str | None = None) -> Site: ...

        def live_posts_by_md5(self, site: str, md5s: list) -> Any: ...
