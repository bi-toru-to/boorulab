"""Building a database from a BooruLab export (:mod:`boorulab.exchange`).

The site's own exports need the site's parsers; a BooruLab export is already canonical,
so this reads its tables as they are and hands them to the same writers the export
build uses -- the vocabulary is numbered the same way, posts are encoded and written in
score bands the same way, pool statistics come out the same. A database built either
way answers every query the same.

The database records where it came from, so ``db status`` says so and a later build
from the site's exports knows to rebuild everything. An API fetch's site-wide post
total is recorded too: a related-tag ranking compares against the site, not the slice.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from ..errors import ConfigError, MalformedExportError
from ..events import NEVER_CANCELLED, Cancellation, Note, NullReporter, Reporter, Stage
from ..memory import MemoryBudget
from ..paths import DbPaths, ensure_dirs
from .common import BuildReport, file_identity, previous_build
from .replacing import recover, replacing
from typing import TYPE_CHECKING, Any
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..exchange import Manifest
    from ..sites.base import Site

#: Posts read from an export at a time.
_BATCH_ROWS = 100_000


def build_from_export(
    root: str | Path,
    directory: str | Path,
    *,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    force: bool = False,
    memory: str | int | float | MemoryBudget | None = None,
    keep_intermediate: bool = False,
    site: Site | str | None = None,
) -> dict[str, BuildReport]:
    """Build the database under ``root`` from the export in ``directory``.

    Nothing is built when the database was already built from this export as it
    stands, unless ``force`` is set. ``site`` defaults to the export's site, and must
    match it if given.

    ``memory`` is the most memory the build may use, as :meth:`MemoryBudget.parse`
    reads it. ``keep_intermediate=True`` keeps the build's working files.

    An export of another site raises a ConfigError, and an export with no posts
    raises a :class:`MalformedExportError`.
    """
    from ..exchange import MANIFEST_NAME, read_manifest
    from ..sites import get_site

    reporter = reporter or NullReporter()
    directory = Path(directory).expanduser().resolve()
    manifest = read_manifest(directory)
    site = get_site(site if site is not None else manifest.site)
    if site.name != manifest.site:
        raise ConfigError(
            msg(
                "{directory} is a {site} export, not {name}",
                directory=directory,
                site=manifest.site,
                name=site.name,
            ),
            field_path=("site",),
            input_value=site.name,
        )
    if not manifest.rows("posts"):
        raise MalformedExportError(
            msg(
                "{directory} holds no posts: export a search that selects some "
                "('boorulab db export'), or fetch some into it ('boorulab api fetch')",
                directory=directory,
            ),
            path=str(directory),
        )
    paths = DbPaths.of(root)
    identity = file_identity(directory / MANIFEST_NAME)
    recover(paths)  # a build that never finished is undone before anything is read
    previous = previous_build(paths)
    if (
        not force
        and previous.notes.get("source export") == str(directory)
        and previous.exports.get("export") == identity
        and paths.tags.exists()
        and any(paths.posts.glob("*.parquet"))
    ):
        reporter.emit(
            Note("build", "already built from this export as it stands; use --force to rebuild")
        )
        return {}

    ensure_dirs(paths.db_dir, paths.work_dir)
    reporter.emit(
        Note(
            "build",
            f"building from the {manifest.site} export in {directory} "
            f"({manifest.rows('posts'):,} posts)",
            (("site", site.name),),
        )
    )
    build = _ExportBuild(
        directory,
        manifest,
        paths,
        site,
        reporter,
        cancel,
        label=f"{directory.name} (BooruLab export)",
    )
    budget = memory if isinstance(memory, MemoryBudget) else MemoryBudget.parse(memory)
    # Every table, and the record of them, is replaced together or not at all.
    with replacing(paths):
        reports: dict[str, BuildReport] = {"tags": build.tags()}
        if (aliases := build.aliases()) is not None:
            reports["tag_aliases"] = aliases
        reports["posts"] = build.posts(budget, keep_intermediate=keep_intermediate)
        if (pools := build.pools()) is not None:
            reports["pools"] = pools
        reports.update(build.extra())
        build.merged(reports, identity).save(paths.meta)
    return reports


@dataclass
class _ExportBuild:
    """One build from an export: each table's step, and the manifest they make."""

    directory: Path
    manifest: Manifest
    paths: DbPaths
    site: Site
    reporter: Reporter
    cancel: Cancellation
    label: str

    def _table(self, name: str) -> pl.DataFrame | None:
        from ..exchange import read_table

        return read_table(self.directory, self.manifest, name)

    def _report(self, **fields: Any) -> BuildReport:
        return BuildReport(source=self.label, site=self.site.name, **fields)

    def tags(self) -> BuildReport:
        from .tags import write_vocab

        tags = self._table("tags")
        if tags is None:
            raise MalformedExportError(
                msg(
                    "{directory} has no tags table; every export needs one",
                    directory=self.directory,
                ),
                path=str(self.directory),
            )
        with Stage(msg("build tags"), self.reporter, cancel=self.cancel) as stage:
            report = self._report()
            write_vocab(tags, self.paths, self.site, report)
            report.emit(stage)
        return report

    def aliases(self) -> BuildReport | None:
        """The tag aliases, if the export has them; else any built earlier are removed."""
        aliases = self._table("tag_aliases")
        if aliases is None:
            self.paths.tag_aliases.unlink(missing_ok=True)
            return None
        from .aliases import _describe, tidy_aliases, write_aliases

        with Stage(msg("build tag aliases"), self.reporter, cancel=self.cancel) as stage:
            report = self._report()
            table = tidy_aliases(aliases)
            write_aliases(table, self.paths)
            report.rows = table.height
            _describe(table, self.paths, self.site, report)
            report.emit(stage)
        return report

    def posts(self, budget: MemoryBudget, *, keep_intermediate: bool) -> BuildReport:
        from .. import schema
        from ..exchange import iter_posts
        from .posts import build_posts_from_frames

        manifest = self.manifest
        blank = manifest.tables.get("posts", {}).get("blank", [])
        columns = manifest.tables.get("posts", {}).get("columns", [])
        not_written = [c for c in schema.optional("posts") if columns and c not in columns]
        return build_posts_from_frames(
            iter_posts(self.directory, manifest, batch_rows=_BATCH_ROWS),
            self.paths,
            self.paths.tags,
            source_name=self.label,
            total_rows=manifest.rows("posts"),
            blank=[*blank, *not_written, *self.site.absent("posts")],
            reporter=self.reporter,
            cancel=self.cancel,
            keep_intermediate=keep_intermediate,
            budget=budget,
            site=self.site,
        )

    def pools(self) -> BuildReport | None:
        """The pool tables, if the export has pools; else any built earlier are removed."""
        pools = self._table("pools")
        paths = self.paths
        if pools is None or not pools.height:
            for table in (paths.pools, paths.pool_members, paths.pool_stats):
                table.unlink(missing_ok=True)
            return None
        from .pools import write_pool_tables

        with Stage(msg("build pools"), self.reporter, cancel=self.cancel) as stage:
            report = self._report(canary_name="post_ids")
            frame = (
                pools.filter(pl.col("id").is_not_null())
                .with_columns(
                    pl.col("post_ids").list.len().fill_null(0).cast(pl.UInt32).alias("post_count")
                )
                .sort("id")
            )
            write_pool_tables(frame, paths, report, site=self.site, cancel=self.cancel)
            report.emit(stage)
        return report

    def extra(self) -> dict[str, BuildReport]:
        """The extra tables an API fetch brought, kept as they are for extensions."""
        from ..exchange import extra_tables, read_extra
        from .extra import write_extra

        reports = {}
        for name in extra_tables(self.manifest):
            frame = read_extra(self.directory, self.manifest, name)
            if frame is None:  # listed in the manifest, but no file of it
                continue
            report = self._report()
            report.rows = write_extra(frame, name, self.paths)
            reports[name] = report
        return reports

    def merged(self, reports: dict[str, BuildReport], identity: dict) -> BuildReport:
        """The build manifest, saying which export the database came from."""
        manifest = self.manifest
        merged = self._report(site_fingerprint=self.site.fingerprint())
        merged.exports = {"export": identity}
        for name, rep in reports.items():
            merged.notes[f"{name}.parquet_rows"] = rep.rows
            merged.notes.update(rep.notes)
            merged.domains.update(rep.domains)
            merged.blank_columns.update(rep.blank_columns)
        posts = reports["posts"]
        merged.rows, merged.nulls = posts.rows, posts.nulls
        merged.canary_bad_md5 = posts.canary_bad_md5
        merged.notes["source export"] = str(self.directory)
        merged.notes["source"] = {
            k: v for k, v in manifest.source.items() if k in ("kind", "search", "database", "query")
        }
        merged.notes["tag counts"] = manifest.tag_counts
        if manifest.tag_counts == "site" and manifest.site_posts:
            merged.notes["site posts"] = int(manifest.site_posts)
            if manifest.site_posts_estimated:
                merged.notes["site posts estimated"] = True
        return merged


__all__ = ["build_from_export"]
