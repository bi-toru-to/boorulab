"""Find a pool and download it in page order.

Four ways to find one, then the download:

1. by what it is about: pools whose commonest tags include a subject;
2. by a half-remembered name: words in any order;
3. from a post you already have: every pool it belongs to;
4. by what its pages are: "at least 90% of the pages are safe", a post query
   inside a pool query.

Run it against a built workspace with a pools export::

    python recipes/pool.py
"""

from __future__ import annotations

from boorulab import DownloadOptions, PoolQuery, PoolSet, Query, Workspace

OUT = "downloads/pools"


def show(title: str, pools: PoolSet, ws: Workspace, n: int = 5) -> None:
    print(f"\n{title}: {len(pools):,} pools")
    for row in pools.df.head(n).iter_rows(named=True):
        about = ", ".join(ws.vocab.names[t] for t in (row["top_tags"] or [])[:4])
        print(
            f"  {row['id']:>6}  {row['present_count']:>4} posts  {row['name'][:60]}"
            f"\n          about: {about}"
        )


def main() -> None:
    ws = Workspace(".").load_db()

    # 1. About a subject: "forest" among the pool's 20 commonest tags is a pool about
    #    forests, not one with a forest on a single page. Small, finished, mostly safe.
    about = ws.collect_pools(
        PoolQuery(
            any_top_tag="forest",
            categories={"series"},
            dominant_rating={"safe"},
            min_post_count=5,
            max_post_count=40,
            is_active=False,
            sort_by="median_score_desc",
            on_missing="drop",
        )
    )
    show("finished safe series about forests", about, ws)

    # 2. By name, words in any order.
    show("named like 'cat knight'", ws.collect_pools(PoolQuery(name="cat knight")), ws)

    # 3. From a post: the pools it is in, and its page in each. Here the post is the
    #    first page of the first pool found above. Put any post's id in its place.
    if about:
        post_id = about.head(1).posts().ids()[0]
        print(f"\npools containing post {post_id}:")
        print(ws.pools_for(post_id))

    # 4. By the pages themselves. any_post would admit a 200-page comic for one stray
    #    page; frac_posts asks for most of them. The answer comes back as posts: the
    #    safe pages of every such pool, pool by pool, page by page.
    mostly_safe = PoolQuery(
        categories={"series"}, min_post_count=10, frac_posts=(Query(ratings={"safe"}), ">=", 0.9)
    )
    pages = ws.collect(Query(in_pool=mostly_safe, ratings={"safe"}, sort_by="pool_order"))
    print(
        f"\nseries of 10+ pages that are at least 90% safe: "
        f"{ws.count_pools(mostly_safe):,} pools, {len(pages):,} safe pages"
    )

    # The download. pool_order sorts by page. {pool} names the folder after the pool,
    # and a "/" in the name stays inside the folder name. {pool_position} numbers
    # the files so they sort as pages. Only the safe pages are taken.
    if not about:
        return
    chosen = about.head(1)
    posts = chosen.posts(ratings={"safe"})
    print(f"\ndownloading {chosen.names()[0]!r}: {len(posts)} pages")
    options = DownloadOptions(subdir="{pool}", filename="{pool_position:04d}_{id}")
    report = ws.download(posts, OUT, options=options)
    print(report.describe())
    print(ws.write_tag_files(posts, report=report).describe())
    for path in report.df.sort("path")["path"].head(5):
        print(" ", path)


if __name__ == "__main__":
    main()
