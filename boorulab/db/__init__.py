"""Database ingest and access.

Nothing here reaches a site: the export files are in the workspace already, put there
by ``boorulab db download`` (:mod:`boorulab.api.site_exports`) or by hand.
``build_database`` turns them into the parquet files the query layer reads.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, cast

from ..errors import ConfigError, DbNotFoundError, MalformedExportError
from ..events import NEVER_CANCELLED, Cancellation, Note, NullReporter, Reporter
from ..memory import MemoryBudget
from ..paths import DbPaths, ensure_dirs
from ..schema import MEDIA_TYPES
from ..units import MB
from .common import BuildReport, file_identity, previous_build, read_header
from .pools import PoolIndex, build_pools_parquet
from .posts import build_posts_parquet
from .replacing import recover, replacing
from .resolve import DbFiles, DbStatus, Export, db_status, find_export, resolve_db_files
from .tags import TagVocab, build_tags_parquet
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


#: The tables a build makes, in build order. Posts depend on tags and pools on posts;
#: tag aliases depend on nothing.
TABLES = ("tags", "posts", "pools", "tag_aliases")


def choose_site(
    root: str | Path,
    site: Site | str | None = None,
    *,
    posts: Path | None = None,
    recorded: str = "",
) -> Site:
    """The site to read the exports as: the one asked for, else the one the database
    was built from if its posts export still fits, else the one whose posts header
    the export has.

    Recognising a site reads one line of the posts export, through the gzip stream if
    it is compressed, so it costs nothing next to the build.
    """
    from ..sites import SITES, UNRECORDED_SITE, detect_site, get_site, header_fit

    if site is not None:
        return get_site(site)
    found: list[tuple[Site, Path]] = []
    for candidate in SITES:
        if candidate.exports is None:
            continue  # publishes no exports, so the posts export cannot be its
        path = posts or (
            export.path
            if (export := find_export(DbPaths.of(root).root, "posts", candidate.exports.posts.stem))
            else None
        )
        if path is not None:
            found.append((candidate, Path(path)))
    if not found:
        if recorded in SITES or UNRECORDED_SITE in SITES.names() or len(SITES) == 1:
            # An export site, so the build says which export it looked for.
            fallback = UNRECORDED_SITE if UNRECORDED_SITE in SITES.names() else None
            return get_site(recorded if recorded in SITES else fallback)
        stems = (
            ", ".join(
                f"{s.exports.posts.stem}*.csv.gz ({s.name})" for s in SITES if s.exports is not None
            )
            or "none"
        )
        raise ConfigError(
            msg(
                "no posts export of a registered site here; the sites look for {stems}", stems=stems
            )
            if len(SITES)
            else msg(
                "no sites are registered: add a site profile to the sites "
                "folder, or register one (sites.register_site)"
            ),
            field_path=("site",),
        )
    headers = {path: read_header(path) for _, path in found}
    if recorded in SITES:
        mine = SITES.lookup(recorded)
        for candidate, path in found:
            if candidate is mine and not header_fit(mine, headers[path])[1]:
                return mine
    errors: list[Exception] = []
    for path in dict.fromkeys(p for _, p in found):
        try:
            return detect_site(
                headers[path],
                [c for c, p in found if p == path],
                default=UNRECORDED_SITE,
                path=str(path),
            )
        except (MalformedExportError, ConfigError) as exc:  # the first match wins
            errors.append(exc)
    raise errors[0]


def build_database(
    root: str | Path,
    *,
    posts: Path | None = None,
    tags: Path | None = None,
    pools: Path | None = None,
    tag_aliases: Path | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    force: bool | Iterable[str] = False,
    keep_csv: bool = False,
    keep_intermediate: bool = False,
    count_lines: bool = True,
    memory: str | int | float | MemoryBudget | None = None,
    site: Site | str | None = None,
) -> dict[str, BuildReport]:
    """Build ``tags.parquet``, then the posts table, then the pool tables.

    Tags come first because the posts build encodes tag names against that vocabulary;
    pools come last because their statistics are computed from the posts. Each is
    rebuilt when its own export changed or when one it depends on was rebuilt.
    Explicit paths override what would otherwise be discovered. Pools and tag aliases
    are optional: with no export for one, it is simply not built.

    ``site`` is the :class:`~boorulab.sites.Site` (or its name) the exports are read as;
    without one it is recognised from the posts header (:func:`choose_site`). The
    database records it, and a workspace loading it reads the site's names from then
    on. Reading the exports as a different site than last time rebuilds everything.

    ``force=True`` rebuilds everything; ``force=("pools",)`` rebuilds only the named
    tables (and, as always, whatever depends on them).
    """
    reporter = reporter or NullReporter()
    paths = DbPaths.of(root)
    recover(paths)  # a build that never finished is undone before anything is read
    previous = previous_build(paths)
    site = choose_site(root, site, posts=Path(posts) if posts else None, recorded=previous.site)
    extra = tuple(site.extra_tables())
    forced = _forced_tables(force, extra)
    if site.exports is None:
        raise ConfigError(
            msg(
                "{name} publishes no exports to build from; fetch the tags and details of a search's posts through its API with 'boorulab api fetch --site {name}', or build from a BooruLab export with 'boorulab db build --from DIR'",
                name=site.name,
            ),
            field_path=("site",),
            input_value=site.name,
        )
    files = resolve_db_files(root, site)
    sources = _sources(site, files, tags=tags, posts=posts, pools=pools, tag_aliases=tag_aliases)
    for kind in ("tags", "posts"):
        if sources[kind] is None:
            files.require(kind, site=site)
    budget = memory if isinstance(memory, MemoryBudget) else MemoryBudget.parse(memory)
    ensure_dirs(paths.db_dir, paths.work_dir)
    reporter.emit(Note("build", f"reading the exports as {site.name}", (("site", site.name),)))
    # Every table, and the record of them, is replaced together or not at all.
    with replacing(paths):
        switched, rebuild_all = _reconcile(previous, site, paths, reporter)
        build = _Build(
            paths=paths,
            site=site,
            previous=previous,
            reporter=reporter,
            cancel=cancel,
            forced=set(TABLES) | set(extra) if rebuild_all else forced,
            keep_csv=keep_csv,
            sources=sources,
        )
        there = set(paths.work_dir.glob("*"))
        try:
            reports = build.run(
                keep_intermediate=keep_intermediate, count_lines=count_lines, budget=budget
            )
        except MalformedExportError:
            if not keep_csv:
                _drop_unpacked(paths, sources.values(), there)
            raise
        if reports:
            # Unless the site changed, start from what was recorded: then nothing
            # recorded describes these tables.
            _merged(BuildReport() if switched else previous, reports, build).save(paths.meta)
    return reports


def _drop_unpacked(paths: DbPaths, sources: Iterable[Path | None], there: set[Path]) -> None:
    """Delete what a refused build unpacked: 6 GB for e621's posts. The next build may be of
    newer files, and leave these there for good. What was ``there`` before it stays: an
    earlier build was told to keep it, or it is an export that was given unpacked."""
    for source in sources:
        if source is not None and source.suffix == ".gz":
            unpacked = paths.work_dir / source.name[:-3]
            if unpacked not in there:
                with suppress(OSError):
                    unpacked.unlink(missing_ok=True)


def _forced_tables(force: bool | str | Iterable[str], extra: tuple[str, ...] = ()) -> set[str]:
    """The tables ``force`` names, refusing names that are not tables -- the library's
    or the site's extra ones."""
    if isinstance(force, str):
        force = (force,)
    every = (*TABLES, *extra)
    forced = set(every) if force is True else set(force or ())
    unknown = forced - set(every)
    if unknown:
        raise ConfigError(
            msg(
                "unknown table(s) {unknown}; choose from {every}",
                unknown=sorted(unknown),
                every=", ".join(every),
            ),
            field_path=("force",),
            input_value=sorted(unknown),
        )
    return forced


