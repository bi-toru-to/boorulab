"""Saving from a workspace: downloads, thumbnails, tag files, resizing, collection runs and what
they recorded.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Literal, Mapping
import polars as pl
from ..collect import PostSet
from ..errors import UsageError
from ..options import DownloadOptions
from ..i18n import msg
from ..thumbnail_cache import DEFAULT_LIMIT
from ._host import WorkspaceHost

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..catalog import Translation
    from ..events import Cancellation
    from ..events import Reporter
    from ..sites.base import Site
    from ..download.report import DownloadReport
    from ..history import History
    from ..images import ResizeReport
    from ..options.profile import Profile
    from ..options.stage_options import ImagePolicy
    from . import Workspace
    from ..options import QueryBase
    from ..runner.plan import RunPlan
    from ..runner.report import RunReport
    from ..tag_writer import TagFileReport
    from ..options import TagFileOptions
    from ..tagfiles import TagPipeline


def thumbnail_options(
    site: Site, options: DownloadOptions | None = None, *, variant: str | None = None
) -> DownloadOptions:
    """The download options a thumbnail fetch of ``site``'s posts uses: ``options``'
    tuning, with the site's thumbnail variant, files named ``<md5[:2]>/<md5>``, and no
    fallback to source links -- those lead to originals. ``variant`` names another of
    the site's variants, cached the same way (a sample, the original)."""
    from ..errors import ConfigError
    from ..options import CdnLayout

    if variant is not None:
        site.url_rule(variant, field_path=("variant",))
    variant = variant or site.cdn.thumbnail
    if variant is None:
        raise ConfigError(
            msg("{name} declares no thumbnail variant (cdn.thumbnail)", name=site.name),
            field_path=("cdn", "thumbnail"),
        )
    base = options or DownloadOptions(concurrency=16)
    return base.model_copy(
        update={
            "cdn": CdnLayout(variant=variant, base_url=base.cdn.base_url),
            "filename": "{md5}",
            "subdir": "{md5|slice:0:2}",
            "on_collision": "suffix",
            "try_alt_sources": False,
            "skip_existing": True,
            "split_large_files": 1,
        }
    )


def _profile(value: Any) -> Profile:
    """A Profile, or the path of one saved as JSON."""
    from ..options import Profile

    if isinstance(value, Profile):
        return value
    if isinstance(value, (str, Path)):
        return Profile.load(value)
    raise UsageError(f"expected a Profile or the path of one, not {type(value).__name__}")


