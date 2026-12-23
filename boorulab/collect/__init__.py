"""Selecting posts.

Two paths, deliberately:

* **Lazy** -- ``count`` and ``preview`` scan the parquet directly, so polars pushes the
  predicates into the scan and skips whole files from their score statistics. Nothing
  is materialised, which is what makes a live "N posts match" figure affordable.
* **Cached** -- ``collect`` materialises, and shares partially-filtered frames between
  queries through :class:`~boorulab.cache.FilterCache`.

Which one is right depends on whether the answer will be reused, so both exist and the
caller picks by calling ``count`` or ``collect``.

:class:`PostSet` takes its set algebra from :mod:`.sets` and its tag statistics from
:mod:`.tagstats`.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..engine import apply_order, apply_scoped, apply_shape, apply_steps, validate
from ..errors import ConfigError
from ..options import QueryBase
from ..registry import FilterContext, FilterStep
from .sets import SetAlgebra
from .tagstats import TagStats
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..workspace import Workspace
    from ..sites.base import Site

#: The key in a saved set's file that maps the tag ids it holds to their names.
_TAG_NAMES_KEY = "boorulab.tag_names"


@dataclass
class PoolSet:
    """A selection of pools read into memory, with their statistics.

    It is to pools what :class:`PostSet` is to posts. ``posts()`` gives the posts of
    those pools, in page order, ready to download.
    """

    df: pl.DataFrame
    query: QueryBase | None = None
    workspace: Workspace | None = None

    def __len__(self) -> int:
        return self.df.height

    def __bool__(self) -> bool:
        return self.df.height > 0

    def __repr__(self) -> str:
        return f"<PoolSet {self.df.height:,} pools>"

    def ids(self) -> list[int]:
        """The pools' ids, in order."""
        return self.df["id"].to_list()

    def names(self) -> list[str]:
        """The pools' names, in order."""
        return self.df["name"].to_list()

    def head(self, n: int = 20) -> PoolSet:
        """The first ``n`` pools."""
        return PoolSet(df=self.df.head(n), query=self.query, workspace=self.workspace)

    def posts(self, query: QueryBase | None = None, **criteria: Any) -> PostSet:
        """The posts of these pools, in pool order and then page order.

        ``query`` or keyword criteria narrow them further, as in "the safe pages that
        score over 100". They go through the ordinary post query and its cache.

        The keyword ``criteria`` are post filters, as ``Query`` takes them.

        A set that has no workspace raises a ConfigError.
        """
        if self.workspace is None:
            raise ConfigError(msg("this PoolSet is not attached to a workspace"))
        from ..options.query import query_model
        from ..registry import POST

        post_query = query_model(POST)  # boorulab.Query itself: one class per filter set

        base = query.model_dump(exclude_none=True) if query is not None else {}
        base.update(criteria)
        base.setdefault("sort_by", "pool_order")
        return self.workspace.collect(post_query(**base, pools=tuple(self.ids())))


