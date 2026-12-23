"""Bringing a database up to date, using whatever its site offers.

A database is a site's records as of a day: each post's tags and details, and no image
or video. What "up to date" takes depends on the site's profile and on how the database
was made, never on the site's name:

=================================  ==================================================
The database's site has            What an update does
=================================  ==================================================
an export list (and so an API)     newer export files, a rebuild of what changed, then
                                   the tags and details of newer posts, through the API
an API only (built from exports)   the tags and details of newer posts
(fetched through the API)          the same search again for newer posts, and a rebuild
neither                            nothing: :func:`update_way` says why
=================================  ==================================================

A site's exports hold no post uploaded after they were written, so the exports alone never
reach the newest posts: that is why the API follows them where there is one.

:func:`download_database` is the same work for a workspace that has no database yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from ..db.resolve import db_status
from ..errors import BooruLabError, ConfigError
from ..events import NEVER_CANCELLED, Cancellation, Reporter
from ..i18n import msg
from .site_exports import ExportDownload, ExportPlan, download_exports, what_a_database_holds

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from .fetch import FetchReport

__all__ = ["UpdateReport", "UpdateWay", "download_database", "update_database", "update_way"]


@dataclass(frozen=True)
class UpdateWay:
    """How a database can be brought up to date, read from the workspace alone."""

    root: Path
    site: str
    title: str
    #: The BooruLab export a database fetched through the API was built from, or "".
    source: str
    #: What an update would do, in order: "exports", "posts", "sync".
    steps: tuple[str, ...]
    #: Why there is nothing to do, when ``steps`` is empty.
    why_not: str = ""

    def lines(self) -> list[str]:
        """What an update would do, in words."""
        words = {
            "exports": f"download {self.title}'s current export files for this database's tables, "
            "if this workspace lacks them, and rebuild what changed",
            "posts": f"add the tags and details of posts newer than the database's newest, "
            f"through {self.title}'s API",
            "sync": "run the database's search again, add the tags and details of the newer "
            f"posts it finds, through {self.title}'s API, and rebuild",
        }
        if not self.steps:
            return [self.why_not]
        return [f"{n}. {words[step]}" for n, step in enumerate(self.steps, 1)]


@dataclass
class UpdateReport:
    """What a download or an update did, step by step."""

    way: UpdateWay
    download: ExportDownload | None = None
    #: The tables the build made again.
    rebuilt: tuple[str, ...] = ()
    #: The API fetch, when there was one.
    fetch: FetchReport | None = None
    #: Posts added through the API.
    added: int = 0
    #: Why the posts newer than the exports were not added, when the exports were built.
    posts_error: str = ""
    #: The newest post the rebuilt database holds, where the one before it held newer
    #: ones, added through the API, and this update did not ask for newer posts.
    dropped_above: int | None = None

    @property
    def more(self) -> bool:
        """Whether the site may have newer posts still: the API was asked for as many
        pages as one update may ask. What was added has no gap, and the next update carries
        on from there."""
        return self.fetch is not None and self.fetch.stopped == "max requests"

    @property
    def passed_over(self) -> bool:
        """Whether a stop at that limit may have passed newer posts over for good. Read
        upward from the newest post held, it has not. A site that can't be read so is
        read newest first, or in an order of its own: newer posts may lie past where it
        stopped, and the next update, which keeps only posts above the newest held, does
        not go back for them."""
        return self.more and self.fetch is not None and self.fetch.order != "oldest"

    def as_dict(self) -> dict[str, Any]:
        """The report as plain values, for JSON."""
        return {
            "root": str(self.way.root),
            "site": self.way.site,
            "steps": list(self.way.steps),
            "download": None if self.download is None else self.download.as_dict(),
            "rebuilt": list(self.rebuilt),
            "fetch": None if self.fetch is None else self.fetch.as_dict(),
            "added": self.added,
            "more": self.more,
            "passed_over": self.passed_over,
            "dropped_above": self.dropped_above,
            "posts_error": self.posts_error,
        }

    def describe(self) -> str:
        """What happened, as the lines the command prints."""
        out = []
        if self.download is not None:
            out.append(self.download.describe())
            if self.rebuilt:
                out.append(f"built: {', '.join(self.rebuilt)}")
            elif "exports" in self.way.steps and self.download.plan.build:
                out.append("nothing to rebuild: the database is of these exports already")
        if self.fetch is not None:
            out.append(self.fetch.describe())
            out.append(
                f"added the tags and details of {self.added:,} newer posts, as they are now"
                if self.added
                else "no posts newer than the database's newest"
            )
            site = self.way.title or self.way.site
            asked = f"as many pages as one update may ({self.fetch.pages:,})"
            if self.passed_over:
                out.append(
                    f"{site} was not read to the end: this update asked for {asked}. "
                    f"{site} can't list its posts oldest first, so some newer posts may have "
                    "been passed over, and later updates do not go back for them. A higher "
                    "--max-requests on the next update makes that less likely, but does not "
                    "bring back posts already passed over"
                )
            elif self.more:
                out.append(
                    f"{site} may have newer posts still: this update asked for {asked}. "
                    "Update again for the rest; nothing between was passed over"
                )
        if self.dropped_above is not None:
            out.append(
                "posts added through the API that are newer than these export files' "
                f"newest ({self.dropped_above:,}) are no longer in the database: a rebuild "
                "holds what the export files hold. An update without --exports-only adds "
                "their tags and details again"
            )
        if self.posts_error:
            out.append(
                "the tags and details of posts newer than the exports were NOT added "
                f"({self.posts_error}); 'boorulab api topup' adds them"
            )
        if self.download is not None:
            out.append(what_a_database_holds(self.download.plan.date))
        return "\n".join(out)


def _recorded(root: Path) -> tuple[Site, str]:
    """``(site, the BooruLab export the database was built from or "")``."""
    from ..sites import get_site

    status = db_status(root)
    if not status.ready:
        raise ConfigError(
            msg(
                "no database under {root} to update: make one with 'boorulab db download --build', or with 'boorulab api fetch'",
                root=root,
            ),
            field_path=("root",),
            input_value=str(root),
        )
    return get_site(status.site or None), status.source


def _held(root: Path) -> tuple[int, int | None]:
    """How many posts the database under ``root`` holds, and its newest one's id."""
    import polars as pl

    from ..paths import DbPaths

    posts = pl.scan_parquet(DbPaths.of(root).posts_glob)
    count, newest = posts.select(pl.len(), pl.col("id").max()).collect().row(0)
    return int(count), None if newest is None else int(newest)


