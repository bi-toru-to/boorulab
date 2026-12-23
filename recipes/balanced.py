"""Building a *balanced* selection, not merely a large one.

A few very common tags can fill a collection and crowd out the rarer ones. There are
several ways to even that out: a cap on each group, a floor under each group, or drawing
rare posts more often. None of them is switched on in the library, on purpose, because
each is a choice that belongs to the collection. The library ships the steps, and the
choice lives here, in a file you can edit.

Run it against a built workspace::

    python recipes/balanced.py
"""

from __future__ import annotations

import polars as pl

from boorulab import PostSet, Query, Workspace

BASE = Query(ratings={"safe"}, media={"image"}, min_score=200, min_tags=15)


def report(name: str, posts: PostSet) -> None:
    artists = posts.tag_counts(category="artist")
    over = artists.filter(pl.col("count") > 10).height
    busiest = artists["count"][0] if artists.height else 0
    print(
        f"  {name:<26} {len(posts):>7,} posts  "
        f"{artists.height:>6,} artists  busiest {busiest:>5,}  over-10 {over:>4,}"
    )


def main() -> None:
    ws = Workspace(".").load_db()
    baseline = ws.collect(BASE)
    print(f"\nbaseline selection: {len(baseline):,} posts\n")
    report("unbalanced", baseline)

    # 1. A cap, so no one contributor dominates. A post with several artist tags is
    #    credited to the rarest of them, because the artist category also holds policy
    #    tags such as conditional_dnp that are commoner than any real artist.
    capped = ws.collect(BASE.limit_per("artist", 10))
    report("capped at 10 per artist", capped)

    # 2. A floor as well: drop artists with too few posts to be worth keeping, then
    #    level what remains. This is "at least 5 each, at most 10 each".
    levelled = ws.collect(BASE.min_group_size("artist", 5).limit_per("artist", 10))
    report("floor 5, then cap 10", levelled)

    # 3. Weighting instead of capping. Posts are drawn with probability inversely
    #    proportional to how common their rarest artist tag is, so an obscure artist's
    #    work is far likelier to be picked than a prolific one's. It is a soft version
    #    of the cap, which keeps the tail without a hard cut-off.
    rarity = baseline.rarity(category="artist")
    weights = 1.0 / rarity.cast(pl.Float64).fill_null(1.0)
    weighted = baseline.sample_weighted(2000, weights, seed=1)
    uniform = baseline.sample(2000, seed=1)
    report("uniform sample of 2000", uniform)
    report("weighted sample of 2000", weighted)

    # 4. Fairness across time, which a fixed min_score cannot express: older posts have
    #    had years to accumulate score, so ask for the best *of their own year*.
    by_year = ws.collect(BASE.top_percent(0.10, within="year"))
    print()
    report("top 10% within each year", by_year)
    spread = by_year.df.with_columns(y=pl.col("created_at").dt.year()).group_by("y").len().sort("y")
    if spread.height:  # a database with no such posts has no years to report
        fewest, most = int(spread["len"].min()), int(spread["len"].max())  # type: ignore[arg-type]
        print(f"    spans {spread.height} years, {fewest:,}-{most:,} posts each")

    print(f"\n  {ws.cache_stats.describe()}")


if __name__ == "__main__":
    main()
