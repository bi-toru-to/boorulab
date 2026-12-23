"""The whole workflow, end to end: choose posts, then fetch, tag and resize them.

Recipes are the interface: a short Python file for each job, in place of a settings
file to edit by hand. Copy this one and change the batches. It works in three steps, each
cheap to try before the next:

1. **Look** (the default): count each batch, see what each filter removes, and
   combine selections with set operations. Reads the database; writes nothing.
2. **Plan** (``--plan``): the whole job as a ``Profile``, with every batch counted and
   sized and every stage described. It still writes nothing.
3. **Run** (``--run``): the same profile for real, trimmed to the three best posts
   of each batch among files under 4 MB, so trying it costs tens of megabytes.

``--run`` also saves the profile as JSON, so the full job runs without this file::

    boorulab run downloads/example/example.json --dry-run
    boorulab run downloads/example/example.json

Run it from a workspace that has been built (``boorulab db build``)::

    python recipes/example.py
    python recipes/example.py --plan
    python recipes/example.py --run
"""

from __future__ import annotations

import sys
import time

from boorulab import (
    Batch,
    DownloadOptions,
    ImagePolicy,
    Profile,
    Query,
    TagFileOptions,
    Workspace,
)

OUT = "downloads/example"

# ---------------------------------------------------------------------------
# The batches. Queries are plain values: build them however you like: in a dict,
# in a loop, from a spreadsheet, from a UI. Nothing here touches the disk.
#
# These use tags that exist in the real export. `boorulab query --require foo --count`
# is the quick way to check one before committing it to a recipe.
# ---------------------------------------------------------------------------

#: What every batch shares. It is filtered once, and each batch narrows the result.
SHARED = Query(min_score=100, ratings={"safe"})

BATCHES = {
    "forest": Query(require="forest", exclude="comic"),
    # A batch's own value replaces the shared one: 200 here, not 100.
    "sky": Query(
        require="sky", min_score=200, min_area=1_000_000, sort_by="score_desc", top_n=5000
    ),
    "trees": Query(require="tree", min_score=150),
    # Video, filtered as video. Duration applies only to video posts, so it narrows
    # the clips and leaves anything else alone.
    "clips": Query(media={"video"}, min_duration=5, max_duration=60, min_area=1280 * 720),
    # One query, different area rules per media type. The condition picks the
    # subset; the rest are the overrides applied to it.
    "mixed": (
        Query(require="animated")
        .when(media={"image"}, min_area=1_000_000)
        .when(media={"video"}, min_area=1280 * 720, min_duration=5)
    ),
    # A post with an unknown value is kept by default, because not knowing something
    # is not a reason to exclude it. Say so explicitly to opt out.
    "strict": Query(
        min_score=300,
        min_area=1_000_000,
        on_missing={"min_area": "drop"},
        allow_estimated_dates=False,
    ),
}


def make_profile() -> Profile:
    """The whole job as data: the batches above, and what happens to each.

    Every stage takes its own options, so nothing needs one settings blob passed
    everywhere. Everything here saves to JSON and loads back the same,
    which is what a GUI would save.
    """
    return Profile(
        name="example",
        description="recipes/example.py: nature, sky and video batches.",
        output_dir=OUT,
        query=SHARED,
        batches=BATCHES,
        stages=("download", "tag_files", "resize"),
        # Files are named {id}.<ext> unless told otherwise; '{artist|slug}/{id}'
        # would make a folder per artist. `boorulab attributes` lists what is available.
        download=DownloadOptions(concurrency=16),
        # The simple form of the tag files: the switches a GUI shows. For anything
        # they cannot say, set tag_pipeline instead, as recipes/tagging.py does.
        tag_files=TagFileOptions(include_rating_tag=True),
        # Smaller webp copies under downloads/example/small/<batch>, with each
        # post's tag file beside its copy. The originals stay where they are.
        images=ImagePolicy(max_short_side=1024, ext="webp", output_dir="small"),
    )


