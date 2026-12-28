"""What a selection is made of: ratings, media, file types, years, scores and size.

The numbers a stats view and a save plan show before anything is fetched. Every count
is an aggregate over a few narrow columns, run in one streaming pass, so memory follows
the number of groups -- a handful of ratings, a few dozen years -- not the number of
posts: the whole e621 catalogue costs what a hundred posts do. Several databases searched
together are measured as their count counts them (:func:`merged_stats`).
"""

from __future__ import annotations

from itertools import pairwise

from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .catalog import Catalog
    from .options.query import QueryBase
    from .workspace import Workspace

__all__ = ["SCORE_BREAKS", "merged_stats", "selection_stats"]

#: Score bands: booru scores are long-tailed, so the bands widen as they rise.
SCORE_BREAKS = (-1, 0, 9, 24, 49, 99, 249, 499, 999)


def _bands(breaks: tuple[int, ...]) -> list[str]:
    labels = [f"< {breaks[0] + 1}"]
    for low, high in pairwise(breaks):
        labels.append(str(high) if high == low + 1 else f"{low + 1}–{high}")
    labels.append(f"≥ {breaks[-1] + 1}")
    return labels


def _banded(expr: pl.Expr, breaks: tuple[int, ...], labels: list[str]) -> pl.Expr:
    """``expr`` in bands closed on the right. polars 2 renamed ``cut`` to
    ``bin_intervals``, closed on the left unless told otherwise."""
    if hasattr(pl.Expr, "bin_intervals"):
        # polars 2 only: the stubs of an older polars do not have it, a newer one's do.
        return expr.bin_intervals(list(breaks), labels=labels, right_closed=True)  # type: ignore[attr-defined, unused-ignore]
    return expr.cut(list(breaks), labels=labels)


def _rows(frame: pl.DataFrame, key: str) -> list[dict[str, Any]]:
    return [{"name": row[key], "count": int(row["count"])} for row in frame.iter_rows(named=True)]


def selection_stats(ws: Workspace, query: QueryBase) -> dict[str, Any]:
    """Counts by rating, media and file type, by upload year and by score band, plus
    the selection's total bytes, for the posts ``query`` selects in ``ws``.

    Ratings use the site's names. A selection with ``top_n`` or shaping is measured as
    selected; a plain filter is measured without ordering, which cannot change a count.
    """
    return _measure(ws, _selection(ws, query))


def _selection(ws: Workspace, query: QueryBase) -> pl.LazyFrame:
    """The posts ``query`` selects in ``ws``, lazily, as :func:`selection_stats` measures them."""
    from .collect import lazy_select
    from .engine import validate

    ctx = ws.context(query)
    validate(query, ctx)
    selected = lazy_select(ws.scan(), query, ctx, ordered=bool(query.top_n))
    return selected.head(query.top_n) if query.top_n else selected


def _measure(ws: Workspace, selected: pl.LazyFrame) -> dict[str, Any]:
    """:func:`selection_stats`' counts of ``selected``, posts of ``ws``."""
    site = ws.site
    columns = set(ws.scan().collect_schema().names())
    media = pl.col("media_type") if "media_type" in columns else site.media_expr()
    names = site.rating_names()
    frames = {
        "ratings": selected.group_by(pl.col("rating").replace(names).alias("name")).len("count"),
        "media": selected.group_by(media.alias("name")).len("count"),
        "ext": selected.group_by(pl.col("file_ext").alias("name")).len("count"),
        "totals": selected.select(
            pl.len().alias("posts"),
            (
                pl.col("file_size").cast(pl.Int64).sum()
                if "file_size" in columns
                else pl.lit(None, pl.Int64)
            ).alias("bytes"),
            (pl.col("file_size").null_count() if "file_size" in columns else pl.len()).alias(
                "unsized"
            ),
        ),
    }
    if "created_at" in columns:
        frames["years"] = selected.group_by(pl.col("created_at").dt.year().alias("name")).len(
            "count"
        )
    if "score" in columns:
        frames["score"] = selected.group_by(
            _banded(pl.col("score"), SCORE_BREAKS, _bands(SCORE_BREAKS)).alias("name")
        ).len("count")
    collected = pl.collect_all(list(frames.values()), engine="streaming")
    results = dict(zip(frames, collected, strict=True))
    totals = results.pop("totals").row(0, named=True)
    out: dict[str, Any] = {
        "posts": int(totals["posts"]),
        "bytes": None if totals["bytes"] is None else int(totals["bytes"]),
        "unsized": int(totals["unsized"]),  # posts the site gives no file size for
    }
    order = {code: i for i, code in enumerate(site.rating_codes())}
    rank = {names.get(code, code): i for code, i in order.items()}
    out["ratings"] = sorted(
        _rows(results["ratings"], "name"), key=lambda r: (rank.get(r["name"], 99), str(r["name"]))
    )
    for key in ("media", "ext"):
        out[key] = sorted(_rows(results[key], "name"), key=lambda r: (-r["count"], str(r["name"])))
    if "years" in results:
        out["years"] = sorted(_rows(results["years"], "name"), key=lambda r: r["name"] or 0)
    if "score" in results:
        bands = {
            r["name"]: r["count"]
            for r in _rows(results["score"].with_columns(pl.col("name").cast(pl.String)), "name")
        }
        out["score"] = [
            {"name": label, "count": bands.get(label, 0)} for label in _bands(SCORE_BREAKS)
        ]
    return out


