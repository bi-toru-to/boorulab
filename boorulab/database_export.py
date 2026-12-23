"""A database, or what a query selects from it, written out as a BooruLab export
(:mod:`boorulab.exchange` is the format, its reader and its writer). A module of its own:
it reads a workspace, which the format beneath the database build must not.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Iterable, Literal

import polars as pl

from . import schema
from .exchange import ExportFormat, ExportWriter, export_size
from .i18n import msg
from .units import MB

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Cancellation, Reporter
    from .options.query import QueryBase
    from .workspace import Workspace


@dataclass
class ExportReport:
    """What ``db export`` wrote."""

    directory: str
    posts: int
    tags: int
    pools: int
    aliases: int
    bytes: int
    format: str

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data."""
        return asdict(self)

    def describe(self) -> str:
        """One line for a person: how many posts, tags, pools and aliases were written,
        where, in which format and how large."""
        parts = [f"{self.posts:,} posts", f"{self.tags:,} tags"]
        if self.pools:
            parts.append(f"{self.pools:,} pools")
        if self.aliases:
            parts.append(f"{self.aliases:,} aliases")
        return f"{', '.join(parts)} -> {self.directory} ({self.format}, {self.bytes / MB:,.1f} MB)"


#: Rows decoded at a time while writing: tag ids become names, which is the heavy step.
_DECODE_ROWS = 50_000


def write_database_export(
    workspace: Workspace,
    query: QueryBase,
    directory: str | os.PathLike[str],
    *,
    columns: Iterable[str] | None = None,
    format: ExportFormat = "parquet",
    tags: Literal["used", "all"] = "used",
    pools: bool = True,
    aliases: bool = True,
    replace: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> ExportReport:
    """Write what ``query`` selects from ``workspace`` as a BooruLab export.

    Posts keep their columns (``columns`` picks the optional ones), with tags as
    names. The tags table holds the tags the posts use (``tags="all"`` for every
    tag), with their counts across the site. A database built from the export then
    ranks related tags and picks "rarest" names exactly as this one does. Pools that
    hold any of the posts are written whole, and so are aliases that point at the
    exported tags.

    Memory follows one part of the database at a time. The selection is first reduced
    to its ids (4 bytes a post). Then each stored part is read, narrowed to those
    ids, and written out 50,000 rows at a time.

    ``directory`` is the folder to write, and ``format`` the file format.
    ``pools=False`` and ``aliases=False`` leave those tables out, and
    ``replace=True`` writes over an export already there.
    """
    from .collect import lazy_select
    from .events import NEVER_CANCELLED, NullReporter, Stage
    from .options import query_data

    reporter = reporter or NullReporter()
    cancel = cancel or NEVER_CANCELLED
    workspace._require_loaded()
    ctx = workspace._checked(query)
    base = workspace.scan()
    ordered = bool(query.sort_by or query.top_n)
    ids = lazy_select(base, query, ctx, ordered=ordered).select("id").collect()
    blank = [c for c in workspace.blank_columns("posts") if c in schema.POSTS]
    writer = ExportWriter(
        directory,
        workspace.site,
        format=format,
        columns=columns,
        blank=blank,
        replace=replace,
        source={
            "kind": "database",
            "database": str(workspace.paths.root),
            "query": query_data(query),
        },
    )
    vocab = workspace.vocab
    names = vocab.names
    codes = pl.Series("code", range(names.len()), dtype=pl.UInt32)
    used: list[pl.Series] = []
    keep = ids.lazy()

    parts = sorted(workspace.paths.posts.glob("*.parquet"))
    with Stage(
        msg("export posts"), reporter, total=ids.height, unit=msg("posts"), cancel=cancel
    ) as stage:
        for part in parts:
            cancel.check()
            frame = pl.scan_parquet(part).join(keep, on="id", how="semi").collect()
            if frame.is_empty():
                continue
            used.append(
                frame.select(pl.col("tags").explode(empty_as_null=False).drop_nulls().unique())[
                    "tags"
                ]
            )
            for start in range(0, frame.height, _DECODE_ROWS):
                piece = frame.slice(start, _DECODE_ROWS).with_columns(
                    pl.col("tags").list.eval(
                        pl.element().replace_strict(codes, names, return_dtype=pl.String)
                    )
                )
                stage.advance(writer.add_posts(piece))
            del frame
    used_ids = pl.concat(used).unique() if used else pl.Series("tags", [], dtype=pl.UInt32)

    vocab_frame = pl.read_parquet(workspace.paths.tags)
    if tags == "used":
        vocab_frame = vocab_frame.filter(pl.col("local_id").is_in(used_ids.implode()))
    n_tags = writer.write_table("tags", vocab_frame.sort("local_id").drop("local_id"))

    n_pools = 0
    if pools and workspace.paths.pools.exists() and workspace.paths.pool_members.exists():
        members = pl.scan_parquet(workspace.paths.pool_members).join(
            keep.rename({"id": "post_id"}), on="post_id", how="semi"
        )
        pool_ids = members.select("pool_id").unique().collect()["pool_id"]
        table = pl.read_parquet(workspace.paths.pools).filter(
            pl.col("id").is_in(pool_ids.implode())
        )
        n_pools = writer.write_table("pools", table) if table.height else 0

    n_aliases = 0
    if aliases and workspace.paths.tag_aliases.exists():
        table = pl.read_parquet(workspace.paths.tag_aliases)
        if tags == "used":
            table = table.filter(pl.col("consequent").is_in(vocab_frame["name"].implode()))
        n_aliases = writer.write_table("tag_aliases", table) if table.height else 0

    manifest = writer.finish(
        tag_counts="site",
        site_posts=workspace.site_post_total(),
        site_posts_estimated=workspace.site_posts_estimated(),
    )
    return ExportReport(
        directory=str(writer.directory),
        posts=manifest.rows("posts"),
        tags=n_tags,
        pools=n_pools,
        aliases=n_aliases,
        bytes=export_size(writer.directory),
        format=format,
    )


__all__ = ["ExportReport", "write_database_export"]
