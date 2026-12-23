"""Turning post tag lists into rows, written once.

Four features need a post's ``tags`` list as one row per (post, tag): within-selection
tag counts, per-post rarity, multi-label grouping, and the tag-file renderer. Three had
already been written separately, each making its own call on the details that decide
correctness and memory -- whether an untagged post yields a null row, and what type a
position column gets. Those decisions now live here, so they cannot drift apart.

Memory discipline, because the pair frame is the largest thing these features build:
only the columns a caller names are carried through the explode, never the whole post
frame. Measured on 89,750 posts, that is 4.7 million pairs; with a string column
carried along it grew resident memory by 472 MB, and narrow it fits comfortably in a
chunk.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

import polars as pl

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab


def pairs(
    frame: pl.DataFrame | pl.LazyFrame,
    *,
    keep: Iterable[str | pl.Expr] = ("id",),
    position: bool = False,
    name: str = "tag",
) -> pl.LazyFrame:
    """One row per (post, tag), carrying only the columns in ``keep``.

    ``position`` adds the tag's index within its post as ``UInt16`` -- wide enough for
    any real tag list, and a quarter the size of the ``Int64`` a bare ``int_ranges``
    produces. It is what lets a renderer restore a post's own tag order after a join,
    which the order within a category depends on.

    An untagged post contributes **no** rows. ``empty_as_null=False`` is the polars 2.0
    default and is pinned here explicitly, so the answer does not change under anyone
    when the default flips.
    """
    lazy = frame.lazy() if isinstance(frame, pl.DataFrame) else frame
    columns = [pl.col(c) if isinstance(c, str) else c for c in keep]
    lazy = lazy.select(*columns, pl.col("tags").alias(name))
    targets = [name]
    if position:
        lazy = lazy.with_columns(
            pl.int_ranges(pl.col(name).list.len(), dtype=pl.UInt16).alias("position")
        )
        targets.append("position")
    return lazy.explode(targets, empty_as_null=False)


def counts(frame: pl.DataFrame | pl.LazyFrame) -> pl.DataFrame:
    """How many posts in ``frame`` carry each tag, as ``(tag_id, count)``."""
    return (
        pairs(frame, keep=())
        .group_by("tag")
        .len()
        .rename({"tag": "tag_id", "len": "count"})
        .collect()
    )


def in_category(ids: pl.Series, vocab: TagVocab, category: int) -> pl.Series:
    """A boolean mask: which of ``ids`` belong to ``category``.

    Looks the category up by position rather than testing membership in the category's
    id set. The artist category alone holds 327,634 tags, and building that set as
    Python integers on every call was the slow path this replaces.
    """
    return vocab.categories.gather(ids) == category


def names(ids: pl.Series, vocab: TagVocab) -> pl.Series:
    """Tag names for ``ids``, by position -- one gather, not a Python call per tag."""
    return vocab.names.gather(ids)


__all__ = ["pairs", "counts", "in_category", "names"]
