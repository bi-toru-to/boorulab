"""The pools export: three tables, and the index that reads them.

``pools.parquet`` -- one row per pool. Unlike posts, ``description`` is kept: there
are tens of thousands of pools rather than millions of posts, so it costs little, and
it is real searchable text for finding a pool whose name you do not remember.

``pool_members.parquet`` -- ``(post_id, pool_id, position)``, one row per membership,
``position`` counting from 1 so it reads as a page number. The exploded form is what
makes both directions fast: "the posts of this pool, in order" and "the pools this
post is in" are each a filter on a few hundred thousand narrow rows rather than a list
search per pool.

``pool_stats.parquet`` -- per-pool aggregates over the member posts that exist:
``present_count``, score median and mean, first and last upload, the dominant rating
and media type, total bytes, and ``top_tags``, the twenty commonest tags across the
pool. ``present_count`` falls short of ``post_count`` when a pool lists posts that were
deleted or are absent from the export. ``top_tags`` is what tells a pool *about* a
subject from one where the tag appears on a single page.

Measured on the real export: 56,445 pools, 638,684 memberships, the largest pool
1,000 posts, 739 names containing ``/``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

import polars as pl

from .. import schema
from ..errors import ConfigError, PoolsNotBuiltError
from ..events import NEVER_CANCELLED, Cancellation, Stage
from ..paths import DbPaths, ensure_dirs, write_parquet_atomic
from .common import (
    TableBuild,
    table_builder,
    BuildReport,
    decompress,
    iter_csv_batches,
    null_census,
    typed_columns,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site

#: How many of a pool's commonest tags ``pool_stats.top_tags`` keeps.
TOP_TAGS = 20
#: Pools per batch when counting tags. Bounds the exploded pair frame: the real
#: export averages 11 members of ~40 tags each, so 5,000 pools is ~2.2M pairs.
_STATS_CHUNK = 5_000


@table_builder
def build_pools_parquet(source: Path, paths: DbPaths, build: TableBuild) -> BuildReport:
    """Read the pools export and write the three pool tables, as ``site`` says.

    Needs the posts table, which the statistics are computed from; ``build_database``
    builds pools last for that reason.
    """
    site, reporter, cancel = build.site, build.reporter, build.cancel
    work_dir, keep_csv = build.work_dir, build.keep_csv
    spec = site.export_spec().pools
    if spec is None:
        raise PoolsNotBuiltError(
            msg("{name} has no pools export", name=site.name), root=str(paths.root)
        )
    report = BuildReport(source=source.name, canary_name="post_ids", site=site.name)

    with Stage(msg("build pools"), reporter, cancel=cancel) as stage:
        csv_path = source
        if source.suffix == ".gz":
            csv_path = decompress(
                source, work_dir / source.name[:-3], reporter=reporter, cancel=cancel
            )
        mapped = []

        def select(header: list[str]) -> tuple:
            mapping = spec.map_header(header, table="pools", site=site.name, path=str(source))
            mapped.append(mapping)
            return mapping.read(), mapping.names()

        # The descriptions span lines, so polars' reader cannot find the rows; the
        # same streaming csv reader the posts build uses can.
        batches = (
            list(iter_csv_batches(csv_path, select, batch_rows=20_000, cancel=cancel))
            if csv_path.stat().st_size
            else []
        )
        if batches:
            mapping = mapped[0]
            text = mapping.kept(pl.concat(batches))
        else:
            mapping = spec.map_header(list(spec.known_headers()), table="pools", site=site.name)
            text = pl.DataFrame(schema={c: pl.String for c in mapping.names()})
        report.notes.update(mapping.notes())
        report.blank_columns["pools"] = list(mapping.nulls())

        # A post-id cell that does not look like a list of ids means the row boundary
        # went wrong -- if the site's parser says what one should look like.
        ids_parser = spec.columns["post_ids"].parse
        if hasattr(ids_parser, "valid"):
            report.canary_bad_md5 = int(
                text.select((~ids_parser.valid("post_ids")).sum()).item() or 0
            )
        pools = (
            text.select(typed_columns("pools", mapping, site))
            .filter(pl.col("id").is_not_null())
            .with_columns(pl.col("post_ids").list.len().cast(pl.UInt32).alias("post_count"))
            .sort("id")
        )
        write_pool_tables(pools, paths, report, site=site, cancel=cancel)
        report.emit(stage)

        if csv_path != source and not keep_csv:
            csv_path.unlink(missing_ok=True)
    return report


def write_pool_tables(
    pools: pl.DataFrame,
    paths: DbPaths,
    report: BuildReport,
    *,
    site: Site,
    cancel: Cancellation = NEVER_CANCELLED,
) -> None:
    """Write the three pool tables from canonical, typed pool rows (sorted by id, with
    ``post_count``); fills in ``report``. Shared by the build from the site's exports
    and the build from a BooruLab export. Needs the posts table, which the statistics
    are computed from.
    """
    report.rows = pools.height
    report.nulls = null_census(pools.drop("post_ids"))
    report.domains["pool category"] = sorted(pools["category"].drop_nulls().unique().to_list())
    cancel.check()

    members = (
        pools.select(
            pl.col("id").alias("pool_id"),
            pl.col("post_ids").alias("post_id"),
            pl.int_ranges(1, pl.col("post_ids").list.len() + 1, dtype=pl.UInt32).alias("position"),
        )
        .explode(["post_id", "position"], empty_as_null=False)
        .drop_nulls("post_id")
        .select("post_id", "pool_id", "position")
        .sort(["pool_id", "position"])
    )

    ensure_dirs(paths.db_dir)
    write_parquet_atomic(pools, paths.pools, compression="zstd", statistics=True)
    write_parquet_atomic(members, paths.pool_members, compression="zstd", statistics=True)
    stats = _pool_stats(pools, members, paths, cancel, site)
    write_parquet_atomic(stats, paths.pool_stats, compression="zstd", statistics=True)

    absent = int((pools["post_count"].cast(pl.Int64) - stats["present_count"].cast(pl.Int64)).sum())
    report.notes["pools.parquet_rows"] = pools.height
    # Read back by db status, which looks up "<table>_rows".
    report.notes["pool_members_rows"] = members.height
    report.notes["pool_stats_rows"] = stats.height
    report.notes["pool memberships"] = f"{members.height:,}"
    report.notes["empty pools"] = int((pools["post_count"] == 0).sum())
    report.notes["memberships naming a post not in the posts table"] = f"{absent:,}"
    report.notes["names containing '/'"] = int(pools["name"].str.contains("/", literal=True).sum())
    report.output_bytes = sum(
        p.stat().st_size for p in (paths.pools, paths.pool_members, paths.pool_stats)
    )


def _mode(column: str) -> pl.Expr:
    """The commonest value; ties go to the smallest, so the result is deterministic."""
    return pl.col(column).drop_nulls().mode().sort().first()


def _pool_stats(
    pools: pl.DataFrame,
    members: pl.DataFrame,
    paths: DbPaths,
    cancel: Cancellation,
    site: Site,
) -> pl.DataFrame:
    """Per-pool aggregates over the member posts that exist in the posts table.

    One scan of the posts table, restricted to member posts by a semi-join and
    streamed, so the five-million-row table is never materialised; then the tag counts
    are taken a few thousand pools at a time.

    ``top_tags`` leaves out the site's non-topical categories, which describe the file
    rather than its subject -- on e621, invalid and meta. Measured before excluding
    them, hi_res and absurd_res were among the first five "about" tags of most pools,
    spending a quarter of the list on resolution.
    """
    if not any(paths.posts.glob("*.parquet")):
        raise PoolsNotBuiltError(
            msg("pool statistics need the posts table; build posts first"),
            root=str(paths.root),
            patterns=("posts/*.parquet",),
        )
    wanted = members.select(pl.col("post_id").unique().alias("id"))
    posts = (
        pl.scan_parquet(paths.posts_glob)
        .select("id", "score", "created_at", "rating", "media_type", "file_size", "tags")
        .join(wanted.lazy(), on="id", how="semi")
        .collect(engine="streaming")
    )
    cancel.check()
    joined = members.join(posts.drop("tags"), left_on="post_id", right_on="id", how="inner")
    numbers = joined.group_by("pool_id").agg(
        pl.len().cast(pl.UInt32).alias("present_count"),
        pl.col("score").median().alias("median_score"),
        pl.col("score").mean().alias("mean_score"),
        pl.col("created_at").min().alias("min_date"),
        pl.col("created_at").max().alias("max_date"),
        _mode("rating").alias("dominant_rating"),
        _mode("media_type").alias("dominant_media"),
        pl.col("file_size").cast(pl.UInt64).sum().alias("total_bytes"),
    )

    tags_by_post = posts.select(pl.col("id").alias("post_id"), "tags")
    not_topical = [site.category_code(c) for c in site.non_topical]
    vocab = pl.read_parquet(paths.tags, columns=["local_id", "category"])
    excluded = vocab.filter(pl.col("category").is_in([*not_topical, schema.RATING_CATEGORY]))[
        "local_id"
    ]
    pool_ids = pools["id"]
    top: list[pl.DataFrame] = []
    for start in range(0, pool_ids.len(), _STATS_CHUNK):
        cancel.check()
        chunk = pool_ids.slice(start, _STATS_CHUNK)
        pairs = (
            members.filter(pl.col("pool_id").is_in(chunk.implode()))
            .join(tags_by_post, on="post_id", how="inner")
            .select("pool_id", pl.col("tags").alias("tag"))
            .explode("tag", empty_as_null=False)
            .drop_nulls("tag")
            .filter(~pl.col("tag").is_in(excluded.implode()))
            .group_by("pool_id", "tag")
            .len()
            # Ties broken by tag id -- ids run from common to rare, so the more
            # widely used tag wins -- which keeps the list stable between builds.
            .sort(["pool_id", "len", "tag"], descending=[False, True, False])
            .group_by("pool_id", maintain_order=True)
            .agg(pl.col("tag").head(TOP_TAGS).alias("top_tags"))
        )
        top.append(pairs)
    top_frame = (
        pl.concat(top)
        if top
        else pl.DataFrame(schema={"pool_id": pl.UInt32, "top_tags": pl.List(pl.UInt32)})
    )

    return (
        pools.select(pl.col("id").alias("pool_id"))
        .join(numbers, on="pool_id", how="left")
        .join(top_frame, on="pool_id", how="left")
        .with_columns(
            pl.col("present_count").fill_null(0),
            pl.col("total_bytes").fill_null(0),
            pl.col("top_tags").fill_null(pl.lit([], dtype=pl.List(pl.UInt32))),
        )
        .sort("pool_id")
    )


# ------------------------------------------------------------------- the index


def name_tokens(expr: pl.Expr) -> pl.Expr:
    """A pool name as space-separated lower-case words.

    Pool names are underscore-joined and may contain ``/`` and camel case
    (``My_Pool_by_Tom/Fun_Circle``, ``FunCircle``), so all three are boundaries. What a
    person half-remembers is the words, not the punctuation between them.
    """
    return (
        expr.str.replace_all(r"([a-z0-9])([A-Z])", "${1} ${2}")
        .str.to_lowercase()
        .str.replace_all(r"[^\p{L}\p{N}]+", " ")
        .str.strip_chars()
    )


class PoolIndex:
    """Lookups over a database's pool tables, which are read on first use. A workspace's
    is ``ws.pools``.

    Making one reads nothing. A workspace with no pools export, or one that never
    asks about pools, pays nothing for it.
    """

    def __init__(self, paths: DbPaths, *, site_has_pools: bool = True, site: str = "") -> None:
        self.paths = paths
        self.site_has_pools = site_has_pools
        self.site = site
        self._pools: pl.DataFrame | None = None
        self._members: pl.DataFrame | None = None

    def __repr__(self) -> str:
        state = "loaded" if self._pools is not None else "not loaded"
        return f"<PoolIndex {self.paths.pools} ({state})>"

    @property
    def built(self) -> bool:
        """Whether the pool tables have been built."""
        return all(
            p.exists() for p in (self.paths.pools, self.paths.pool_members, self.paths.pool_stats)
        )

    def _require(self) -> None:
        if not self.site_has_pools:
            raise PoolsNotBuiltError(
                msg(
                    "{site} has no pools export, so there are no pools to ask about",
                    site=self.site or "this site",
                ),
                root=str(self.paths.root),
                patterns=(),
            )
        if not self.built:
            raise PoolsNotBuiltError(
                msg(
                    "the pools database is not built; place a pools-*.csv.gz export under the workspace and run 'boorulab db build'"
                ),
                root=str(self.paths.root),
                patterns=("pools.parquet", "pool_members.parquet", "pool_stats.parquet"),
            )

    @property
    def frame(self) -> pl.DataFrame:
        """Every pool with its statistics and a column to search by. It is the table a
        pool query filters."""
        if self._pools is None:
            self._require()
            pools = pl.read_parquet(self.paths.pools).drop("post_ids")
            stats = pl.read_parquet(self.paths.pool_stats)
            self._pools = pools.join(
                stats, left_on="id", right_on="pool_id", how="left"
            ).with_columns(name_tokens(pl.col("name")).alias("name_words"))
        return self._pools

    @property
    def members(self) -> pl.DataFrame:
        """``(post_id, pool_id, position)`` for every post in a pool."""
        if self._members is None:
            self._require()
            self._members = pl.read_parquet(self.paths.pool_members)
        return self._members

    def __len__(self) -> int:
        return self.frame.height

    # -- lookups -----------------------------------------------------------------

    def by_id(self, pool_id: int) -> dict[str, Any] | None:
        """The pool whose id is ``pool_id``, as a dict, or None when there is none."""
        rows = self.frame.filter(pl.col("id") == pool_id)
        return rows.row(0, named=True) if rows.height else None

    def by_name(self, name: str) -> dict[str, Any] | None:
        """The pool with exactly this name, as a dict, or None. Case is ignored, and a
        space counts as an underscore."""
        key = name.strip().replace(" ", "_").lower()
        rows = self.frame.filter(pl.col("name").str.to_lowercase() == key)
        return rows.row(0, named=True) if rows.height else None

    def resolve(self, names_or_ids: Iterable[int | str]) -> list[int]:
        """The pool ids for a mix of ids and exact names, in the order given.

        An unknown name raises a :class:`ConfigError` that names the closest real
        ones. A typo is then caught before a query matches nothing.
        """
        out: list[int] = []
        for item in names_or_ids:
            if isinstance(item, int) or (isinstance(item, str) and item.strip().isdigit()):
                pool_id = int(item)
                if self.by_id(pool_id) is None:
                    raise ConfigError(
                        msg("no pool with id {pool_id}", pool_id=pool_id),
                        field_path=("pools",),
                        input_value=item,
                    )
                out.append(pool_id)
                continue
            row = self.by_name(str(item))
            if row is None:
                close = self.search(str(item), limit=3)
                hint = (
                    f"; did you mean {', '.join(repr(n) for n in close['name'])}?"
                    if close.height
                    else ""
                )
                raise ConfigError(
                    msg("no pool named {item!r}{hint}", item=item, hint=hint),
                    field_path=("pools",),
                    input_value=item,
                )
            out.append(int(row["id"]))
        return list(dict.fromkeys(out))

    def search(self, text: str, *, limit: int | None = 25) -> pl.DataFrame:
        """Pools whose name contains every word of ``text``, in any order.

        ``"fun circle"`` finds ``My_Pool_by_Tom/Fun_Circle``. Each word matches the
        start of a word in the name, so ``"circ"`` works and ``"ircle"`` does not.
        The pools with the most posts come first.

        ``limit`` is the most to give, and ``limit=None`` gives them all.
        """
        words = [w for w in re.split(r"[^\w]+", text.lower()) if w]
        if not words:
            return self.frame.head(0)
        hit = pl.lit(True)
        for word in words:
            hit = hit & pl.col("name_words").str.contains(r"(?:^| )" + re.escape(word))
        found = self.frame.filter(hit).sort(["present_count", "id"], descending=[True, False])
        return found.head(limit) if limit else found

    def top(
        self,
        by: str = "present_count",
        *,
        category: str | None = None,
        limit: int = 50,
        descending: bool = True,
    ) -> pl.DataFrame:
        """The leading pools by the column ``by``, such as post count, median score, how
        recent, or size. ``category`` keeps one category's pools, and
        ``descending=False`` gives the lowest first.

        ``limit`` is the most to give.

        A column that pools cannot be ranked by raises a ConfigError.
        """
        if by not in self.frame.columns:
            raise ConfigError(
                msg("cannot rank pools by {by!r}", by=by), field_path=("by",), input_value=by
            )
        frame = self.frame
        if category:
            frame = frame.filter(pl.col("category") == category)
        return frame.sort(by, descending=descending, nulls_last=True).head(limit)

    def member_ids(self, pool_ids: Iterable[int]) -> pl.Series:
        """The id of every post in these pools."""
        wanted = list(pool_ids)
        return self.members.filter(pl.col("pool_id").is_in(wanted))["post_id"].unique()

    def positions(self, pool_ids: Iterable[int]) -> pl.DataFrame:
        """``(id, pool_id, pool, pool_rank, pool_position)`` for the posts of these
        pools.

        A post in two of them takes the first pool in the order given, so a selection
        has one position for each post. ``pool_rank`` is that order.
        ``sort_by="pool_order"`` sorts on it before the page number.
        """
        wanted = list(pool_ids)
        rank = pl.DataFrame(
            {"pool_id": wanted, "pool_rank": list(range(len(wanted)))},
            schema={"pool_id": pl.UInt32, "pool_rank": pl.UInt32},
        )
        names = self.frame.select(pl.col("id").alias("pool_id"), pl.col("name").alias("pool"))
        return (
            self.members.join(rank, on="pool_id", how="inner")
            .sort(["post_id", "pool_rank"])
            .unique(subset=["post_id"], keep="first", maintain_order=True)
            .join(names, on="pool_id", how="left")
            .select(
                pl.col("post_id").alias("id"),
                "pool_id",
                "pool",
                "pool_rank",
                pl.col("position").alias("pool_position"),
            )
        )

    def pools_for(self, post_id: int) -> pl.DataFrame:
        """The pools a post belongs to, with its page number in each."""
        hits = self.members.filter(pl.col("post_id") == post_id)
        return (
            hits.join(self.frame, left_on="pool_id", right_on="id", how="inner")
            .select(
                pl.col("pool_id").alias("id"),
                "name",
                "category",
                "position",
                "post_count",
                "present_count",
            )
            .sort("id")
        )


__all__ = ["PoolIndex", "build_pools_parquet", "name_tokens", "TOP_TAGS"]