def export_is_ahead(root: str | Path, export: str | Path) -> bool:
    """Whether the database under ``root`` was built from the BooruLab export at
    ``export`` and that export now has posts newer than it: a fetch into it finished and
    the rebuild after it did not.

    False where ``root`` holds no database, and where its database was built from
    anything else: another export having newer posts is no reason to build over it.
    """
    from ..db.common import BuildReport
    from ..db.resolve import same_folder, source_export
    from ..exchange import read_manifest
    from ..paths import DbPaths

    root = Path(root)
    paths = DbPaths.of(root)
    if not paths.meta.exists() or not any(paths.posts.glob("*.parquet")):
        return False
    source = source_export(root, BuildReport.load(paths.meta).notes)
    if not source or not same_folder(Path(source), Path(export)):
        return False
    newest = read_manifest(export).max_id
    held = _held(root)[1]
    return newest is not None and (held is None or newest > held)


def _fetched_through_the_api(source: str) -> bool | None:
    """Whether the export a database was built from came through an API: None when the
    export can no longer be read."""
    from ..exchange import read_manifest

    try:
        return read_manifest(source).source.get("kind") == "api"
    except (BooruLabError, OSError, ValueError):
        return None


def update_way(root: str | Path, *, exports: bool = True, posts: bool = True) -> UpdateWay:
    """What an update of the database at ``root`` would do. It reads the workspace and
    asks no site.

    ``exports=False`` leaves the export files out, ``posts=False`` the API. A workspace
    with no database raises a ConfigError.
    """
    root = Path(root).resolve()
    site, source = _recorded(root)
    title = site.title or site.name
    steps: list[str] = []
    why = ""
    if source:
        through_api = _fetched_through_the_api(source)
        if through_api is None:
            why = msg(
                "the export this database was built from can no longer be read: {source}",
                source=source,
            )
        elif not through_api:
            why = msg(
                "this database was built from another database's export, not from {title}: export that one again and build from it",
                title=title,
            )
        elif site.api is not None and posts:
            steps.append("sync")
        else:
            why = msg(
                "this database was fetched through {title}'s API: only the API can bring it up to date",
                title=title,
            )
    else:
        if site.export_list is not None and exports:
            steps.append("exports")
        if site.api is not None and posts:
            steps.append("posts")
        if not steps:
            why = (
                msg(
                    "{title} lists no export files and has no API: download its newer exports by hand, then run 'boorulab db build'",
                    title=title,
                )
                if site.export_list is None and site.api is None
                else msg("the options you chose leave nothing to update")
            )
    return UpdateWay(
        root=root, site=site.name, title=title, source=source, steps=tuple(steps), why_not=why
    )


