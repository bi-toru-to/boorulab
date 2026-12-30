"""Where the service keeps files a page or a node asks for: thumbnails and other
variants of posts, fetched once into a cache named by md5.
"""

from __future__ import annotations

from pathlib import Path
from . import ledgers as _ledgers  # noqa: E402,F401 -- registers its operations
from . import sources as _sources  # noqa: E402,F401
from . import tagging as _tagging  # noqa: E402,F401
from . import live as _live  # noqa: E402,F401
from . import multi as _multi  # noqa: E402,F401
from . import clients as _clients  # noqa: E402,F401

from .. import site_waits
from .liveposts import LIVE
from typing import TYPE_CHECKING, Any
from ._host import ServiceHost

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options import DownloadOptions
    from ..sites.base import Site
    from .site_only import SiteOnly


class FileFolders(ServiceHost):
    """Thumbnails and post files for pages and nodes. A mixin of :class:`Service`."""

    def thumbnail_folder(self, db: str | None) -> Path:
        """Where a database's (or live source's) thumbnails are kept once fetched."""
        if db and db.startswith(LIVE):
            return self.config_dir / "cache" / "thumbnails" / self.site(db).name
        return self.workspace(db).thumbnail_dir()

    def file_folder(self, db: str | None, variant: str) -> tuple[Path, Any]:
        """Where a database's (or live source's) files in ``variant`` are cached, and the
        download options that fetch them there: ``thumbnail`` is the site's thumbnail."""
        from ..options import DownloadOptions
        from ..paths import safe_name
        from ..workspace import thumbnail_options

        site = self.site(db)
        if variant in ("thumbnail", site.cdn.thumbnail):
            return self.thumbnail_folder(db), thumbnail_options(site)
        if db and db.startswith(LIVE):
            base = self.config_dir / "cache"
        else:
            base = self.workspace(db).paths.cache_dir
        # Originals are large: fewer at a time than thumbnails.
        return (
            base / safe_name(variant) / safe_name(site.name),
            thumbnail_options(site, DownloadOptions(concurrency=4), variant=variant),
        )

    def fetch_thumbnails(self, db: str, md5s: list[str]) -> None:
        """Fetch these posts' thumbnails into :meth:`thumbnail_folder`."""
        from ..options.query import query_model
        from ..registry import POST
        from ..thumbnail_cache import written
        from ..units import MB

        limit = self.settings.load().thumbnail_cache_mb * MB
        if db.startswith(LIVE):
            from ..download import download

            site = self.site(db)
            frame = self.live_posts_by_md5(site.name, md5s)
            if frame is not None:
                folder = self.thumbnail_folder(db)
                report = download(
                    frame,
                    folder,
                    options=_on_screen(site),
                    vocab=_site_only(site),
                    replaceable=True,  # the cache is BooruLab's own folder
                )
                written(folder, report.bytes_downloaded, limit)
            return
        ws = self.workspace(db)
        posts = ws.page(query_model(POST)(only_ids=tuple(md5s)), 0, len(md5s)).posts
        if posts.df.height:
            ws.fetch_thumbnails(posts, options=_on_screen(ws.site), cache_limit=limit)

    def extensions_of(self, db: str | None) -> list[str]:
        """The file extensions a database holds, for a type picker; counted once. For a
        live source, every one its site knows."""
        import polars as pl

        if db and db.startswith(LIVE):
            return sorted(self.site(db).media_by_ext)
        name = self.db_name(db)
        if name not in self._extensions_of:
            frame = (
                self.workspace(name)
                .scan()
                .select(pl.col("file_ext").drop_nulls().unique())
                .collect()
            )
            self._extensions_of[name] = sorted(frame["file_ext"].to_list())
        return self._extensions_of[name]


def _on_screen(site: Site) -> DownloadOptions:
    """How a page's thumbnails are fetched: a site that wants a long rest isn't waited for,
    and the thumbnails are asked for again when they are next shown."""
    from ..workspace import thumbnail_options

    return thumbnail_options(site).model_copy(update={"max_retry_after": site_waits.WHILE_WATCHED})


def _site_only(site: Site) -> SiteOnly:
    from .site_only import SiteOnly

    return SiteOnly(site)