@dataclass
class PostSet(SetAlgebra, TagStats):
    """A selection of posts read into memory, with how it was made.

    It carries its query and where it came from, so a later stage can say what it is
    working on. That matters when a download names files after it, and when the posts
    come from pools and have an order to keep.
    """

    df: pl.DataFrame
    query: QueryBase | None = None
    workspace: Workspace | None = None
    origin: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return self.df.height

    def __bool__(self) -> bool:
        return self.df.height > 0

    def __repr__(self) -> str:
        where = f" from {self.origin}" if self.origin else ""
        return f"<PostSet {self.df.height:,} posts{where}>"

    def ids(self) -> list[int]:
        """The posts' ids, in order."""
        return self.df["id"].to_list()

    def md5s(self) -> list[str]:
        """The posts' md5s, in order."""
        return self.df["md5"].to_list()

    # -- links ----------------------------------------------------------------------

    def urls(self, variant: str = "original", *, base_url: str | None = None) -> pl.Series:
        """Each post's file URL in one of the site's CDN variants, such as ``original``,
        ``sample`` or ``preview`` on e621. It is null where the site has no such
        file.

        The URLs are built by the site's rule, as the downloader builds them.
        ``base_url`` points at a mirror.

        ``variant`` names the variant, and is ``original`` by default.
        """
        from ..download import post_urls
        from ..options import CdnLayout

        return post_urls(self.df, CdnLayout(variant=variant, base_url=base_url), site=self._site())

    def thumbnail_urls(self) -> pl.Series:
        """Each post's thumbnail URL, as the site makes it, for a UI to show straight
        from the CDN. It is null where there is none: a Flash post on e621, or every
        post on a site that declares no thumbnail variant."""
        site = self._site()
        if site.cdn.thumbnail is None:
            return self._nulls("url")
        return self.urls(site.cdn.thumbnail)

    def page_urls(self) -> pl.Series:
        """Each post's page on the site, or null if the site names none."""
        site = self._site()
        if site.post_page is None:
            return self._nulls("page")
        from ..site_links import page_expr

        # Selected beside a column, so a template with no field still gives one per post.
        return self.df.select(pl.col("id"), page_expr(site).alias("page"))["page"]

    def _site(self) -> Site:
        from ..sites import site_of

        return site_of(self.workspace)

    def _nulls(self, name: str) -> pl.Series:
        return pl.Series(name, [None] * self.df.height, dtype=pl.String)

    def head(self, n: int = 20) -> PostSet:
        """The first ``n`` posts."""
        return self._derive(self.df.head(n))

    def sample(self, n: int, seed: int | None = None) -> PostSet:
        """``n`` posts at random. Without a seed, one is drawn and kept in the result's
        ``meta["seed"]``, so the same sample can be drawn again.

        For example::

            picked = ws.collect(Query(require="forest")).sample(3, seed=1)
            print(len(picked))  # 3
        """
        seed = secrets.randbits(63) if seed is None else seed
        result = self._derive(self.df.sample(n=min(n, self.df.height), seed=seed))
        result.meta["seed"] = seed
        return result

    def sort_by(self, column: str, *, descending: bool = False) -> PostSet:
        """The posts ordered by ``column``, with unknown values last and ties by id. A
        cut of the top N among equal scores is then the same every time.

        ``descending=True`` puts the highest first.
        """
        if column == "id" or "id" not in self.df.columns:
            return self._derive(self.df.sort(column, descending=descending, nulls_last=True))
        return self._derive(
            self.df.sort([column, "id"], descending=[descending, False], nulls_last=True)
        )

    def refine(self, query: QueryBase) -> PostSet:
        """Filter further, reusing the workspace cache where it can.

        A set that has no workspace raises a ConfigError.
        """
        if self.workspace is None:
            raise ConfigError(
                msg("this PostSet is detached from a workspace; use Workspace.collect()")
            )
        return self.workspace.collect(query, base=self)

    #: Alias reading better on a prefiltered base: ``base.select(q)``.
    select = refine

    # -- set algebra ------------------------------------------------------------
    #
    # A single Query cannot express an arbitrary set expression over tags, and no
    # amount of work on the tag grammar would change that. ``require`` is a positive
    # DNF and ``exclude`` is the negation of another, so both are *monotone*: a
    # negation can never appear inside a disjunction. Enumerated exhaustively over
    # three tags, one Query reaches 100 of the 255 non-empty combinations of the eight
    # Venn regions. "(A and B), or C on its own" is among the 155 it cannot state.
    #
    # Every individual region *is* one Query, though -- require the tags that are in,
    # exclude the ones that are out -- so union closes the gap completely: any of the
    # 255 is a union of at most eight collected sets. That is why these operators
    # exist rather than a richer tag parser. They also compose over anything, not just
    # tags, which a parser could not: "high-scoring videos, plus everything in this
    # pool, minus what I downloaded last week" is three sets and two operators.
    #
    # Matching is on ``id`` alone, so a set that has been sorted or trimmed still
    # combines correctly with one that has not.

    # -- balance primitives ------------------------------------------------------
    #
    # Stratified sampling, multi-label resampling and TF-IDF tag weighting are not
    # features here, deliberately. Each bakes in a policy that belongs to the collection
    # rather than the library, and each would be obsolete the moment the policy
    # changed. What they all actually need is these three primitives plus the group
    # cap and floor -- with which inverse-frequency weighting is one expression in a
    # recipe, and rarest-first quota filling is a short loop over the frequency table.
    # The library holds the mechanism; the recipe holds the policy.

    def sample_weighted(
        self, n: int, weights: pl.Series | pl.Expr | str, *, seed: int | None = None
    ) -> PostSet:
        """Sample ``n`` posts in proportion to ``weights``, each post at most once.

        polars' ``DataFrame.sample`` takes no weights, so this is done here. Each row
        draws a uniform ``u`` and is keyed on ``u ** (1 / w)``, and the ``n`` largest
        keys are kept (the Efraimidis-Spirakis method). The same seed gives the same
        sample.

        Without ``seed`` one is chosen, and it is kept in ``meta["seed"]``.
        """
        import numpy as np

        if self.df.is_empty():
            return self._derive(self.df)

        column = (
            self.df[weights]
            if isinstance(weights, str)
            else (
                self.df.select(weights.alias("_w"))["_w"]
                if isinstance(weights, pl.Expr)
                else weights
            )
        )
        # A non-positive weight would make the key undefined; the floor keeps such a
        # row eligible but vanishingly unlikely, rather than crashing the run.
        w = column.cast(pl.Float64).fill_null(0.0).to_numpy().clip(min=1e-12)
        seed = secrets.randbits(63) if seed is None else seed  # kept: see sample()
        rng = np.random.default_rng(seed)
        keys = rng.random(len(w)) ** (1.0 / w)
        keep = np.argsort(-keys)[: min(n, len(w))]
        result = self._derive(self.df[np.sort(keep)])
        result.meta["seed"] = seed
        return result

    def save(self, path: str | Path) -> Path:
        """Write the selection to a file, so a later run can use it without running the
        query again.

        For example::

            posts.save("picked.parquet")
            again = PostSet.load("picked.parquet", ws)
            print(len(again) == len(posts))  # True

        The file also holds the names of the posts' tags, when the set has a
        workspace. A database numbers its tags again each time it is built, so
        :meth:`load` needs the names to find the same tags in a rebuilt one.
        """
        import json

        from ..paths import ensure_dirs

        metadata = None
        if self.workspace is not None and "tags" in self.df.columns:
            used = self.df["tags"].explode().drop_nulls().unique().sort().to_list()
            vocab = self.workspace.vocab
            names = {str(i): vocab.name_of(i) for i in used}
            metadata = {_TAG_NAMES_KEY: json.dumps(names, ensure_ascii=False)}
        target = Path(path)
        ensure_dirs(target.parent)
        self.df.write_parquet(target, compression="zstd", statistics=True, metadata=metadata)
        return target

    @classmethod
    def load(cls, path: str | Path, workspace: Workspace | None = None) -> PostSet:
        """A set saved with :meth:`save`, read back for ``workspace``.

        With a workspace, each post's tags are found by name in that workspace's
        database, so a set saved before the database was rebuilt keeps its tags. A
        tag that database no longer has is left out, and ``meta["tags_not_found"]``
        names it. A file saved without a workspace, or by an older BooruLab, holds
        no names, and its tags are read as they were saved.
        """
        import json

        df = pl.read_parquet(path)
        meta: dict[str, Any] = {}
        saved = pl.read_parquet_metadata(path).get(_TAG_NAMES_KEY)
        if workspace is not None and saved and "tags" in df.columns:
            names: dict[str, str] = json.loads(saved)
            vocab = workspace.vocab
            old, new, missing = [], [], []
            for old_id, name in names.items():
                new_id = vocab.id_of(name)
                if new_id is None:
                    missing.append(name)
                else:
                    old.append(int(old_id))
                    new.append(new_id)
            dtype = df.schema["tags"]
            df = df.with_columns(
                pl.col("tags")
                .list.eval(
                    pl.element().replace_strict(old, new, default=None, return_dtype=pl.UInt32)
                )
                .list.drop_nulls()
                .cast(dtype)
            )
            if missing:
                meta["tags_not_found"] = sorted(missing)
        return cls(df=df, workspace=workspace, origin=str(path), meta=meta)

    def _derive(self, frame: pl.DataFrame) -> PostSet:
        """A set derived from this one by taking or reordering rows.

        ``steps`` is deliberately dropped. Every caller here -- head, sample, sort_by
        -- returns a subset or a reordering, so carrying the label forward would claim
        the smaller frame is still every row those filters select. That label is a
        cache key, and ``ws.collect(q).head(12)`` fed back as a base is an ordinary
        thing to write.
        """
        meta = {k: v for k, v in self.meta.items() if k != "steps"}
        return PostSet(
            df=frame,
            query=self.query,
            workspace=self.workspace,
            origin=self.origin,
            meta=meta,
        )