def _exports_step(
    report: UpdateReport,
    site: Site | str | None,
    *,
    tables: Iterable[str] | None,
    build: bool,
    remove_older: bool,
    memory: Any,
    rate: float | None,
    reporter: Reporter | None,
    cancel: Cancellation,
    plan: ExportPlan | None = None,
) -> None:
    from ..db import build_database

    root = report.way.root
    report.download = download_exports(
        root,
        site,
        tables=tables,
        build=build,
        remove_older=remove_older,
        plan=plan,
        rate=rate,
        reporter=reporter,
        cancel=cancel,
    )
    if build and not cancel.is_cancelled:
        # It rebuilds only the tables whose export changed, and says so of the rest.
        built = build_database(
            root, site=report.download.plan.site, memory=memory, reporter=reporter, cancel=cancel
        )
        report.rebuilt = tuple(built)


def _posts_step(
    report: UpdateReport,
    *,
    alone: bool,
    anonymous: bool,
    rate: float | None,
    max_requests: int | None,
    reporter: Reporter | None,
    cancel: Cancellation,
) -> None:
    from .account import topup

    try:
        report.fetch, added = topup(
            report.way.root,
            anonymous=anonymous,
            rate=rate,
            max_requests=max_requests,
            reporter=reporter,
            cancel=cancel,
        )
    except BooruLabError as error:
        from ..errors import Cancelled, message_of

        if alone or isinstance(error, Cancelled):
            raise
        # The database is built and whole; only the last day's posts are missing.
        report.posts_error = message_of(error)
        return
    report.added = added.rows if added is not None else 0


