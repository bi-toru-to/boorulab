"""Associated tags: what typically goes with a selection, beyond what is common anyway.

"Which tags go with this character?" is not "which tags are frequent in its posts":
``solo`` and ``hi_res`` are frequent everywhere. A tag is *associated* with a
selection when it is much more common there than across the site: its **lift** is the
share of the selection's posts that carry it, over the share of all posts that do.

Ranking by lift alone favours tags seen twice; ranking by share alone favours the tags
that are everywhere. The score is ``share * ln(lift)`` -- a tag's contribution to how
far the selection's tags diverge from the site's -- which puts first the tags that are
both common in the selection and characteristic of it. ``min_posts`` and ``min_share``
set a floor under the noise, and every column is returned, so a GUI can sort by any.

Bounded memory: a selection larger than ``sample`` is reduced to a deterministic sample
before its tags are counted (:func:`sample_tags`), which reads only the ``id`` and
``tags`` columns.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Iterable

import polars as pl

from . import tagframe

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab

#: Posts a selection is sampled down to before its tags are counted. A tag on 2% of a
#: selection appears about 400 times in a sample this size -- plenty to rank on.
DEFAULT_SAMPLE = 20_000


def sample_tags(
    frame: pl.LazyFrame, size: int, sample: int = DEFAULT_SAMPLE, seed: int = 0
) -> pl.DataFrame:
    """The ``tags`` of about ``sample`` posts of a lazy selection of ``size`` posts.

    One post in ``k``, chosen by a seeded hash of its id
    (:func:`~boorulab.engine.shuffle_key`), so the same selection always gives the same
    sample and nothing but two narrow columns is read.
    """
    from .engine import shuffle_key

    narrow = frame.select("id", "tags")
    if size > sample > 0:
        step = math.ceil(size / sample)
        narrow = narrow.filter(shuffle_key(pl.col("id"), seed) % step == 0)
    return narrow.select("tags").collect()


def tag_counts(tags: pl.DataFrame, vocab: TagVocab) -> pl.DataFrame:
    """``(name, tag_id, count)`` for the posts in ``tags``, commonest first -- the
    shape :meth:`PostSet.tag_counts` returns, for a sample."""
    counts = tagframe.counts(tags).sort(["count", "tag_id"], descending=[True, False])
    return counts.with_columns(tagframe.names(counts["tag_id"], vocab).alias("name")).select(
        "name", "tag_id", "count"
    )


def estimated(counts: pl.DataFrame, posts: int, sampled: int) -> pl.DataFrame:
    """``counts`` (a ``count`` per tag, in a sample of ``sampled`` posts) with ``share`` (of
    the sample) and ``estimate`` (of all ``posts``). In 64 bits: a count is 32-bit, and
    20,000 of them times 400,000 posts is past what 32 bits hold."""
    size = max(sampled, 1)
    return counts.with_columns(
        (pl.col("count") / size).alias("share"),
        (pl.col("count").cast(pl.Float64) * posts / size).round().cast(pl.Int64).alias("estimate"),
    )


def associated_tags(
    tags: pl.DataFrame,
    vocab: TagVocab,
    *,
    total_posts: int,
    n: int = 30,
    min_posts: int = 3,
    min_share: float = 0.02,
    category: str | Iterable[str] | None = None,
    exclude: Iterable[int] = (),
) -> pl.DataFrame:
    """The tags most characteristic of the posts in ``tags`` (a frame with a ``tags``
    column), best first.

    Columns: ``name``, ``category``, ``count`` (posts in the selection),
    ``share`` (of the selection), ``site_share`` (of all ``total_posts``), ``lift``
    and ``score``. ``category`` keeps one category or several, by the site's names;
    ``exclude`` drops tag ids -- the ones that defined the selection.
    """
    from .sites import site_of

    site = site_of(vocab)
    size = tags.height
    empty = pl.DataFrame(
        schema={
            "name": pl.String,
            "category": pl.String,
            "count": pl.UInt32,
            "share": pl.Float64,
            "site_share": pl.Float64,
            "lift": pl.Float64,
            "score": pl.Float64,
        }
    )
    if size == 0 or total_posts <= 0:
        return empty
    counts = tagframe.counts(tags)
    if category is not None:
        names = [category] if isinstance(category, str) else list(category)
        codes = [site.category_code(name) for name in names]
        counts = counts.filter(vocab.categories.gather(counts["tag_id"]).is_in(codes))
    dropped = sorted({int(i) for i in exclude})
    if dropped:
        counts = counts.filter(~pl.col("tag_id").is_in(dropped))
    if counts.is_empty():
        return empty
    ids = counts["tag_id"]
    category_names = site.category_names()
    ranked = (
        counts.with_columns(
            tagframe.names(ids, vocab).alias("name"),
            vocab.categories.gather(ids)
            .replace_strict(category_names, default="?", return_dtype=pl.String)
            .alias("category"),
            (pl.col("count") / size).alias("share"),
            # Capped at 1: a tag's count is site-wide, and a database built from part of
            # a site holds fewer posts than the site.
            (vocab.post_counts.gather(ids).cast(pl.Float64).clip(lower_bound=1) / total_posts)
            .clip(upper_bound=1.0)
            .alias("site_share"),
        )
        .with_columns(
            (pl.col("share") / pl.col("site_share")).alias("lift"),
        )
        .filter(
            (pl.col("count") >= min_posts) & (pl.col("share") >= min_share) & (pl.col("lift") > 1)
        )
        .with_columns(
            (pl.col("share") * pl.col("lift").log()).alias("score"),
        )
    )
    return (
        ranked.sort(["score", "count"], descending=True)
        .head(n)
        .select(
            "name",
            "category",
            pl.col("count").cast(pl.UInt32),
            "share",
            "site_share",
            "lift",
            "score",
        )
    )


__all__ = ["DEFAULT_SAMPLE", "associated_tags", "estimated", "sample_tags", "tag_counts"]
