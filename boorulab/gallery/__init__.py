"""Galleries: a selection as one HTML page of thumbnails, to look at before downloading.

A count says how many posts a query takes; a gallery shows which. Each post is a frame
on a contact sheet -- its thumbnail as the site makes it, its place in the selection's
order, its id, rating, score and file type -- linked to its page on the site. Hovering
shows its tags as a tag file would write them.

The page has no scripts, and by default no network either: the thumbnails are fetched
through the workspace's shared thumbnail cache and copied beside the page, into
``<name>_files/``, so it opens from disk, in any browser, offline, and still works when
the folder is copied somewhere else.

``thumbnails="remote"`` links each thumbnail to the site's CDN instead, for a page that
is *served* -- by the GUI, say. Whether a CDN lets another site's page show its files is
site data (:attr:`boorulab.sites.Cdn.embedding`): e621's refuses an embedded image sent
with no referrer, so for it each image sends its page's origin -- ``scheme://host:port``,
never the path. A page opened from disk sends no referrer at all, which is why local
copies are the default.

Every value written into the page is escaped, and only ``http(s)`` URLs or the page's own
relative files become links or image sources: a post's data cannot inject markup.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Literal, Mapping, Sequence
from urllib.parse import quote

import polars as pl

from ..errors import ConfigError, UsageError
from ..paths import atomic_write, ensure_dirs
from .html import (
    _attr,
    _count_text,
    _footer,
    _image_source,
    _lede,
    _page,
    _referrer_attr,
    _text,
    _tile,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PostSet
    from ..download import DownloadReport
    from ..events import Cancellation
    from ..events import Reporter
    from ..sites.base import Site
    from ..workspace import Workspace
    from ..options.profile import Profile
    from ..options.stage_options import DownloadOptions
    from ..runner.plan import RunPlan
    from ..tagfiles.pipeline import TagPipeline

#: Posts a gallery shows when nothing says otherwise: about 3 MB of thumbnails.
DEFAULT_LIMIT = 200

#: Tiles on an index page's strip for each gallery it lists.
_COVERS = 6

#: Where a gallery's thumbnails come from: copies beside the page, or the site's CDN.
Thumbnails = Literal["local", "remote"]

#: The referrer each remote image sends, by the site's ``Cdn.embedding``.
_REFERRER = {"open": "no-referrer", "referrer": "origin"}


def referrer_policy(site: Site, thumbnails: str) -> str:
    """The ``referrerpolicy`` a gallery's images carry; empty for local copies.

    Raises for remote thumbnails from a CDN that refuses every embedding page.
    """
    if thumbnails == "local":
        return ""
    if thumbnails != "remote":
        raise ConfigError(
            msg(
                "thumbnails must be 'local' or 'remote', not {thumbnails!r}", thumbnails=thumbnails
            ),
            field_path=("thumbnails",),
            input_value=thumbnails,
        )
    policy = _REFERRER.get(site.cdn.embedding)
    if policy is None:
        raise ConfigError(
            msg(
                "{name}'s CDN does not let other pages show its files (cdn.embedding='never'); use thumbnails='local'",
                name=site.name,
            ),
            field_path=("thumbnails",),
            input_value=thumbnails,
        )
    return policy


# ------------------------------------------------------------------------- data


def gallery_rows(posts: PostSet | pl.DataFrame, *, captions: Any = None) -> pl.DataFrame:
    """What each tile shows, one row per post, in the selection's order.

    ``id``, ``rating`` (the site's word for it), ``score``, ``media``, ``ext``,
    ``width``, ``height``, ``thumbnail`` and ``page`` (URLs, null where the site has
    none) and ``caption``: the tags as ``captions`` -- a
    :class:`~boorulab.tagfiles.TagPipeline` -- writes them; the default tag file's when
    the posts have a workspace, and ``captions=False`` for none. Plain data, so a GUI's
    grid reads the same rows the HTML page is written from.
    """
    from ..collect import PostSet
    from ..sites import site_of

    if not isinstance(posts, PostSet):
        posts = PostSet(df=posts)
    frame = posts.df
    site = site_of(posts.workspace)

    def column(name: str, dtype: pl.DataType | type[pl.DataType]) -> pl.Expr:
        if name in frame.columns:
            return pl.col(name).cast(dtype)
        return pl.lit(None, dtype=dtype)

    rows = frame.select(
        pl.col("id").cast(pl.Int64),
        column("rating", pl.String).replace(site.rating_names()).alias("rating"),
        column("score", pl.Int64).alias("score"),
        (
            column("media_type", pl.String) if "media_type" in frame.columns else site.media_expr()
        ).alias("media"),
        column("file_ext", pl.String).alias("ext"),
        column("image_width", pl.Int64).alias("width"),
        column("image_height", pl.Int64).alias("height"),
    ).with_columns(
        posts.thumbnail_urls().alias("thumbnail"),
        posts.page_urls().alias("page"),
    )
    return rows.with_columns(_captions(posts, captions, rows.height))


def _captions(posts: PostSet, captions: Any, height: int) -> pl.Series:
    vocab = getattr(posts.workspace, "vocab", None)
    if captions is False or vocab is None or height == 0 or "tags" not in posts.df.columns:
        return pl.Series("caption", [None] * height, dtype=pl.String)
    from ..tagfiles import TagPipeline

    pipeline = captions if captions is not None else TagPipeline.default()
    lines = pipeline.lines(posts)
    order = posts.df.select(pl.col("id").cast(pl.Int64)).with_row_index("_row")
    joined = order.join(
        lines.select(pl.col("id").cast(pl.Int64), "line"), on="id", how="left"
    ).sort("_row")
    return joined["line"].alias("caption")


# ----------------------------------------------------------------------- report


@dataclass
class GalleryReport:
    """One gallery that was written: where, how many posts it shows, and of how many."""

    path: Path
    title: str
    shown: int
    total: int
    #: Tiles with a picture; the rest show why they have none.
    pictured: int
    thumbnails: str = "local"
    #: The thumbnail fetch, for local copies.
    download: DownloadReport | None = None
    #: The first few image sources as the page uses them, for an index page's strip.
    covers: list[str] = field(default_factory=list)
    #: The referrer policy the page's images carry; empty for local copies.
    referrer: str = ""

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data, for JSON."""
        return {
            "path": str(self.path),
            "title": self.title,
            "shown": self.shown,
            "total": self.total,
            "pictured": self.pictured,
            "thumbnails": self.thumbnails,
            "download": None if self.download is None else self.download.as_dict(),
        }

    def describe(self) -> str:
        """One line for a person: the page's path, how many posts it shows and of how
        many, and how many have no thumbnail."""
        text = f"{self.path}: {self.shown:,} of {self.total:,} posts"
        missing = self.shown - self.pictured
        if missing:
            text += f", {missing:,} without a thumbnail"
        if self.download is not None:
            text += f"; thumbnails: {self.download.describe()}"
        return text


# ------------------------------------------------------------------------ write


def write_gallery(
    posts: PostSet | pl.DataFrame,
    path: str | os.PathLike[str],
    *,
    title: str | None = None,
    total: int | None = None,
    criteria: Sequence[str] = (),
    notes: Sequence[str] = (),
    captions: Any = None,
    thumbnails: Thumbnails = "local",
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> GalleryReport:
    """Write ``posts`` as a page of thumbnails at ``path``.

    For example::

        report = write_gallery(posts, "gallery.html", thumbnails="remote")
        print(report.pictured)  # 3

    ``total`` is how many posts the selection has when ``posts`` is only its first
    few, so the page can say "the first 200 of 4,120". ``criteria`` are lines that
    say what selected the posts, and ``notes`` are any other lines. Local thumbnails,
    the default, need a workspace. They are fetched into its cache (``options`` sets
    how) and copied to ``<name>_files/`` beside the page. ``thumbnails="remote"`` is
    for a page that a server serves.

    ``title`` is the page's heading, and the file's name is used without one.
    ``captions`` is a :class:`~boorulab.tagfiles.TagPipeline` that writes each tile's
    tags, or ``False`` for no captions. Without it, the default tag file's pipeline
    writes them.

    Local thumbnails for posts that have no workspace raise a ConfigError.
    """
    from ..collect import PostSet
    from ..sites import site_of

    if not isinstance(posts, PostSet):
        posts = PostSet(df=posts)
    target = Path(path)
    site = site_of(posts.workspace)
    referrer = referrer_policy(site, thumbnails)  # checked before anything is fetched
    if thumbnails == "local" and posts.workspace is None:
        raise ConfigError(
            msg(
                "local thumbnails are fetched through a workspace, and these posts have none; collect them from one, or use thumbnails='remote' for a served page"
            ),
            field_path=("thumbnails",),
            input_value=thumbnails,
        )
    rows = gallery_rows(posts, captions=captions)

    local: dict[int, str] | None = None
    fetched = None
    if thumbnails == "local":
        local = {}
        if site.cdn.thumbnail is not None and rows.height:
            if posts.workspace is None:
                raise UsageError("thumbnails='local' needs posts from a workspace, to fetch them")
            fetched = posts.workspace.fetch_thumbnails(
                posts, options=options, reporter=reporter, cancel=cancel
            )
            local = _store_beside(fetched, target)

    tiles: list[Any] = []
    covers: list[Any] = []
    pictured = 0
    for index, row in enumerate(rows.iter_rows(named=True), start=1):
        src, why = _image_source(row, local, site)
        if src is not None:
            pictured += 1
            if len(covers) < _COVERS:
                covers.append(src)
        tiles.append(_tile(index, row, src, why, referrer))

    heading = title if title is not None else target.stem
    shown = rows.height
    whole = shown if total is None else max(total, shown)
    page = _page(
        title=heading,
        lede=_lede(shown, whole),
        criteria=criteria,
        notes=notes,
        body=('<ol class="sheet">' + "".join(tiles) + "</ol>")
        if tiles
        else '<p class="empty">No posts match, so there is nothing to show. Loosen the '
        "criteria above and write the page again.</p>",
        footer=_footer(site, thumbnails, target),
    )
    with atomic_write(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(page)
    return GalleryReport(
        path=target,
        title=heading,
        shown=shown,
        total=whole,
        pictured=pictured,
        thumbnails=thumbnails,
        download=fetched,
        covers=covers,
        referrer=referrer,
    )


def write_gallery_index(
    galleries: Sequence[GalleryReport],
    path: str | os.PathLike[str],
    *,
    title: str,
    lede: str = "",
    notes: Sequence[str] = (),
    labels: Mapping[str, str] | None = None,
) -> Path:
    """A page listing several galleries, each with a strip of its first thumbnails.

    The galleries must sit in the index's directory: their links and strips are
    relative to it. ``labels`` adds a line under a gallery, by its title -- the folder
    a batch would download into, say.
    """
    target = Path(path)
    entries = []
    for report in galleries:
        href = quote(report.path.name)
        strip = "".join(
            f'<li><img src="{_attr(src)}" alt="" loading="lazy" decoding="async"'
            f"{_referrer_attr(report.referrer)}></li>"
            for src in report.covers
        )
        label = (labels or {}).get(report.title, "")
        entries.append(
            '<li class="entry">'
            f'<a class="entry-link" href="{_attr(href)}">'
            f'<span class="entry-name">{_text(report.title)}</span>'
            f'<span class="entry-count">{_count_text(report.shown, report.total)}</span>'
            "</a>"
            + (f'<p class="entry-label">{_text(label)}</p>' if label else "")
            + (f'<ul class="strip" aria-hidden="true">{strip}</ul>' if strip else "")
            + "</li>"
        )
    page = _page(
        title=title,
        lede=lede,
        criteria=(),
        notes=notes,
        body=f'<ol class="index">{"".join(entries)}</ol>',
        footer="",
    )
    with atomic_write(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(page)
    return target


@dataclass
class GallerySet:
    """A profile's galleries: one page per batch, and the index linking them."""

    index: Path
    galleries: list[GalleryReport]

    def as_dict(self) -> dict[str, Any]:
        return {"index": str(self.index), "galleries": [g.as_dict() for g in self.galleries]}

    def describe(self) -> str:
        lines = [f"galleries: open {self.index}"]
        lines += [f"  {g.describe()}" for g in self.galleries]
        return "\n".join(lines)


def write_profile_galleries(
    workspace: Workspace,
    profile: Profile,
    directory: str | os.PathLike[str],
    *,
    only: Iterable[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    thumbnails: Thumbnails = "local",
    plan: RunPlan | None = None,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
) -> GallerySet:
    """A gallery of each batch's first ``limit`` posts, and ``index.html`` listing them.

    Each batch is checked as a run would check it, and its posts are the ones its run
    would take, in its order (:meth:`~boorulab.workspace.Workspace.preview_batches`), so
    memory stays bounded by ``limit`` whatever a batch's size. ``plan`` is the
    :class:`~boorulab.runner.RunPlan` if the caller has one: it supplies each batch's
    full count, which is computed otherwise. ``sites`` and ``home`` are for batches
    that search several sites (:meth:`~boorulab.workspace.Workspace.run`).
    """
    from ..paths import safe_name

    referrer_policy(workspace.site, thumbnails)  # refuse before planning or fetching
    plan = plan or workspace.plan(profile, only=only, sites=sites, home=home)
    counts = {batch.name: batch for batch in plan.batches}
    folder = Path(directory)
    previews = workspace.preview_batches(profile, only=only, n=limit, sites=sites, home=home)
    caption = _profile_captions(profile)
    taken = {"index"}
    reports = []
    labels = {}
    for name, posts in previews.items():
        stem = safe_name(name)
        while stem.lower() in taken:
            stem += "_"
        taken.add(stem.lower())
        batch = counts.get(name)
        notes = []
        if batch is not None and batch.already_obtained:
            notes.append(
                f"Leaves out {batch.already_obtained:,} posts an earlier run already obtained."
            )
        report = write_gallery(
            posts,
            folder / f"{stem}.html",
            title=name,
            total=batch.posts if batch is not None else None,
            criteria=[row["description"] for row in posts.query.explain()]
            if posts.query is not None
            else (),
            notes=notes,
            captions=caption,
            thumbnails=thumbnails,
            options=options,
            reporter=reporter,
            cancel=cancel,
        )
        reports.append(report)
        if batch is not None:
            labels[name] = f"Downloads into {batch.dest}"
    total = sum(r.total for r in reports)
    count = len(reports)
    index = write_gallery_index(
        reports,
        folder / "index.html",
        title=profile.name,
        lede=(
            f"{count} batch{'es' if count != 1 else ''}, {total:,} posts. Each page "
            f"shows a batch's first {limit:,} posts, in the order its run takes them."
        ),
        notes=[profile.description] if profile.description else (),
        labels=labels,
    )
    return GallerySet(index=index, galleries=reports)


def _profile_captions(profile: Profile) -> TagPipeline | None:
    """The tag files a profile writes, as captions; the default tag file's otherwise.
    The profile was checked before this is asked, so its pipeline compiles."""
    if "tag_files" not in profile.stages:
        return None
    return profile.tag_pipeline or profile.tag_files.to_pipeline()


# --------------------------------------------------------------------- helpers


def _store_beside(report: DownloadReport, target: Path) -> dict[int, str]:
    """Copy each fetched thumbnail into ``<name>_files/``: post id -> relative URL."""
    folder = target.with_name(f"{target.stem}_files")
    ensure_dirs(folder)
    local: dict[int, str] = {}
    for post_id, source in report.ok.select("id", "path").iter_rows():
        src = Path(source)
        dst = folder / src.name
        try:
            if not (dst.exists() and dst.stat().st_size == src.stat().st_size):
                shutil.copyfile(src, dst)
        except OSError:  # unreadable or locked: left out of the gallery
            continue
        local[int(post_id)] = quote(f"{folder.name}/{dst.name}")
    return local


__all__ = [
    "DEFAULT_LIMIT",
    "GalleryReport",
    "GallerySet",
    "Thumbnails",
    "gallery_rows",
    "referrer_policy",
    "write_gallery",
    "write_gallery_index",
    "write_profile_galleries",
]