def lazy_select(
    base: pl.LazyFrame, query: QueryBase, ctx: FilterContext, *, ordered: bool = True
) -> pl.LazyFrame:
    """Build the lazy plan for a query without running it."""
    from ..engine import attach_pool_positions

    frame = apply_steps(base, query.steps(), ctx)
    frame = apply_scoped(frame, query, ctx)
    frame = apply_shape(frame, query, ctx)
    frame = attach_pool_positions(frame, query, ctx)
    return apply_order(frame, query) if ordered else frame


def count(base: pl.LazyFrame, query: QueryBase, ctx: FilterContext) -> int:
    """How many posts match, without materialising any of them.

    Ordering is skipped: it cannot change a count, and sorting five million rows to
    discard the order would make the interactive case unaffordable. ``top_n`` is
    applied, since a caller asking for the top 500 means 500.
    """
    frame = apply_steps(base, query.steps(), ctx)
    frame = apply_scoped(frame, query, ctx)
    frame = apply_shape(frame, query, ctx)
    total = frame.select(pl.len()).collect().item()
    return min(total, query.top_n) if query.top_n else int(total)


def preview(base: pl.LazyFrame, query: QueryBase, ctx: FilterContext, n: int = 20) -> pl.DataFrame:
    """A first look at the matches, ordered as the query asks."""
    return first_rows(base, lazy_select(base, query, ctx), n)


