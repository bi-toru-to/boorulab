"""The tags of a selection: how often each appears, how rare each post's tags are, and
the tags that go with it.
"""

from __future__ import annotations

import polars as pl

from ..errors import ConfigError
from typing import TYPE_CHECKING, Any, Iterable, Sequence
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab
    from ..options import QueryBase
    from ..workspace import Workspace
    from . import PostSet


class TagStats:
    """The tags of a post set. A mixin of :class:`~boorulab.collect.PostSet`."""

    if TYPE_CHECKING:  # pragma: no cover - the PostSet's fields, as this mixin reads them
        df: pl.DataFrame
        query: QueryBase | None
        workspace: Workspace | None
        origin: str
        meta: dict[str, Any]

        def _derive(self, frame: pl.DataFrame) -> PostSet: ...

    def tag_counts(self, *, category: str | None = None, limit: int | None = None) -> pl.DataFrame:
        """How often each tag occurs in this selection, the commonest first.

        For example::

            forest = ws.collect(Query(require="forest"))
            print(forest.tag_counts(limit=1)["name"].to_list())  # ['forest']

        This is the count within the selection, not the tag's ``post_count`` across
        the site. The balance that matters is the balance of the set being built.

        ``category`` counts one tag category's tags only, and ``limit`` keeps that
        many of the commonest.
        """
        from .. import tagframe

        vocab = self._vocab()
        counts = self._tag_count_frame(category)
        counts = counts.sort(["count", "tag_id"], descending=[True, False])
        if limit:
            counts = counts.head(limit)
        return counts.with_columns(tagframe.names(counts["tag_id"], vocab).alias("name")).select(
            "name", "tag_id", "count"
        )

    def rarity(self, *, category: str | None = None) -> pl.Series:
        """For each post, how often its rarest tag occurs in this selection.

        Weighting by the inverse of frequency is built from this number. A post whose
        rarest tag appears twice is a much better pick for coverage than one whose
        rarest tag appears a thousand times.

        ``category`` counts one tag category's tags only.
        """
        from .. import tagframe

        counts = self._tag_count_frame(category)
        if counts.is_empty():
            return pl.Series("rarity", [None] * self.df.height, dtype=pl.UInt32)

        indexed = self.df.select("tags").with_row_index("_row")
        per_row = (
            tagframe.pairs(indexed, keep=("_row",))
            .join(counts.lazy().rename({"tag_id": "tag"}), on="tag", how="inner")
            .group_by("_row")
            .agg(pl.col("count").min().alias("rarity"))
        )
        return (
            indexed.lazy()
            .select("_row")
            .join(per_row, on="_row", how="left")
            .sort("_row")
            .collect()["rarity"]
            .cast(pl.UInt32)
            .alias("rarity")
        )

    def associated_tags(
        self,
        n: int = 30,
        *,
        category: str | Sequence[str] | None = None,
        min_posts: int = 3,
        min_share: float = 0.02,
        exclude: Iterable[str] = (),
        sample: int | None = None,
        seed: int = 0,
    ) -> pl.DataFrame:
        """The tags most characteristic of this selection: common here, and much more
        common here than across the site. See :mod:`boorulab.related`.

        ``exclude`` takes tag names to leave out, such as the tags that chose these
        posts. ``sample`` limits how many posts are counted (all of them by default).

        ``n`` is how many tags to give. ``category`` keeps one tag category or
        several, by the site's names. A tag is given only when it is on at least
        ``min_posts`` of the posts counted, and on at least the share ``min_share``
        of them (2% by default). ``seed`` picks a different sample.
        """
        from ..related import associated_tags, sample_tags

        vocab = self._vocab()
        frame = self.df.select("id", "tags")
        if sample is not None and frame.height > sample:
            frame = sample_tags(frame.lazy(), frame.height, sample, seed)
        ids = [vocab.id_of(name) for name in exclude]
        return associated_tags(
            frame,
            vocab,
            total_posts=self.workspace.site_post_total() if self.workspace else self.df.height,
            n=n,
            min_posts=min_posts,
            min_share=min_share,
            category=category,
            exclude=[i for i in ids if i is not None],
        )

    def _vocab(self) -> TagVocab:
        if self.workspace is None or self.workspace.vocab is None:
            raise ConfigError(
                msg(
                    "these posts come with no database, so their tags cannot be named: take "
                    "them from a loaded Workspace (ws.collect, ws.page) rather than a frame "
                    "of your own"
                )
            )
        return self.workspace.vocab

    def _tag_count_frame(self, category: str | None) -> pl.DataFrame:
        """``(tag_id, count)`` for this selection, optionally one category's tags only."""
        from .. import tagframe

        vocab = self._vocab()
        counts = tagframe.counts(self.df)
        if category is not None:
            from ..sites import site_of

            code = site_of(vocab).category_code(category)
            mask = tagframe.in_category(counts["tag_id"], vocab, code)
            counts = counts.filter(mask)
        return counts

    def tag_names(self, index: int) -> list[str]:
        """One row's tags as names, looked up in the vocabulary.

        Posts that come with no database raise a ConfigError, because their tags
        cannot be named.
        """
        if self.workspace is None:
            raise ConfigError(
                msg(
                    "these posts come with no database, so their tags cannot be named: take "
                    "them from a loaded Workspace (ws.collect, ws.page) rather than a frame "
                    "of your own"
                )
            )
        vocab = self.workspace.vocab
        return [vocab.name_of(i) for i in self.df["tags"][index]]
