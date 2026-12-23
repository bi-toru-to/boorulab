"""Shaping several databases' merged selection as one: "at most 3 per artist" counted
over every site's pictures together, rather than each site's on its own.

A shaping step (:mod:`boorulab.shaping`) reads a site's own columns: its tag ids, its
rating codes, its post and parent ids. Across sites those don't compare -- tag 12 is a
different tag on each, and post 3 a different post. So the merged selection is put into
one space first, as the home site (the one the search is written for) would have it:

* **tags** by name and category -- the category named as the home site names its own,
  so ``artist`` groups every site's artists, and a tag of the same name in another
  category stays another tag. A category the home site lacks keeps its own name, but
  can't be grouped by, since a step names groups in the home site's words;
* **ratings** by meaning, through the shared scale, as a search translates them;
* **post and parent ids** kept apart by site.

Then every step runs once, in order, as on one site, and the pictures it keeps stay in
the merged order. Steps that work on one site's pools (``needs``) can't run here.

Only what the steps read is held: the merged posts' ids, scores, dates, sizes, ratings,
media, extensions and parents -- and of their tags, only those in the categories the
built-in steps group by (an artist cap reads the artists, a year cap no tags at all);
another step, an extension's, gets every tag.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import polars as pl

from .errors import ConfigError
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .catalog import Catalog
    from .options.query import QueryBase

__all__ = ["MergedVocab", "shape_together", "unshaped"]

#: A merged post's id: its database's place in the catalog above these bits, its own id
#: below. Post ids stay far under 2**40.
_SITE_BITS = 40
_OWN = (1 << _SITE_BITS) - 1
#: What a shaping step can read of a post, where a site has it.
_COLUMNS = (
    "id",
    "created_at",
    "score",
    "fav_count",
    "file_size",
    "rating",
    "media_type",
    "file_ext",
    "parent_id",
    "tags",
)


class MergedVocab:
    """Several sites' tags in one id space, for a shaping step's groupings: one id per
    tag name and category, the category coded as the home site codes its own."""

    def __init__(self, table: pl.DataFrame) -> None:
        self._table = table

    def ids_in_categories(self, categories: set[int]) -> set[int]:
        """The merged ids of the tags in these categories."""
        hits = self._table.filter(pl.col("code").is_in(sorted(categories)))
        return {int(i) for i in hits["gid"]}


def unshaped(query: QueryBase) -> QueryBase:
    """``query`` without its shaping steps and ``top_n``, as each site is asked it when
    the steps run on the merged selection: both then apply to it as a whole."""
    if not query.shape and query.top_n is None:
        return query
    data = query.model_dump()
    data.update(shape=(), top_n=None)
    return type(query).model_validate(data)


def shape_together(catalog: Catalog, rows: pl.DataFrame, query: QueryBase) -> pl.DataFrame:
    """``rows`` (``db``, ``id``, in the merged order) shaped by ``query``'s steps as one
    selection, then cut to its ``top_n``: the rows kept, in their order."""
    from .registry import FilterContext
    from .shaping import SHAPERS

    if query.shape and rows.height:
        for index, step in enumerate(query.shape):
            spec = SHAPERS.get(step.op)
            if spec.needs:
                raise ConfigError(
                    msg(
                        "{step} works on one site's {needs}, so it can't shape several sites together; shape each site on its own for it",
                        step=step.op,
                        needs=", ".join(sorted(spec.needs)),
                    ),
                    field_path=("shape", index),
                    input_value=step.op,
                )
        home_site = catalog.workspaces[catalog.home].site
        merged, vocab = _merged_posts(catalog, rows, _tag_categories(query.shape, home_site))
        ctx = FilterContext(vocab=vocab, site=catalog.workspaces[catalog.home].site)
        frame = merged.lazy()
        for step in query.shape:
            frame = SHAPERS.get(step.op).apply(frame, step, ctx)
        kept = frame.select("id").collect()["id"]
        dbs = list(catalog.workspaces)
        chosen = pl.DataFrame(
            {
                "db": (kept // (_OWN + 1)).replace_strict(
                    list(range(len(dbs))), dbs, return_dtype=pl.String
                ),
                "id": kept % (_OWN + 1),
            }
        )
        rows = rows.join(chosen, on=["db", "id"], how="semi", maintain_order="left")
    if query.top_n is not None:
        rows = rows.head(query.top_n)
    return rows


#: The built-in steps, whose groupings say which tags they read.
_BUILT_IN = frozenset({"limit_per", "min_group_size", "top_percent"})


def _tag_categories(shape: Any, home: Any) -> set[str] | None:
    """The tag categories the steps group by, as the home site names them: none for a
    year or rating cap, ``None`` (every tag) for a step that isn't built in."""
    from .shaping import find_grouping

    wanted: set[str] = set()
    for step in shape:
        if step.op not in _BUILT_IN:
            return None
        for key in ("group", "within"):
            name = getattr(step, key, None)
            if name:
                grouping = find_grouping(name, home)
                if grouping.multi:
                    wanted.add(grouping.category)
    return wanted