def _reconcile(
    previous: BuildReport, site: Site, paths: DbPaths, reporter: Reporter
) -> tuple[bool, bool]:
    """Compare the last build with this one: whether the site changed, and whether
    everything must be rebuilt. Tables the new build cannot replace are removed."""
    from ..sites import UNRECORDED_SITE

    # A database built before sites were recorded came from the default site.
    was = previous.site or UNRECORDED_SITE
    if previous.exports and was != site.name:
        # Another site's tables mean other ratings, categories and columns: nothing
        # built for the old one can be kept -- including pool tables the new site has
        # no export for, which would otherwise go on answering pool questions.
        reporter.emit(
            Note("build", f"the database was built as {was}; rebuilding everything as {site.name}")
        )
        stale = []
        exports = site.exports
        if exports is None or exports.pools is None:
            stale += [paths.pools, paths.pool_members, paths.pool_stats]
        if exports is None or exports.tag_aliases is None:
            stale.append(paths.tag_aliases)
        # Another site's extra tables mean nothing to this one.
        stale += sorted(paths.extra_dir.glob("*.parquet")) if paths.extra_dir.is_dir() else []
        _remove(stale)
        return True, True
    if previous.notes.get("source export"):
        # Tables built from a BooruLab export say nothing about these exports.
        reporter.emit(
            Note(
                "build",
                "the database was built from a BooruLab export; "
                "rebuilding everything from the site's exports",
            )
        )
        _remove([paths.pools, paths.pool_members, paths.pool_stats, paths.tag_aliases])
        return False, True
    if previous.site_fingerprint and previous.site_fingerprint != site.fingerprint():
        reporter.emit(
            Note(
                "build",
                f"the {site.name} profile has changed since the last build; tables "
                "built from unchanged exports are kept -- use --force to re-read them",
            )
        )
    return False, False


