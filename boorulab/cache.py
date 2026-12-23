"""Reuse of partially-filtered frames between queries.

Re-reading the whole posts table and re-applying every predicate for every batch
would pay for filtering on score -- the most selective and most-shared dimension --
once per batch. Since a query's steps are emitted in a fixed cheap-first
order, two queries that agree on their opening filters agree on a *prefix* of that
step list, and the frame after that prefix is the same frame for both. Computing it
once and keeping it is the whole idea.

The cache is keyed on the step tuple, which is what makes this safe: a step's identity
already folds in its normalised value, its null policy and its media scope, so two
queries share an entry only when they genuinely ask the same question.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import polars as pl

from .registry import FilterContext, FilterStep

#: Steps cheaper than this -- score, rating, size, date, id lists: one narrow column
#: each -- cost almost nothing to re-run on a fresh scan, because the posts parquet is
#: sorted by score and the reader skips whole files from their statistics. A prefix of
#: them is therefore kept only when it is small; tag steps (190 and up) are the work a
#: cached prefix exists to save.
CHEAP_STEP_COST = 100


@dataclass
class CacheStats:
    """What the cache did, for reports and for tests that check reuse."""

    lookups: int = 0
    hits: int = 0
    partial_hits: int = 0
    misses: int = 0
    steps_applied: int = 0
    steps_skipped: int = 0
    evictions: int = 0
    stored_bytes: int = 0

    @property
    def hit_rate(self) -> float:
        """The share of lookups the cache answered."""
        return self.hits / self.lookups if self.lookups else 0.0

    def describe(self) -> str:
        """One line for a person: the lookups, how many were hits, and how many filter
        steps were reused."""
        return (
            f"{self.lookups} lookups, {self.hits} exact, {self.partial_hits} partial, "
            f"{self.misses} cold; {self.steps_skipped} of "
            f"{self.steps_applied + self.steps_skipped} filter steps reused"
        )


@dataclass
class _Entry:
    frame: pl.DataFrame
    bytes: int
    used_at: float


class FilterCache:
    """Keeps the frame that each run of filter steps gives, by those steps.

    It is held within a limit in bytes, and the frames used longest ago are dropped
    first. A cache with no limit, on a machine already short of memory, would swap
    one speed problem for a worse one.

    It is safe to share between threads. A GUI runs a profile on a worker thread
    while the person goes on browsing on another, and both reach this cache through
    the same Workspace. One lock makes them take turns. The lock is held across a
    collect, so a second collect waits for the first. On a machine short of memory
    that is the right order anyway, since two large collects at once would start it
    swapping. ``count`` only peeks (:meth:`peek`), which never waits, and ``preview``
    never comes here, so both stay fast.
    """

    def __init__(self, max_bytes: int = 512 * 1024**2) -> None:
        self.max_bytes = max_bytes
        self.stats = CacheStats()
        self._entries: dict[tuple[FilterStep, ...], _Entry] = {}
        self._lock = threading.RLock()
        self._row_bytes: float | None = None

    # -- storage ------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def bytes_held(self) -> int:
        """The memory the cached frames take."""
        return sum(entry.bytes for entry in self._entries.values())

    def clear(self) -> None:
        """Drop every cached frame."""
        with self._lock:
            self._entries.clear()
            self.stats.stored_bytes = 0

    def put(self, key: tuple[FilterStep, ...], frame: pl.DataFrame) -> None:
        """Keep ``frame`` for the steps ``key``, unless it is larger than the cache."""
        size = int(frame.estimated_size())
        if size > self.max_bytes:
            # Storing it would immediately evict everything else, including the very
            # prefix it was derived from, which would make the next query slower.
            return
        with self._lock:
            self._entries[key] = _Entry(frame=frame, bytes=size, used_at=time.monotonic())
            self._evict_to_fit()

    def _evict_to_fit(self) -> None:
        held = self.bytes_held
        if held <= self.max_bytes:
            self.stats.stored_bytes = held
            return
        # Shortest keys are the most reusable -- a one-step prefix can serve every
        # query that starts the same way -- so break ties in their favour.
        order = sorted(self._entries.items(), key=lambda kv: (kv[1].used_at, -len(kv[0])))
        for key, entry in order:
            if held <= self.max_bytes:
                break
            del self._entries[key]
            held -= entry.bytes
            self.stats.evictions += 1
        self.stats.stored_bytes = held

    # -- lookup -------------------------------------------------------------------

    def peek(self, steps: tuple[FilterStep, ...]) -> pl.DataFrame | None:
        """The frame kept for exactly ``steps``, if there is one and the cache is free.
        It returns ``None`` instead of waiting while another thread holds the cache."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            entry = self._entries.get(steps)
            if entry is None:
                return None
            entry.used_at = time.monotonic()
            return entry.frame
        finally:
            self._lock.release()

    def longest_prefix(self, steps: tuple[FilterStep, ...]) -> tuple[int, pl.DataFrame | None]:
        """The longest run of the first steps of ``steps`` that the cache holds exactly."""
        with self._lock:
            for depth in range(len(steps), 0, -1):
                entry = self._entries.get(steps[:depth])
                if entry is not None:
                    entry.used_at = time.monotonic()
                    return depth, entry.frame
            return 0, None

    def best_source(
        self, steps: tuple[FilterStep, ...]
    ) -> tuple[pl.DataFrame | None, tuple[FilterStep, ...], bool]:
        """The cheapest cached frame to start from, and what still has to be applied.

        A frame need not match the first steps exactly to be reused. A frame filtered
        to ``min_score >= 100`` holds every row a ``min_score >= 150`` query wants,
        so it can be the starting point if the tighter step is applied on top. That
        matters because batches share a filter far more often than they share its
        exact value. Three batches that want scores over 100, 150 and 200 have no
        steps in common when values must be equal, and each would scan the table
        again.

        Returns the frame, the steps still to apply, and whether the match was exact.
        """
        with self._lock:
            return self._best_source(steps)

    def _best_source(self, steps: tuple) -> tuple:
        best: tuple[int, tuple[FilterStep, ...], _Entry, tuple[FilterStep, ...]] | None
        best = None
        for key, entry in self._entries.items():
            if len(key) > len(steps):
                continue
            redo: list[FilterStep] = []
            # A cached key is a prefix of the steps wanted: compare that far.
            for cached, wanted in zip(key, steps, strict=False):
                if cached == wanted:
                    continue
                if cached.subsumes(wanted):
                    redo.append(wanted)
                    continue
                break
            else:
                pending = tuple(redo) + steps[len(key) :]
                if best is None or len(pending) < best[0]:
                    best = (len(pending), key, entry, pending)

        if best is None:
            return None, steps, False
        _, key, entry, pending = best
        entry.used_at = time.monotonic()
        return entry.frame, pending, len(pending) == 0

    def resolve(
        self,
        steps: tuple[FilterStep, ...],
        base: pl.LazyFrame,
        ctx: FilterContext,
        *,
        store_intermediates: bool = True,
    ) -> pl.DataFrame:
        """Apply ``steps`` to ``base``, reusing what is cached and adding to it.

        ``ctx`` is the filters' context. ``store_intermediates=False`` does not keep
        the frames between the steps.
        """
        with self._lock:
            return self._resolve(steps, base, ctx, store_intermediates)

    def _cold_depth(self, steps: tuple, base: pl.LazyFrame, ctx: FilterContext) -> int:
        """How many leading steps a cold scan should materialise before narrowing.

        The run of cheap steps at the front, provided expensive ones follow and the
        result would take at most half the budget -- otherwise none, and the query is
        one lazy pass that keeps only its result.
        """
        from .engine import apply_steps

        cheap = 0
        for step in steps:
            if step.cost >= CHEAP_STEP_COST:
                break
            cheap += 1
        if cheap == 0 or cheap == len(steps):
            return 0
        rows = apply_steps(base, steps[:cheap], ctx).select(pl.len()).collect().item()
        return cheap if self.worth_keeping(rows, base) else 0

    def worth_keeping(self, rows: int, base: pl.LazyFrame) -> bool:
        """Whether a frame of ``rows`` rows of ``base`` would be kept: it is kept at no
        more than half the limit. This is asked before a frame is built, because
        building one only to refuse it costs its whole size in memory for nothing."""
        return rows * self._bytes_per_row(base) <= self.max_bytes / 2

    def _bytes_per_row(self, base: pl.LazyFrame) -> float:
        """A row's in-memory size, from a small sample, with a margin for wider rows
        elsewhere in the table. Measured once per cache."""
        if self._row_bytes is None:
            sample = base.head(4096).collect()
            self._row_bytes = 1.5 * sample.estimated_size() / max(sample.height, 1)
        return self._row_bytes

    def _resolve(
        self, steps: tuple, base: pl.LazyFrame, ctx: FilterContext, store_intermediates: bool
    ) -> pl.DataFrame:
        from .engine import apply_steps, step_expr

        self.stats.lookups += 1
        source, pending, exact = self.best_source(steps)

        if exact and source is not None:
            self.stats.hits += 1
            self.stats.steps_skipped += len(steps)
            return source

        if source is not None:
            self.stats.partial_hits += 1
            self.stats.steps_skipped += len(steps) - len(pending)
            frame = source.lazy()
        else:
            self.stats.misses += 1
            frame = base
            if store_intermediates:
                # From a cold scan, materialising every prefix means decoding every
                # column of every row the cheap leading filters let through -- rows the
                # selective tag steps are about to discard. Measured on the real export
                # for a 1,256-post query: its "score >= 100" prefix is 1.68 million
                # rows, more than the whole cache budget, so it was built only to be
                # refused -- raising the peak from 1.0 GB to 1.7 GB for nothing.
                # Instead the cheap steps are
                # counted first (one narrow column each) and materialised together only
                # if the result is worth keeping; the expensive steps after them are
                # then narrowed in memory, and kept, as before.
                depth = self._cold_depth(steps, base, ctx)
                if depth:
                    materialised = apply_steps(base, steps[:depth], ctx).collect()
                    self.stats.steps_applied += depth
                    self.put(steps[:depth], materialised)
                    frame = materialised.lazy()
                    pending = steps[depth:]
                else:
                    store_intermediates = False

        # Intermediates are only stored when the reuse was an exact prefix. Starting
        # from a merely-subsuming frame means the steps are applied out of their
        # canonical order, so labelling a partial result with ``steps[:i]`` would be a
        # lie -- and a later query could then inherit a frame that had never had one of
        # those steps applied to it.
        prefix_reuse = pending == steps[len(steps) - len(pending) :]

        for index, step in enumerate(pending):
            frame = frame.filter(step_expr(step, ctx))
            self.stats.steps_applied += 1
            if store_intermediates and prefix_reuse and index < len(pending) - 1:
                depth = len(steps) - len(pending) + index + 1
                materialised = frame.collect()
                self.put(steps[:depth], materialised)
                frame = materialised.lazy()

        result = frame.collect()
        self.put(steps, result)
        return result
