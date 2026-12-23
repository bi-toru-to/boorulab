"""Tag files, from the default to fully custom.

Downloads the dozen best-scored safe forest images (skipping any already present),
writes a tag file beside each file that actually landed, and shows the same posts through
three pipelines: the default, a customised one, and the simple options a form shows.

Run it against a built workspace::

    python recipes/tagging.py

Everything here is a choice the recipe makes. The library ships the operations. Which
ones a collection wants belongs in a file like this one: an ``@`` before artists, the
rating as the first tag, dropping meta tags.
"""

from __future__ import annotations

from boorulab import DownloadOptions, PostSet, Query, TagFileOptions, Workspace
from boorulab import tagfiles as tf

SELECTION = Query(ratings={"safe"}, media={"image"}, require="forest", min_score=300)
OUT = "downloads/tagging"


def show(title: str, pipeline: tf.TagPipeline, posts: PostSet, n: int = 3) -> None:
    print(f"\n{title}")
    for post_id, line in pipeline.lines(posts).head(n).iter_rows():
        print(f"  {post_id:>8}  {line[:110]}{'...' if len(line) > 110 else ''}")


def main() -> None:
    ws = Workspace(".").load_db()
    posts = ws.collect(SELECTION).sort_by("score", descending=True).head(12)
    print(f"{len(posts)} posts")

    # 1. Download, then tag what landed. Naming the tag files from the report is what
    #    keeps a post recovered from its source as .jpg paired with its .txt.
    options = DownloadOptions(filename="{artist|slug}_{id}")
    report = ws.download(posts, OUT, options=options)
    print(report.describe())
    tags = ws.write_tag_files(posts, report=report)
    print(f"tag files: {tags.describe()}")

    # 2. The default: content categories artist-first, spaces for underscores per
    #    tag, each tag once, ", " between.
    default = tf.TagPipeline.default()
    show("default", default, posts)

    # 3. Customised, by adding to the default rather than starting over.
    def tidy(info: tf.TagInfo) -> str | None:
        # Called once for each distinct tag, not once for each time a tag occurs, so
        # even a large selection costs a fraction of a second.
        if info.category == "meta":
            return None  # drop
        return info.text

    custom = default.then(
        tf.prefix("@", category="artist"),
        tf.prepend("{rating}", "{year}"),
        tf.map_tag(tidy),
        tf.limit(20),
    )
    show("custom: @artists, rating and year first, no meta, at most 20 own tags", custom, posts)
    print("  as saved in a profile:", custom.without("map_tag").to_json()[:100], "...")

    # 4. The same through the simple options a form shows: artists written as
    #    "by name", and a rating tag.
    simple = TagFileOptions(prefixes={"artist": "by "}, include_rating_tag=True)
    show("simple options", simple.to_pipeline(), posts)

    # 5. Counts that agree with the files.
    written = tags.save_counts(f"{OUT}/tag_counts")
    print(f"\ncounts: {', '.join(p.name for p in written)}")
    print(tags.tag_counts().head(5))


if __name__ == "__main__":
    main()