def _remove(tables: list[Path]) -> None:
    for table in tables:
        table.unlink(missing_ok=True)


def _sources(site: Site, files: DbFiles, **explicit: Path | None) -> dict[str, Path | None]:
    """Each table's export: the path given, else the one found -- and none for a table
    the site publishes no export for."""
    sources: dict[str, Path | None] = {}
    for kind in TABLES:
        found = getattr(files, kind)
        source = explicit[kind] or (found.path if found else None)
        published = kind in ("tags", "posts") or getattr(site.exports, kind) is not None
        sources[kind] = Path(source) if source is not None and published else None
    for name in site.extra_tables():
        sources[name] = files.extra[name].path if name in files.extra else None
    return sources


@dataclass
class _Build:
    """One build's settings, shared by the table builders, and its decisions."""

    paths: DbPaths
    site: Site
    previous: BuildReport
    reporter: Reporter
    cancel: Cancellation
    forced: set[str]
    keep_csv: bool
    sources: dict[str, Path | None]

    def common(self) -> dict:
        """The arguments every table builder takes."""
        return {
            "reporter": self.reporter,
            "cancel": self.cancel,
            "keep_csv": self.keep_csv,
            "site": self.site,
        }

    def run(self, **posts_options: Any) -> dict[str, BuildReport]:
        """Build what is stale, in :data:`TABLES` order."""
        paths, sources = self.paths, self.sources
        reports: dict[str, BuildReport] = {}
        if not self.current("tags", paths.tags.exists()):
            reports["tags"] = build_tags_parquet(self.source("tags"), paths, **self.common())
        # Aliases depend on nothing, so only on their own export.
        if sources["tag_aliases"] is not None and not self.current(
            "tag_aliases", paths.tag_aliases.exists()
        ):
            from .aliases import build_aliases_parquet

            reports["tag_aliases"] = build_aliases_parquet(
                self.source("tag_aliases"), paths, **self.common()
            )
        # Posts store tags as ids into the vocabulary, so new tags invalidate the posts
        # table even when the posts export itself has not changed.
        if "tags" in reports or not self.current("posts", any(paths.posts.glob("*.parquet"))):
            reports["posts"] = build_posts_parquet(
                self.source("posts"), paths, paths.tags, **self.common(), **posts_options
            )
        # Pool statistics are computed from the posts, so new posts make them stale even
        # when the pools export itself has not changed.
        if sources["pools"] is not None and (
            "posts" in reports or not self.current("pools", PoolIndex(paths).built)
        ):
            reports["pools"] = build_pools_parquet(self.source("pools"), paths, **self.common())
        # Extra tables depend on nothing, so only on their own export.
        for name in self.site.extra_tables():
            if sources[name] is not None and not self.current(
                name, paths.extra_table(name).exists()
            ):
                from .extra import build_extra_table

                reports[name] = build_extra_table(name, self.source(name), paths, **self.common())
        return reports

    def source(self, kind: str) -> Path:
        """The export ``kind`` is built from: there, for every table this build builds."""
        found = self.sources[kind]
        if found is None:
            raise MalformedExportError(
                msg("no {kind} export to build from", kind=kind), path=str(self.paths.root)
            )
        return found

    def current(self, kind: str, built: bool) -> bool:
        """Whether the built table can be kept: present, and from this same export."""
        if kind in self.forced or not built:
            return False
        source = self.source(kind)
        recorded = self.previous.exports.get(kind)
        if recorded is None:
            self._note(
                kind,
                f"{kind} already built, from an export this build cannot "
                "identify (built before fingerprints were recorded); use "
                "--force to rebuild",
            )
            return True
        if recorded != file_identity(source):
            self._note(
                kind,
                f"{source.name} has changed since {kind} was built "
                f"({cast(float, recorded.get('size', 0)) / MB:,.1f} MB -> "
                f"{source.stat().st_size / MB:,.1f} MB); rebuilding",
            )
            return False
        self._note(kind, f"{kind} already built and current; use --force to rebuild")
        return True

    def _note(self, kind: str, text: str) -> None:
        self.reporter.emit(Note(f"build {kind}", text))


