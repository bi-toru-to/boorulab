"""Set algebra between selections: union, intersection, difference, and posts that appear once."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
import polars as pl
from ..errors import ConfigError, UsageError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options import QueryBase
    from ..workspace import Workspace
    from . import PostSet


#: Columns ``attach_pool_positions`` adds to a selection made with ``pools=``.
POOL_COLUMNS = ("pool_id", "pool", "pool_rank", "pool_position")


class SetAlgebra:
    """Set algebra between post sets. A mixin of :class:`~boorulab.collect.PostSet`."""

    if TYPE_CHECKING:  # pragma: no cover - the PostSet's fields, as this mixin reads them
        df: pl.DataFrame
        query: QueryBase | None
        workspace: Workspace | None
        origin: str
        meta: dict[str, Any]

        def _derive(self, frame: pl.DataFrame) -> PostSet: ...

    def union(self, other: PostSet) -> PostSet:
        """Posts in either set. Duplicates are removed, and this set's posts come first.

        For example::

            forest = ws.collect(Query(require="forest"))
            lake = ws.collect(Query(require="lake"))
            print(len(forest), len(lake), len(forest.union(lake)))  # 10 3 11

        It makes several batches that share one folder into one selection before
        anything is downloaded, where the duplicates can be seen.
        """
        self._check_compatible(other, "union")
        # Diagonal: a set selected through a pool carries pool columns the other may
        # not, and those must survive as nulls rather than make the union fail.
        combined = pl.concat([self.df, other.df], how="diagonal_relaxed")
        return self._combined(
            combined.unique(subset="id", keep="first", maintain_order=True),
            other,
            "union",
        )

    def intersect(self, other: PostSet) -> PostSet:
        """Posts in both sets."""
        self._check_compatible(other, "intersect")
        return self._combined(
            self.df.join(other.df.select("id"), on="id", how="semi"), other, "intersect"
        )

    def difference(self, other: PostSet) -> PostSet:
        """Posts in this set but not the other."""
        self._check_compatible(other, "difference")
        return self._combined(
            self.df.join(other.df.select("id"), on="id", how="anti"), other, "difference"
        )

    def symmetric_difference(self, other: PostSet) -> PostSet:
        """Posts in exactly one of the two sets."""
        return self.difference(other).union(other.difference(cast("PostSet", self)))

    def unique(self) -> PostSet:
        """Drop repeated posts, keeping the first occurrence."""
        return self._derive(self.df.unique(subset="id", keep="first", maintain_order=True))

    def _check_compatible(self, other: PostSet, operation: str) -> None:
        if not isinstance(other, SetAlgebra):
            raise UsageError(f"cannot {operation} a PostSet with {type(other).__name__}")
        # The columns a pool selection adds may differ freely: a union of "this pool"
        # and "these other posts" is ordinary, and the others simply have no page.
        differ = (set(self.df.columns) ^ set(other.df.columns)) - set(POOL_COLUMNS)
        if differ:
            missing = sorted(differ)
            raise ConfigError(
                msg(
                    "cannot {operation} two post sets with different columns; they differ by {missing}",
                    operation=operation,
                    missing=missing,
                ),
                field_path=(operation,),
            )

    def _combined(self, frame: pl.DataFrame, other: PostSet, operation: str) -> PostSet:
        """Result of a set operation, with its provenance recorded rather than faked.

        ``query`` is cleared because no single query produced this -- claiming one
        would mislead ``refine`` and anything else that reads it. What happened is
        kept in ``meta`` so a UI can still show how a set was built.
        """
        cls = cast("type[PostSet]", type(self))  # a mixin of PostSet: always one
        return cls(
            df=frame,
            query=None,
            workspace=self.workspace or other.workspace,
            origin=self.origin or other.origin,
            meta={
                "operation": operation,
                "operands": (dict(self.meta), dict(other.meta)),
            },
        )

    __or__ = union
    __and__ = intersect
    __sub__ = difference
    __xor__ = symmetric_difference
