"""Posts a live search has shown, kept a while so a page can open one or a node can
fetch its files without asking the site again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from . import ledgers as _ledgers  # noqa: E402,F401 -- registers its operations
from . import sources as _sources  # noqa: E402,F401
from . import tagging as _tagging  # noqa: E402,F401
from . import live as _live  # noqa: E402,F401
from . import multi as _multi  # noqa: E402,F401
from . import clients as _clients  # noqa: E402,F401
from ._host import ServiceHost

if TYPE_CHECKING:  # pragma: no cover - typing only
    import polars as pl

    from ..sites.base import Site


#: The prefix of a live source's name: ``live:e621`` searches e621 itself, through its
#: API, with no database.
LIVE = "live:"

#: Tag categories asked of one site, kept until there are this many.
CATEGORIES_KEPT = 200_000

#: Posts a live search showed, kept for their thumbnails and their full view.
LIVE_KEPT = 3000


class LivePosts(ServiceHost):
    """The live sources and the posts they have shown. A mixin of :class:`Service`."""

    def live_sources(self) -> list[dict[str, Any]]:
        """Every site that can be searched live, and whether a key for it is stored."""
        from ..credentials import find_credentials
        from ..sites import listed_sites

        return [
            {
                "name": f"{LIVE}{s.name}",
                "site": s.name,
                "title": s.title or s.name,
                "requires_auth": s.api.requires_auth,
                "has_key": find_credentials(s.name) is not None,
            }
            for s in listed_sites()
            if s.api is not None
        ]

    def remember_live(self, site: str, frame: pl.DataFrame, categories: dict) -> None:
        """Keep a live page's posts, one row each, for their thumbnails and full view."""
        with self._lock:
            for index in range(frame.height):
                row = frame.slice(index, 1)
                key = (site, int(row["id"][0]))
                self._live[key] = (row, categories)
                self._live.move_to_end(key)
            while len(self._live) > LIVE_KEPT:
                self._live.popitem(last=False)

    def live_categories(self, site: Site, names: list[str], known: dict) -> dict:
        """``known`` (tag name -> category code) with the categories of the rest of
        ``names``, asked of the site once each and kept: a site whose posts list their
        tags without categories says them on its tags route. A site that cannot be
        asked leaves them unknown -- the tags then read as general."""
        from ..api.live import tag_categories
        from ..errors import BooruLabError

        api = site.api
        if api is None or api.tags is None or api.posts.tags.path is None:
            return known
        with self._lock:
            kept = self._categories.setdefault(site.name, {})
            if len(kept) > CATEGORIES_KEPT:
                kept.clear()
            asked = [n for n in dict.fromkeys(names) if n not in known and n not in kept]
        if asked:
            try:
                found = tag_categories(site, asked)
            except (BooruLabError, OSError):
                found = None
            if found is not None:
                with self._lock:
                    # A name the site does not list is remembered too, as general.
                    kept.update({name: found.get(name, 0) for name in asked})
        with self._lock:
            return {**{n: kept[n] for n in names if n in kept}, **known}

    def live_post(self, site: str, post_id: int) -> tuple | None:
        """A post a live search showed: (one-row frame, tag categories), or None."""
        with self._lock:
            return self._live.get((site, post_id))

    def live_posts_by_md5(self, site: str, md5s: list) -> Any:
        import polars as pl

        wanted = set(md5s)
        with self._lock:
            rows = [
                row
                for (s, _), (row, _) in self._live.items()
                if s == site and row["md5"][0] in wanted
            ]
        return pl.concat(rows, how="diagonal_relaxed") if rows else None