class Saving(WorkspaceHost):
    """Saving from a workspace. A mixin of :class:`~boorulab.workspace.Workspace`."""

    def download(
        self,
        posts: PostSet | pl.DataFrame,
        dest: str | Path,
        *,
        options: DownloadOptions | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
        extra: Mapping[str, Any] | None = None,
        paths: pl.DataFrame | None = None,
        replaceable: Iterable[int] | bool = (),
    ) -> DownloadReport:
        """Fetch the files for ``posts`` into ``dest``. ``paths`` (``id``, ``path``)
        name those posts' files where they were worked out elsewhere. ``replaceable``
        says whose file of the wrong size may be fetched again (see
        :func:`~boorulab.download.download_async`).

        For example::

            posts = ws.collect(query)
            report = ws.download(posts, "saved/forest")
            print(report.describe())

        The downloader needs nothing from the workspace, so it can also be called on
        its own, as ``boorulab.download.download(posts, dest)``. This method exists
        because ``ws.download(...)`` is the first place to look for it.

        ``options`` is a :class:`DownloadOptions`, and the defaults are used without
        one. ``extra`` adds attributes that a file name template can use, for this
        call.
        """
        from ..download import download as _download

        return _download(
            posts,
            dest,
            options=options,
            reporter=reporter,
            cancel=cancel,
            vocab=self.vocab,
            extra=extra,
            paths=paths,
            replaceable=replaceable,
            tables=self._workspace.tables,
        )

    async def download_async(
        self,
        posts: PostSet | pl.DataFrame,
        dest: str | Path,
        *,
        options: DownloadOptions | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> DownloadReport:
        """Fetch the files for ``posts`` into ``dest``, as :meth:`download` does, from
        code that is already running in an event loop.

        ``options`` and ``extra`` are as :meth:`download` takes them.
        """
        from ..download import download_async as _download_async

        return await _download_async(
            posts,
            dest,
            options=options,
            reporter=reporter,
            cancel=cancel,
            vocab=self.vocab,
            extra=extra,
            tables=self._workspace.tables,
        )

    def plan_download(
        self,
        posts: PostSet | pl.DataFrame,
        dest: str | Path,
        options: DownloadOptions | None = None,
        *,
        extra: Mapping[str, Any] | None = None,
        paths: pl.DataFrame | None = None,
    ) -> pl.DataFrame:
        """What a download would fetch and where it would write, without doing it.

        ``options``, ``extra`` and ``paths`` are as :meth:`download` takes them.
        """
        from ..download import plan_downloads

        return plan_downloads(
            posts, dest, options, vocab=self.vocab, extra=extra, pools=self.pools, paths=paths
        )

    def thumbnail_dir(self) -> Path:
        """Where :meth:`fetch_thumbnails` keeps this site's thumbnails by default."""
        return self.paths.thumbnails(self.site.name)

    def thumbnail_options(self, options: DownloadOptions | None = None) -> DownloadOptions:
        """The download options a thumbnail fetch uses: see :func:`thumbnail_options`.

        ``options`` gives the settings to start from, such as how many files are
        fetched at once.
        """
        return thumbnail_options(self.site, options)

    def fetch_thumbnails(
        self,
        posts: PostSet | pl.DataFrame,
        dest: str | Path | None = None,
        *,
        options: DownloadOptions | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
        cache_limit: int = DEFAULT_LIMIT,
    ) -> DownloadReport:
        """Fetch each post's thumbnail, by default into the workspace's shared cache.

        This is the site's thumbnail variant (on e621, a WebP of about 15 KB). Each
        file is named by md5, so every selection, gallery and GUI shares one copy,
        and a file already there is never fetched again. A post with no thumbnail,
        such as a Flash post on e621, is reported ``missing``, and its source links
        are not tried. Returns the :class:`~boorulab.download.DownloadReport`.
        ``options`` sets how many are fetched at once and the user agent. The shared
        cache is kept within ``cache_limit`` bytes, and the thumbnails shown longest
        ago go first (:mod:`boorulab.thumbnail_cache`).

        With ``dest``, the thumbnails go into that folder and not the shared cache.
        """
        from ..thumbnail_cache import written

        self._require_loaded()
        target = Path(dest) if dest is not None else self.thumbnail_dir()
        # The cache is BooruLab's own folder: a damaged thumbnail there is fetched again.
        report = self.download(
            posts,
            target,
            options=self.thumbnail_options(options),
            reporter=reporter,
            cancel=cancel,
            replaceable=dest is None,
        )
        if dest is None:
            written(target, report.bytes_downloaded, cache_limit)
        return report

    def write_tag_files(
        self,
        posts: PostSet | pl.DataFrame,
        pipeline: TagPipeline | TagFileOptions | None = None,
        *,
        dest: str | Path | None = None,
        report: DownloadReport | None = None,
        options: DownloadOptions | None = None,
        extra: Mapping[str, Any] | None = None,
        missing: Literal["skip", "separate"] = "skip",
        named: bool = False,
        chunk: int = 20_000,
        newline: bool = False,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
    ) -> TagFileReport:
        """Write a tag file beside each post's file.

        ``ws.write_tag_files(posts, report=report)`` after a download names each tag
        file after the file that was saved. ``pipeline`` is a ``TagPipeline``, a
        ``TagFileOptions``, or ``None`` for the default. See
        :func:`boorulab.tag_writer.write_tag_files`.

        ``dest`` and ``options`` name the tag files by the file name template a
        download would use, whether or not anything was downloaded. ``extra`` adds
        attributes for that template. ``missing="separate"`` writes the tag files of
        posts whose file was never saved into ``tag_files_no_post``, and the default
        skips those posts. ``named=True`` takes the report's paths as the tag files'
        own, not their pictures'. The work is done ``chunk`` posts at a time, so
        memory follows the chunk. ``newline=True`` ends each file with a line break.
        """
        from ..events import NEVER_CANCELLED
        from ..tag_writer import write_tag_files

        self._require_loaded()
        return write_tag_files(
            posts,
            pipeline,
            dest=dest,
            report=report,
            options=options,
            vocab=self.vocab,
            extra=extra,
            missing=missing,
            named=named,
            chunk=chunk,
            newline=newline,
            reporter=reporter,
            cancel=cancel or NEVER_CANCELLED,
        )

    def resize(
        self,
        source: DownloadReport | str | os.PathLike[str] | list,
        policy: ImagePolicy | None = None,
        *,
        root: Path | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
    ) -> ResizeReport:
        """Resize and convert images. See :func:`boorulab.images.resize_images`.

        ``ws.resize(report, ImagePolicy(max_short_side=1024,
        output_dir="out/small"))`` after a download works on exactly the files that
        were saved. It needs no database, so it works on any folder too.

        ``source`` is a download's report, a folder, or a list of paths. ``policy``
        is an :class:`ImagePolicy`, and the defaults are used without one. With the
        policy's ``output_dir`` set, a list of paths keeps its layout relative to
        ``root``.
        """
        from ..events import NEVER_CANCELLED
        from ..images import resize_images

        return resize_images(
            source, policy, root=root, reporter=reporter, cancel=cancel or NEVER_CANCELLED
        )

    def run(
        self,
        profile: str | Path | Profile,
        *,
        only: Iterable[str] | None = None,
        reporter: Reporter | None = None,
        cancel: Cancellation | None = None,
        sites: Mapping[str, Workspace] | None = None,
        home: str | None = None,
        written: Mapping[str, QueryBase | Translation] | None = None,
    ) -> RunReport:
        """Take every batch of a profile through its stages. See :mod:`boorulab.runner`.

        For example::

            profile = Profile(name="forest", query={"require": "forest", "min_score": 50}, output_dir="saved")
            report = ws.run(profile)
            print(report.describe())

        ``profile`` is a :class:`~boorulab.options.Profile` or the path of one saved
        as JSON. ``only`` runs some batches, by name. Everything is checked before
        anything runs, and the result is a :class:`~boorulab.runner.RunReport`. It is
        safe to call from a worker thread, with a ``Cancellation`` to stop it from
        another thread. ``sites`` are the other databases, by name, that a batch can
        search with this one, and ``home`` is this one's name among them
        (:mod:`boorulab.runner.sites`).

        ``written`` gives, by database name, a query already read for that database.
        It is asked of that database as it is.
        """
        from ..runner import run_profile

        return run_profile(
            self._workspace,
            _profile(profile),
            only=only,
            reporter=reporter,
            cancel=cancel,
            sites=sites,
            home=home,
            written=written,
        )

    def plan(
        self,
        profile: str | Path | Profile,
        *,
        only: Iterable[str] | None = None,
        sites: Mapping[str, Workspace] | None = None,
        home: str | None = None,
        written: Mapping[str, QueryBase | Translation] | None = None,
    ) -> RunPlan:
        """What :meth:`run` would do, without doing it: the posts, bytes, folders and
        stages.

        For example::

            profile = Profile(name="forest", query={"require": "forest", "min_score": 50}, output_dir="saved")
            print(ws.plan(profile).posts)  # 7

        It checks the profile exactly as a run would, so a profile with a clean plan
        does not fail on its settings halfway through a run. It writes nothing.

        ``profile``, ``only``, ``sites``, ``home`` and ``written`` are as :meth:`run`
        takes them.
        """
        from ..runner import plan_profile

        return plan_profile(
            self._workspace, _profile(profile), only=only, sites=sites, home=home, written=written
        )

    def preview_batches(
        self,
        profile: Profile,
        *,
        only: Iterable[str] | None = None,
        n: int = 200,
        sites: Mapping[str, Workspace] | None = None,
        home: str | None = None,
        written: Mapping[str, QueryBase | Translation] | None = None,
    ) -> dict[str, PostSet]:
        """Each batch's first ``n`` posts as :meth:`run` would take them, by batch name.
        A plan's galleries show these. It reads no more than ``n`` posts a batch, and
        writes nothing.

        ``profile``, ``only``, ``sites``, ``home`` and ``written`` are as :meth:`run`
        takes them.
        """
        from ..runner import preview_batches

        return preview_batches(
            self._workspace,
            _profile(profile),
            only=only,
            n=n,
            sites=sites,
            home=home,
            written=written,
        )

    def history(self, name: str = "default") -> History:
        """The ledger named ``name``: the record of what this workspace has selected and
        saved.

        Making one touches nothing. The file appears on the first ``record``. Each
        name has its own ledger, so two recipes do not have to share a list of posts
        to skip.
        """
        from ..history import History

        return History(self.paths.history(name), name=name)

    def histories(self) -> list[str]:
        """The names of the ledgers that exist."""
        directory = self.paths.history_dir
        if not directory.exists():
            return []
        return sorted(p.stem for p in directory.glob("*.parquet"))