def download_database(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = True,
    topup: bool = False,
    remove_older: bool = False,
    plan: ExportPlan | None = None,
    memory: Any = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> UpdateReport:
    """Download ``site``'s export files into the workspace at ``root``, then build the
    database (``build``) and add the tags and details of posts newer than the
    exports, through the site's API (``topup``).

    No image or video is downloaded: a database holds each post's tags and details.
    ``site``, ``tables`` and ``plan`` are as :func:`~boorulab.api.site_exports.plan_exports`
    takes them; ``remove_older`` deletes the tables' other export files afterwards;
    ``memory`` is the build's (see :func:`~boorulab.db.build_database`); ``anonymous``,
    ``rate`` and ``max_requests`` are the API's. A top-up that fails leaves the built
    database as it is and is said in the report.
    """
    from ..sites import get_site

    root = Path(root).resolve()
    if topup and not build:
        raise ConfigError(
            msg("posts are added to a built database: topup needs build"),
            field_path=("topup",),
            input_value=topup,
        )
    way = UpdateWay(
        root=root,
        site="",
        title="",
        source="",
        steps=("exports", "posts") if topup else ("exports",),
    )
    report = UpdateReport(way=way)
    _exports_step(
        report,
        site,
        tables=tables,
        build=build,
        remove_older=remove_older,
        memory=memory,
        rate=rate,
        reporter=reporter,
        cancel=cancel,
        plan=plan,
    )
    assert report.download is not None  # noqa: S101 -- set by the step above
    found = get_site(report.download.plan.site)
    report.way = UpdateWay(
        root=root,
        site=found.name,
        title=found.title or found.name,
        source="",
        steps=way.steps,
    )
    if topup and not cancel.is_cancelled:
        _posts_step(
            report,
            alone=False,
            anonymous=anonymous,
            rate=rate,
            max_requests=max_requests,
            reporter=reporter,
            cancel=cancel,
        )
    return report


def update_database(
    root: str | Path,
    *,
    exports: bool = True,
    posts: bool = True,
    remove_older: bool = False,
    memory: Any = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> UpdateReport:
    """Bring the database at ``root`` up to date, using whatever its site offers.

    Where the site lists its export files: its current ones for the database's tables are
    downloaded if the workspace lacks them, what changed is rebuilt, then the tags and
    details of newer posts are added through its API. Where it has an API only: the tags and details of newer posts. For a
    database fetched through the API: the same search is run again, the tags and details
    of the newer posts it finds are added, and the database is rebuilt.

    ``exports=False`` leaves the export files out and ``posts=False`` the API.
    ``remove_older`` deletes the older export files once the new ones are checked;
    ``memory`` is the rebuild's; ``anonymous`` sends no API key, ``rate`` is requests a
    second and ``max_requests`` the most pages asked of the API: all as
    :func:`download_database` takes them. Only tags and details are updated: no image
    or video is downloaded, and saved ones are not touched. When the site offers no
    way that is left, a ConfigError says why.
    """
    way = update_way(root, exports=exports, posts=posts)
    if not way.steps:
        raise ConfigError(way.why_not, field_path=("root",), input_value=str(way.root))
    report = UpdateReport(way=way)
    if "sync" in way.steps:
        from ..db.from_export import build_from_export
        from .fetch import sync

        report.fetch = sync(
            way.source,
            anonymous=anonymous,
            rate=rate,
            max_requests=max_requests,
            reporter=reporter,
            cancel=cancel,
        )
        # Also when nothing was new: an earlier update may have fetched into the
        # export and been stopped, or have failed, before its rebuild.
        ahead = report.fetch.posts or export_is_ahead(way.root, way.source)
        if ahead and not cancel.is_cancelled:
            before = _held(way.root)[0]
            build_from_export(way.root, Path(way.source), reporter=reporter, cancel=cancel)
            report.added = _held(way.root)[0] - before
        return report
    if "exports" in way.steps:
        from .site_exports import plan_exports, tables_held

        newest = _held(way.root)[1]
        # The tables this workspace has, not every one the site lists: one left out
        # when the database was built stays out. A plan made here, and no tables named
        # to the download, so a table the site has stopped listing is only noted.
        plan = plan_exports(
            way.root,
            way.site,
            tables=tables_held(way.root, way.site),
            build=True,
            rate=rate,
            reporter=reporter,
            cancel=cancel,
        )
        _exports_step(
            report,
            way.site,
            tables=None,
            build=True,
            remove_older=remove_older,
            memory=memory,
            rate=rate,
            reporter=reporter,
            cancel=cancel,
            plan=plan,
        )
        if "posts" in report.rebuilt and "posts" not in way.steps:
            now = _held(way.root)[1]
            if newest is not None and now is not None and now < newest:
                report.dropped_above = now
    if "posts" in way.steps and not cancel.is_cancelled:
        _posts_step(
            report,
            alone=way.steps == ("posts",),
            anonymous=anonymous,
            rate=rate,
            max_requests=max_requests,
            reporter=reporter,
            cancel=cancel,
        )
    return report