def trimmed(profile: Profile, n: int, max_bytes: int = 4_000_000) -> Profile:
    """The same job cut down to a cheap trial: each batch's ``n`` best posts among
    files of at most ``max_bytes``. The best-scored posts are often 20 MB images.

    It writes into the same folders, so the full run later finds these files and
    skips them rather than fetching them twice.
    """
    batches = {}
    for name, batch in profile.batches.items():
        query = dict(batch.query)
        query.setdefault("sort_by", "score_desc")
        query["top_n"] = min(n, query.get("top_n") or n)
        query["max_file_size"] = min(max_bytes, query.get("max_file_size") or max_bytes)
        batches[name] = Batch(query=query, dest=batch.dest)
    return profile.model_copy(update={"batches": batches})


# ---------------------------------------------------------------------------
# 1. Look
# ---------------------------------------------------------------------------


def look(ws: Workspace, profile: Profile) -> None:
    # Each batch's full criteria: the shared query with the batch's own laid over it.
    queries = profile.compile_queries()
    started = time.perf_counter()
    for name, query in queries.items():
        print(f"  {name:<8} {ws.count(query):>9,} posts")
    print(f"  counted in {time.perf_counter() - started:.2f}s")

    # Why a batch returned what it did, measured step by step rather than estimated.
    print("\n=== what each filter step actually removed, for 'clips' ===")
    for row in ws.explain(queries["clips"]):
        print(f"  {row['order']:>2}. {row['description']:<34} {row['rows']:>10,} rows")

    # Set operations. One query cannot express every set expression over tags.
    # Nothing with a "not" inside an "or" can be written as one query, and
    # "(forest AND sky) OR tree-on-its-own" is one of those.
    # Collecting the pieces and combining them can express all of it.
    print("\n=== set operations ===")
    forest_and_sky = ws.collect(Query(ratings={"safe"}, min_score=200, require="forest, sky"))
    tree_alone = ws.collect(
        Query(ratings={"safe"}, min_score=200, require="tree", exclude="forest | sky")
    )
    clips = ws.collect(queries["clips"])
    either = forest_and_sky | tree_alone
    print(f"  forest AND sky            {len(forest_and_sky):>8,}")
    print(f"  tree, with neither        {len(tree_alone):>8,}")
    print(f"  either of those (union)   {len(either):>8,}")
    print(f"  minus the clips batch     {len(either - clips):>8,}")
    print(f"\n  {ws.cache_stats.describe()}")


# ---------------------------------------------------------------------------
# 2. Plan
# ---------------------------------------------------------------------------


def plan(ws: Workspace, profile: Profile) -> None:
    # Checks the profile exactly as a run would. A misspelt tag in the last batch
    # is an error now, not after the first batch has downloaded. It writes
    # nothing, not even a folder.
    print(ws.plan(profile).describe())


# ---------------------------------------------------------------------------
# 3. Run
# ---------------------------------------------------------------------------


def run(ws: Workspace, profile: Profile) -> None:
    from boorulab.reporters import RichReporter

    sample = trimmed(profile, 3)
    print(ws.plan(sample).describe())
    print()

    # One call: every batch is selected, downloaded, tagged and resized in turn. A
    # GUI would pass a Cancellation here and call ws.run from a worker thread.
    with RichReporter() as reporter:
        report = ws.run(sample, reporter=reporter)
    print()
    print(report.describe())

    # The run is also on disk: OUT/_reports/run.json, per-batch outcomes, and the
    # tag counts of every batch.
    #
    # And in the workspace's record: what was wanted and what landed. Anything that
    # did not land, because it is gone from the site and from every source, is the
    # list to try again.
    record = ws.history(profile.name)
    print(f"\n  record {record.name!r}: {record.summary()}")
    if record.unobtained():
        print(f"  not obtained: {record.unobtained()[:10]}")

    # The full job, saved for `boorulab run`, or for a GUI to open.
    saved = profile.save(f"{OUT}/{profile.name}.json")
    print(f"\n  the full profile is saved as {saved}; run it with")
    print(f"    boorulab run {saved.as_posix()} --dry-run")


def main() -> None:
    ws = Workspace(".").load_db()
    profile = make_profile()
    if "--run" in sys.argv:
        run(ws, profile)
    elif "--plan" in sys.argv:
        plan(ws, profile)
    else:
        look(ws, profile)
        print("\n  next: --plan to size the whole job, --run to try it on a sample")


if __name__ == "__main__":
    main()