def _merged(previous: BuildReport, reports: dict[str, BuildReport], build: _Build) -> BuildReport:
    """The build manifest: what was recorded, updated with what was just built, so
    building one table does not erase what is known about the others -- db status
    reads row counts from these notes."""
    merged = BuildReport(
        source=", ".join(r.source for r in reports.values()),
        notes=dict(previous.notes),
        domains=dict(previous.domains),
        nulls=dict(previous.nulls),
        rows=previous.rows,
        canary_bad_md5=previous.canary_bad_md5,
        site=build.site.name,
        site_fingerprint=build.site.fingerprint(),
        blank_columns=dict(previous.blank_columns),
    )
    merged.exports = dict(previous.exports)
    # Built from the site's exports now, whatever an earlier build came from.
    merged.notes.pop("source export", None)
    for name, rep in reports.items():
        merged.blank_columns.update(rep.blank_columns)
        merged.exports[name] = file_identity(build.source(name))
        merged.notes[f"{name}.parquet_rows"] = rep.rows
        merged.notes.update(rep.notes)
        merged.domains.update(rep.domains)
    if "posts" in reports:
        # The posts added since through the API went with the old table: the note that
        # lists them would otherwise describe posts this database no longer holds.
        merged.notes.pop("appended", None)
        merged.nulls = reports["posts"].nulls
        merged.rows = reports["posts"].rows
        merged.canary_bad_md5 = reports["posts"].canary_bad_md5
    return merged


__all__ = [
    "build_database",
    "build_posts_parquet",
    "build_pools_parquet",
    "choose_site",
    "PoolIndex",
    "build_tags_parquet",
    "resolve_db_files",
    "db_status",
    "DbFiles",
    "DbStatus",
    "DbPaths",
    "Export",
    "TagVocab",
    "BuildReport",
    "DbNotFoundError",
    "MEDIA_TYPES",
    "MemoryBudget",
]