def _merged_posts(
    catalog: Catalog, rows: pl.DataFrame, categories: set[str] | None
) -> tuple[pl.DataFrame, MergedVocab]:
    """The posts ``rows`` name, every site's in one frame and one space, with the tags
    of ``categories`` (every tag for None)."""
    home = catalog.workspaces[catalog.home].site
    codes = home.category_codes()
    others: dict[str, int] = {}

    def code_of(name: str) -> int:
        """The home site's code for a category name; a new one past its own for a
        category it lacks."""
        if name in codes:
            return codes[name]
        return others.setdefault(name, max(codes.values(), default=0) + 1 + len(others))

    table = pl.DataFrame(schema={"name": pl.String, "code": pl.Int64, "gid": pl.UInt32})
    frames = []
    for index, (db, ws) in enumerate(catalog.workspaces.items()):
        ids = rows.filter(pl.col("db") == db)["id"].cast(pl.Int64)
        if ids.is_empty():
            continue
        site = ws.site
        lazy = ws.scan().filter(pl.col("id").cast(pl.Int64).is_in(ids.implode()))
        present = lazy.collect_schema().names()
        wanted = [c for c in _COLUMNS if c in present and (c != "tags" or categories != set())]
        if categories and "tags" in wanted:
            # Only the tags a step groups by, cut before collecting: an artist cap holds
            # a post's one or two artists, not its forty tags.
            codes_here = site.category_codes()
            keep = sorted(
                ws.vocab.ids_in_categories({codes_here[c] for c in categories if c in codes_here})
            )
            lazy = lazy.with_columns(
                pl.col("tags").list.eval(pl.element().filter(pl.element().is_in(keep)))
            )
        frame = lazy.select(wanted).collect()
        if "tags" in frame.columns:
            frame, table = _merged_tags(frame, ws.vocab, site, table, code_of)
        if "rating" in frame.columns:
            frame = frame.with_columns(_home_rating(site, home))
        offset = index << _SITE_BITS
        frame = frame.with_columns(
            (pl.col("id").cast(pl.Int64) + offset).alias("id"),
            *(
                [(pl.col("parent_id").cast(pl.Int64) + offset).alias("parent_id")]
                if "parent_id" in frame.columns
                else []
            ),
        )
        frames.append(frame)
    return pl.concat(frames, how="diagonal_relaxed"), MergedVocab(table)


def _merged_tags(
    frame: pl.DataFrame, vocab: Any, site: Any, table: pl.DataFrame, code_of: Any
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``frame``'s tags as merged ids, the merged table grown by the tags it adds."""
    used = frame.select(
        pl.col("tags").explode(empty_as_null=False).drop_nulls().unique()
    ).to_series()
    names = site.category_names()
    local = pl.DataFrame(
        {
            "local": used,
            "name": vocab.names.gather(used),
            "code": [code_of(names.get(int(c), str(c))) for c in vocab.categories.gather(used)],
        },
        schema_overrides={"code": pl.Int64},
    )
    new = (
        local.select("name", "code")
        .join(table.select("name", "code"), on=["name", "code"], how="anti")
        .unique(maintain_order=True)
    )
    table = pl.concat(
        [
            table,
            new.with_columns((pl.int_range(pl.len()) + table.height).cast(pl.UInt32).alias("gid")),
        ]
    )
    mapping = local.join(table, on=["name", "code"]).select("local", "gid")
    merged = frame.with_columns(
        pl.col("tags").list.eval(
            pl.element().replace_strict(
                mapping["local"].to_list(), mapping["gid"].to_list(), return_dtype=pl.UInt32
            )
        )
    )
    return merged, table


def _home_rating(site: Any, home: Any) -> pl.Expr:
    """A site's rating codes as the home site's, by the shared scale; null for a rating
    the home site has no equal of."""
    if site.name == home.name:
        return pl.col("rating").cast(pl.String)
    level = {h: home.rating_level(h) for h in home.rating_codes()}
    to_home = {
        code: next((h for h, lv in level.items() if lv == site.rating_level(code)), None)
        for code in site.rating_codes()
    }
    return (
        pl.col("rating")
        .cast(pl.String)
        .replace_strict(to_home, default=None, return_dtype=pl.String)
        .alias("rating")
    )
