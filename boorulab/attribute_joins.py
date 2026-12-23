"""The post attributes found by a join rather than per row: a post's tags in a
category (``artist``, ``characters``) and the pools it is in (``pools``). Each gives one
row per post id, which :func:`boorulab.attributes.resolve` joins onto the posts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .attributes import AttributeSpec
    from .db.tags import TagVocab

__all__ = ["pool_names", "tag_columns"]


def tag_columns(frame: pl.DataFrame, specs: list[AttributeSpec], vocab: TagVocab) -> pl.LazyFrame:
    """One row per post id carrying every requested tag attribute.

    One explode serves them all. The category of each pair is found by gathering from
    the vocabulary's category series by position, and pairs outside the wanted
    categories are dropped *before* names are looked up, so only the handful of
    artist or character tags on each post ever becomes a string.

    Rarest is the largest local id: ids are assigned by descending site-wide
    ``post_count``, so the maximum is the least-used tag without consulting the
    counts at all.
    """
    from . import tagframe
    from .sites import site_of

    site = site_of(vocab)
    code = {s.name: site.category_code(s.category, field_path=(s.name,)) for s in specs}
    codes = sorted(set(code.values()))
    pairs = (
        tagframe.pairs(frame.select("id", "tags"), keep=("id",))
        .drop_nulls("tag")
        .with_columns(pl.lit(vocab.categories).gather(pl.col("tag")).alias("_cat"))
        .filter(pl.col("_cat").is_in(codes))
        .with_columns(pl.lit(vocab.names).gather(pl.col("tag")).alias("_name"))
    )
    aggs = []
    for spec in specs:
        in_cat = pl.col("_cat") == code[spec.name]
        skipped = [i for i in map(vocab.id_of, sorted(spec.exclude_tags)) if i is not None]
        if skipped:
            in_cat = in_cat & ~pl.col("tag").is_in(skipped)
        if spec.pick == "rarest":
            aggs.append(
                pl.col("_name")
                .filter(in_cat)
                .sort_by(pl.col("tag").filter(in_cat))
                .last()
                .alias(f"__tag_{spec.name}")
            )
        else:
            aggs.append(pl.col("_name").filter(in_cat).sort().alias(f"__tag_{spec.name}"))
    # A post whose only tags in the category were skipped aggregates to an empty list;
    # make that the same null as a post with none at all.
    lists = [f"__tag_{s.name}" for s in specs if s.pick == "all"]
    return (
        pairs.group_by("id")
        .agg(aggs)
        .with_columns(pl.when(pl.col(c).list.len() > 0).then(pl.col(c)).alias(c) for c in lists)
    )


def pool_names(frame: pl.DataFrame, pools: Any) -> pl.LazyFrame:
    """``(id, __pools)``: each post's pool names, in pool id order; only the posts of
    ``frame`` are looked up."""
    id_type = frame.schema["id"]
    members = pools.members.filter(pl.col("post_id").cast(id_type).is_in(frame["id"].implode()))
    names = pools.frame.select(pl.col("id").alias("pool_id"), "name")
    return (
        members.join(names, on="pool_id", how="inner")
        .sort("pool_id")
        .group_by("post_id", maintain_order=True)
        .agg(pl.col("name").alias("__pools"))
        .select(pl.col("post_id").cast(id_type).alias("id"), "__pools")
        .lazy()
    )