def merged_stats(
    catalog: Catalog,
    query: QueryBase,
    *,
    combine: str = "any",
    prefer: str = "order",
    shape_across: bool = True,
) -> dict[str, Any]:
    """:func:`selection_stats` of several databases searched together, counted as their
    combined count counts them (:meth:`~boorulab.catalog.Catalog.combined_count`): each
    picture once, measured on the post the save takes it from
    (:meth:`~boorulab.catalog.Catalog.assign`). Where the sites select too many to
    compare, that count is each site's own added up, and so are these: ``apart`` is then
    True, and a picture several sites hold is counted on each.

    ``sites`` says how many posts each database gives. Ratings keep each site's names;
    where the sites name them differently, each says its database: ``safe (e621)``.
    """
    apart = catalog.combined_count(query, combine, prefer=prefer, shape_across=shape_across) is None
    parts: list[tuple[str, Workspace, pl.LazyFrame]] = []
    if apart:
        for db, ws in catalog.workspaces.items():
            asked = catalog.translate(query, db)
            if asked.query is not None and not asked.empty:
                parts.append((db, ws, _selection(ws, asked.query)))
    else:
        found = catalog.assign(
            query, combine=combine, ordered=False, prefer=prefer, shape_across=shape_across
        )
        for db, ws in catalog.workspaces.items():
            ids = found.ids(db)
            if ids.len():
                parts.append((db, ws, ws.scan().filter(pl.col("id").is_in(ids.implode()))))
    measured = [(db, ws, _measure(ws, selected)) for db, ws, selected in parts]
    out = _added(measured)
    out["sites"] = {db: 0 for db in catalog.workspaces} | {db: m["posts"] for db, _, m in measured}
    out["apart"] = apart
    return out


def _added(measured: list[tuple[str, Workspace, dict[str, Any]]]) -> dict[str, Any]:
    """Several databases' :func:`_measure` as one: counts of the same name added up."""
    sizes = [m["bytes"] for _, _, m in measured if m["bytes"] is not None]
    out: dict[str, Any] = {
        "posts": sum(m["posts"] for _, _, m in measured),
        "bytes": sum(sizes) if sizes or not measured else None,
        "unsized": sum(m["unsized"] for _, _, m in measured),
    }
    # Two sites' "questionable" need not mean the same: said apart unless the sites agree.
    vocabularies = {tuple(ws.site.rating_names().items()) for _, ws, _ in measured}
    ratings: dict[str, int] = {}
    for db, _, m in measured:
        for row in m["ratings"]:
            name = row["name"] if len(vocabularies) <= 1 else f"{row['name']} ({db})"
            ratings[name] = ratings.get(name, 0) + row["count"]
    out["ratings"] = [{"name": name, "count": n} for name, n in ratings.items()]
    for key in ("media", "ext", "years", "score"):
        if not any(key in m for _, _, m in measured):
            continue
        counts: dict[Any, int] = {}
        for _, _, m in measured:
            for row in m.get(key, ()):
                counts[row["name"]] = counts.get(row["name"], 0) + row["count"]
        rows = [{"name": name, "count": n} for name, n in counts.items()]
        if key in ("media", "ext"):
            rows.sort(key=lambda r: (-r["count"], str(r["name"])))
        elif key == "years":
            rows.sort(key=lambda r: r["name"] or 0)
        out[key] = rows  # score: every part lists every band, in order
    return out