def first_rows(base: pl.LazyFrame, selected: pl.LazyFrame, n: int, offset: int = 0) -> pl.DataFrame:
    """The first ``n`` rows of ``selected``, a lazy selection over ``base`` -- or, with
    ``offset``, the ``n`` after skipping that many: one page.

    In two steps, so memory follows ``n`` rather than how many posts match: the
    selection is ordered and cut to its first ``n`` ids, reading only the columns its
    filters and ordering need, and then only those ``n`` posts are read whole. Ordering
    the whole rows instead held every column of every match at once -- on the example
    profile's six batches, 200 posts each, a 1.28 GB peak against 0.82 GB this way,
    with the same posts in the same order. Columns the selection adds (a post's place
    in a pool) are carried through the first step.
    """
    head = _narrow(base, selected).slice(offset, n).collect()
    return rows_for(base, head, selected.collect_schema())


def _narrow(base: pl.LazyFrame, selected: pl.LazyFrame) -> pl.LazyFrame:
    """The selection cut to its ids and the columns it adds to the stored ones."""
    stored = set(base.collect_schema().names())
    added = [n for n in selected.collect_schema().names() if n not in stored]
    return selected.select("id", *added)


def ordered_ids(base: pl.LazyFrame, selected: pl.LazyFrame) -> pl.DataFrame:
    """Every match's id, in the selection's order, with any column it adds: what
    paging slices. About 4 bytes a match -- 13 MB for three million posts."""
    return _narrow(base, selected).collect()


def rows_for(base: pl.LazyFrame, head: pl.DataFrame, schema: pl.Schema) -> pl.DataFrame:
    """The whole rows for the ids in ``head``, in ``head``'s order, as ``schema``."""
    if head.is_empty():
        return pl.DataFrame(schema=schema)
    rows = base.filter(pl.col("id").is_in(head["id"].unique().implode())).collect()
    return (
        head.with_row_index("_position")
        .join(rows, on="id", how="left")
        .sort("_position")
        .select(schema.names())
    )


@dataclass
class Page:
    """One page of a query's matches, in its order: what a GUI's grid shows at a time.

    ``total`` is how many posts match in all (None when not asked for). With it a UI
    can say "201-300 of 4,120" and know whether there is a next page.
    """

    posts: PostSet
    offset: int
    limit: int
    total: int | None = None

    @property
    def has_more(self) -> bool:
        """Whether more posts follow this page."""
        if self.total is not None:
            return self.offset + len(self.posts) < self.total
        return len(self.posts) == self.limit

    @property
    def next_offset(self) -> int | None:
        """Where the next page starts, or None after the last."""
        return self.offset + len(self.posts) if self.has_more else None

    def as_dict(self) -> dict[str, Any]:
        """The page as plain data: where it starts, its post ids, and whether more follow."""
        return {
            "offset": self.offset,
            "limit": self.limit,
            "count": len(self.posts),
            "total": self.total,
            "has_more": self.has_more,
            "ids": self.posts.ids(),
        }


def explain_run(base: pl.LazyFrame, query: QueryBase, ctx: FilterContext) -> list[dict[str, Any]]:
    """Apply the steps one at a time, reporting what each one removes.

    More useful than a static plan: it shows which filter is actually doing the work
    and which is costing a pass for nothing, so a slow query can be reordered or a
    pointless predicate dropped.
    """
    validate(query, ctx)
    rows: list[dict[str, Any]] = []
    frame = base
    remaining = frame.select(pl.len()).collect().item()
    rows.append(
        {
            "order": 0,
            "name": "scan",
            "description": f"all {query.entity}s",
            "rows": remaining,
            "removed": 0,
            "cost": 0,
        }
    )

    for index, step in enumerate(query.steps(), start=1):
        frame = frame.filter(_expr_for(step, ctx))
        after = frame.select(pl.len()).collect().item()
        rows.append(
            {
                "order": index,
                "name": step.name,
                "description": step.describe(),
                "rows": after,
                "removed": remaining - after,
                "cost": step.cost,
                "on_missing": step.on_missing,
                "media": sorted(step.spec.media) if step.spec.media else None,
            }
        )
        remaining = after

    for offset, block in enumerate(query.scoped, start=len(rows)):
        from ..engine import scoped_expr

        frame = frame.filter(scoped_expr(block.condition, block.overrides, query.entity, ctx))
        after = frame.select(pl.len()).collect().item()
        rows.append(
            {
                "order": offset,
                "name": "when",
                "description": f"when {block.condition} apply {block.overrides}",
                "rows": after,
                "removed": remaining - after,
                "cost": 500,
            }
        )
        remaining = after

    if query.sort_by:
        kept = min(query.top_n, remaining) if query.top_n else remaining
        rows.append(
            {
                "order": len(rows),
                "name": "sort",
                "description": f"sort by {query.sort_by}"
                + (f", keep {query.top_n}" if query.top_n else ""),
                "rows": kept,
                "removed": remaining - kept,
                "cost": 1000,
            }
        )
    return rows


def _expr_for(step: FilterStep, ctx: FilterContext) -> pl.Expr:
    from ..engine import step_expr

    return step_expr(step, ctx)


def loosest(queries: list[QueryBase]) -> dict[str, Any]:
    """The weakest filter values across a set of queries.

    A prefilter has to keep every row any of the queries could want, so a shared
    minimum takes the smallest bound and a shared set takes the union. Filters where
    that has no meaning -- tag expressions, id lists -- are left out entirely, since
    there is no value that is safely weaker than all of them.
    """
    shared: dict[str, Any] = {}
    if not queries:
        return shared

    minima = (
        "min_score",
        "min_fav_count",
        "min_area",
        "min_file_size",
        "min_duration",
        "min_up_ratio",
        "min_aspect_ratio",
    )
    unions = ("ratings", "extensions", "media")

    for name in minima:
        values = [getattr(q, name, None) for q in queries]
        present = [v for v in values if v is not None]
        if len(present) == len(values):
            shared[name] = min(present)

    for name in unions:
        values = [getattr(q, name, None) for q in queries]
        present = [v for v in values if v is not None]
        if len(present) == len(values):
            merged: set = set()
            for value in present:
                merged |= set(value)
            shared[name] = frozenset(merged)

    return shared
