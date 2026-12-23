---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Workspaces

A workspace is a folder that holds one built database. `Workspace` opens it, and its methods count, explain, collect and save what a query selects. Import each name from `boorulab`, as in `from boorulab import Workspace`. [Your first script](../../python/first-script.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Workspace {#Workspace}

```python
Workspace(
    root: str | Path,
    *,
    cache_budget: str | int | MemoryBudget | None = "15%",
    site: Site | None = None,
)
```

A built database, ready to query.

For example:

```python
ws = Workspace("my_workspace").load_db()
print(ws.total_posts())  # 12
```

Making a Workspace touches nothing, so a UI can make one for a path the user is
still typing. `load_db` then reads the database.

A workspace holds `paths` (a `DbPaths`: where its files are), `cache` (the
`FilterCache` of filtered posts) and, once `load_db` has run, `vocab` (the
site's tags, which `check_prompt` takes).

### Workspace.load_db {#Workspace-load_db}

```python
Workspace.load_db() -> Workspace
```

Load the tag vocabulary and check that the posts table is there.

The posts table itself is not read into memory. It is scanned as each query
needs it, so polars can skip whole files by their score range. That keeps
`count` fast on a 6-million-row table.

When the database has not been built, a [`DbNotFoundError`](errors.md#DbNotFoundError) says so.

### Workspace.site {#Workspace-site}

```python
Workspace.site: Site
```

The [`Site`](sites.md#Site) this database was built from.

Everything that depends on the booru is asked of it: rating and category
names, tag attributes and the CDN. The build records the site. A database
built before sites were recorded came from e621, and is read as e621.

### Workspace.blank_columns {#Workspace-blank_columns}

```python
Workspace.blank_columns(table: str = "posts") -> tuple[str, ...]
```

Optional columns that hold no values in this database. Either the site does
not supply them, or its export lacked them when the database was built.

`table` names the table, and is the posts table by default.

### Workspace.total_posts {#Workspace-total_posts}

```python
Workspace.total_posts() -> int
```

How many posts the database holds. It is counted once, from what the Parquet
files record about themselves.

### Workspace.site_post_total {#Workspace-site_post_total}

```python
Workspace.site_post_total() -> int
```

How many posts the site has: the total its tag counts are out of.

A database built from the site's exports holds every post, so this is
[`total_posts`](#Workspace-total_posts). A database built from an API fetch holds part of the
site, with tag counts for the whole site. The fetch recorded the site's
total, and a ranking of related tags must compare against that total.

### Workspace.site_posts_estimated {#Workspace-site_posts_estimated}

```python
Workspace.site_posts_estimated() -> bool
```

Whether [`site_post_total`](#Workspace-site_post_total) is an estimate. e621 gives no exact count.

### Workspace.cache_stats {#Workspace-cache_stats}

```python
Workspace.cache_stats: CacheStats
```

What the cache of filtered posts has done: its lookups, its hits and the
filter steps it reused.

### Workspace.clear_caches {#Workspace-clear_caches}

```python
Workspace.clear_caches() -> None
```

Let go of everything kept for speed: filtered posts, bridge counts, page
orders, counts and the pool index. Results stay correct, and the next queries
start from nothing. It is for a UI switching jobs, or a machine that needs
the memory back.

### Workspace.tables {#Workspace-tables}

```python
Workspace.tables: ExtraTables
```

The database's extra tables, for an extension (`boorulab.db.extra`).
They are exports the library has no use for itself, such as tag implications.

### Workspace.table {#Workspace-table}

```python
Workspace.table(name: str) -> pl.DataFrame
```

One extra table, such as `ws.table("tag_implications")`. When the database
has no such table, a ConfigError says which export to download.

### Workspace.db_status {#Workspace-db_status}

```python
Workspace.db_status() -> DbStatus
```

Which exports and built tables this workspace has, and whether it is ready
to query: what `boorulab db status` prints, as data.

### Workspace.scan {#Workspace-scan}

```python
Workspace.scan() -> pl.LazyFrame
```

A lazy scan of every post file. A column that only some sites use
(`file_path`) reads as blank in a database built before the column existed,
as it does for a site that has no use for it.

### Workspace.context {#Workspace-context}

```python
Workspace.context(query: QueryBase | None = None) -> FilterContext
```

What a filter needs beyond its own value: the tags, the pools and the site.

`query` gives its rule for unknown values. Without a query, rows with
unknown values are kept.

### Workspace.count {#Workspace-count}

```python
Workspace.count(query: QueryBase) -> int
```

How many posts match. It is fast enough to call while a slider moves.

For example:

```python
query = Query(require="forest, river", exclude="night", min_score=50)
print(ws.count(query))  # 5
```

The count is kept by the query's identity, so asking again answers without a
scan, as a search box does while the person types. A list's file is part of
that identity (its path and when it last changed), so editing the list counts
again.

### Workspace.preview {#Workspace-preview}

```python
Workspace.preview(query: QueryBase, n: int = 20) -> pl.DataFrame
```

The first `n` matching posts, in the query's order, as a frame.

### Workspace.page {#Workspace-page}

```python
Workspace.page(
    query: QueryBase,
    offset: int = 0,
    limit: int = 100,
    *,
    total: bool = True,
) -> Page
```

One page of the matches, in the query's order: what a grid shows at a time.

For example:

```python
page = ws.page(query.sort("score_desc"), offset=0, limit=2)
print(page.total, len(page.posts), page.has_more)  # 5 2 True
```

Only the page's posts are read whole. Ordering reads the id and the sort key
(`first_rows`), so memory follows `limit`, not how
many posts match. Every post has one place in the order: ties go by id, and
`random` is a shuffle with a seed. So page two follows page one exactly.
`total=False` skips counting the matches, for a UI that already knows the
count.

`offset` is how many matches to skip, so the second page of 50 is
`offset=50`.

An `offset` below 0 or a `limit` below 1 raises a ConfigError.

### Workspace.first_ids {#Workspace-first_ids}

```python
Workspace.first_ids(query: QueryBase, n: int) -> pl.Series
```

The ids of the first `n` matches, in the query's order. It is [`page`](#Workspace-page)
without its posts, for a caller that reads a few of their columns itself. The
order is the one pages are cut from, and is kept with it.

### Workspace.selection {#Workspace-selection}

```python
Workspace.selection(query: QueryBase) -> pl.LazyFrame
```

What `query` selects, not yet read and in no particular order. It is for
counting over, as the tags of a selection are counted.

A query that keeps the first N selects those N posts: they are found by id,
in the order pages are cut from. Without that order, every match would be
read where N were asked for.

### Workspace.tag_counts {#Workspace-tag_counts}

```python
Workspace.tag_counts(
    query: QueryBase,
    *,
    sample: int | None = None,
    seed: int = 0,
) -> pl.DataFrame
```

`(name, tag_id, count)`: how often each tag occurs in what `query`
selects, the commonest first. It is counted on a sample of at most `sample`
posts (20,000 by default), so memory stays bounded. The same query gives the
same sample every time.

`seed` picks a different sample.

### Workspace.associated_tags {#Workspace-associated_tags}

```python
Workspace.associated_tags(
    query: QueryBase,
    n: int = 30,
    *,
    category: str | Sequence[str] | None = None,
    min_posts: int = 3,
    min_share: float = 0.02,
    sample: int | None = None,
    seed: int = 0,
    tags: pl.DataFrame | None = None,
) -> pl.DataFrame
```

The tags that usually go with what `query` selects, the best first: for a
character, an artist or a theme. See `boorulab.related`.

They are counted on a sample of at most `sample` posts (20,000 by default),
and the same query gives the same sample every time. Only ids and tags are
read, so a tag on two million posts costs the same as one on two hundred. The
query's own required tags are left out. `tags` is a sample already drawn
(`sample_tags`), by a caller that says how many posts
it holds.

`n` is how many tags to give. `category` keeps one tag category or
several, by the site's names. A tag is given only when it is on at least
`min_posts` of the posts counted, and on at least the share `min_share`
of them (2% by default). `seed` picks a different sample.

### Workspace.diagnose {#Workspace-diagnose}

```python
Workspace.diagnose(query: QueryBase) -> list
```

What is worth telling the user about this query, as data.

A GUI reads these: each [`Diagnostic`](more.md#Diagnostic) carries the
field path of the widget it concerns. Scripts get the same findings as
warnings from `count`, `preview` and `collect`.

### Workspace.explain {#Workspace-explain}

```python
Workspace.explain(query: QueryBase) -> list[dict[str, Any]]
```

What each filter step removes, measured by running it.

For example:

```python
for step in ws.explain(query):
    print(step["description"], step["rows"], step["removed"])
```

### Workspace.collect {#Workspace-collect}

```python
Workspace.collect(query: QueryBase, *, base: PostSet | None = None) -> PostSet
```

Read the matching posts into memory, reusing what the cache holds.

For example:

```python
posts = ws.collect(query.sort("score_desc", top_n=3))
print(posts.df["id"].to_list())  # [9, 1, 3]
```

`base` starts from a set already read, which is what [`prefilter`](#Workspace-prefilter)
returns.

### Workspace.prefilter {#Workspace-prefilter}

```python
Workspace.prefilter(**criteria: Any) -> PostSet
```

Read a shared starting point into memory once.

Several batches that all want `min_score=50` then pay for that filter once
between them. Each narrows the result, not the whole table.

The keyword `criteria` are filters, as `Query` takes them.

### Workspace.collect_many {#Workspace-collect_many}

```python
Workspace.collect_many(queries: Mapping[str, QueryBase]) -> dict[str, PostSet]
```

Run several queries, sharing every run of filter steps they have in common.

Two things make the sharing work. First, the loosest bound across all the
queries is filtered once, so the costly early filters run once. Then the
queries run in the order of their steps. That puts queries with common steps
next to each other, so each finds the other's work still in the cache.

### Workspace.search_tags {#Workspace-search_tags}

```python
Workspace.search_tags(needle: str, limit: int = 25) -> list[dict[str, object]]
```

Tags whose name matches `needle`, the best match first: what a search box
suggests as a tag is typed.

For example:

```python
print([tag["name"] for tag in ws.search_tags("fo")])  # ['forest']
```

`limit` is the most to give.

### Workspace.pools {#Workspace-pools}

```python
Workspace.pools: PoolIndex
```

The [`PoolIndex`](more.md#PoolIndex), which has `search`, `top`,
`pools_for` and `members`.

The pool tables load when this is first read. A `PoolsNotBuiltError` is
raised then if no pools export has been built.

### Workspace.count_pools {#Workspace-count_pools}

```python
Workspace.count_pools(query: QueryBase) -> int
```

How many pools match. The pools table has a few tens of thousands of rows, so
this is always fast.

### Workspace.preview_pools {#Workspace-preview_pools}

```python
Workspace.preview_pools(query: QueryBase, n: int = 20) -> pl.DataFrame
```

The first `n` matching pools, in the query's order, as a frame.

### Workspace.collect_pools {#Workspace-collect_pools}

```python
Workspace.collect_pools(query: QueryBase) -> PoolSet
```

The matching pools, with their statistics, as a [`PoolSet`](queries.md#PoolSet).

Nothing is cached: the pools table is small enough that filtering all of it
is faster than looking up earlier work.

### Workspace.explain_pools {#Workspace-explain_pools}

```python
Workspace.explain_pools(query: QueryBase) -> list[dict[str, Any]]
```

What each filter step of a pool query removes, measured as [`explain`](#Workspace-explain)
measures a post query's.

### Workspace.pools_for {#Workspace-pools_for}

```python
Workspace.pools_for(posts: int | PostSet) -> pl.DataFrame | PoolSet
```

The pools that hold a post, or the pools that hold any post of a selection.

Given one post id, it returns a frame of the post's pools, with its page
number in each. Given a [`PostSet`](queries.md#PostSet), it returns a [`PoolSet`](queries.md#PoolSet) of
every pool that holds at least one of its posts. That is the reverse of
[`posts_in`](#Workspace-posts_in).

### Workspace.posts_in {#Workspace-posts_in}

```python
Workspace.posts_in(
    pools: PoolSet | QueryBase | Iterable[int | str],
    query: QueryBase | None = None,
    **criteria: Any,
) -> PostSet
```

The posts of some pools, in pool order and then page order.

`pools` is a [`PoolSet`](queries.md#PoolSet), a `PoolQuery`, or ids and names. A post
`query` or keyword criteria narrow the posts. "The safe pages of these
pools that score over 100" is one call, and it goes through the ordinary post
query and its cache.

The keyword `criteria` are post filters, as `Query` takes them.

### Workspace.bridge_hits {#Workspace-bridge_hits}

```python
Workspace.bridge_hits(inner: QueryBase) -> pl.DataFrame
```

`(pool_id, hits)`: how many of each pool's posts a post query selects.

The bridge filters compare this against `present_count`. The inner query
reads only `id` and the columns its own filters need, so it is a narrow
scan even when it selects a million posts. The counts are kept by the inner
query's identity, so `any_post` and then `frac_posts` over the same inner
query join once.

### Workspace.download {#Workspace-download}

```python
Workspace.download(
    posts: PostSet | pl.DataFrame,
    dest: str | Path,
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    extra: Mapping[str, Any] | None = None,
    paths: pl.DataFrame | None = None,
    replaceable: Iterable[int] | bool = (),
) -> DownloadReport
```

Fetch the files for `posts` into `dest`. `paths` (`id`, `path`)
name those posts' files where they were worked out elsewhere. `replaceable`
says whose file of the wrong size may be fetched again (see
[`download_async`](saving.md#download_async)).

For example:

```python
posts = ws.collect(query)
report = ws.download(posts, "saved/forest")
print(report.describe())
```

The downloader needs nothing from the workspace, so it can also be called on
its own, as `boorulab.download.download(posts, dest)`. This method exists
because `ws.download(...)` is the first place to look for it.

`options` is a [`DownloadOptions`](saving.md#DownloadOptions), and the defaults are used without
one. `extra` adds attributes that a file name template can use, for this
call.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.download_async {#Workspace-download_async}

```python
await Workspace.download_async(
    posts: PostSet | pl.DataFrame,
    dest: str | Path,
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    extra: Mapping[str, Any] | None = None,
) -> DownloadReport
```

Fetch the files for `posts` into `dest`, as [`download`](#Workspace-download) does, from
code that is already running in an event loop.

`options` and `extra` are as [`download`](#Workspace-download) takes them.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.plan_download {#Workspace-plan_download}

```python
Workspace.plan_download(
    posts: PostSet | pl.DataFrame,
    dest: str | Path,
    options: DownloadOptions | None = None,
    *,
    extra: Mapping[str, Any] | None = None,
    paths: pl.DataFrame | None = None,
) -> pl.DataFrame
```

What a download would fetch and where it would write, without doing it.

`options`, `extra` and `paths` are as [`download`](#Workspace-download) takes them.

### Workspace.thumbnail_dir {#Workspace-thumbnail_dir}

```python
Workspace.thumbnail_dir() -> Path
```

Where [`fetch_thumbnails`](#Workspace-fetch_thumbnails) keeps this site's thumbnails by default.

### Workspace.thumbnail_options {#Workspace-thumbnail_options}

```python
Workspace.thumbnail_options(options: DownloadOptions | None = None) -> DownloadOptions
```

The download options a thumbnail fetch uses: see [`thumbnail_options`](#Workspace-thumbnail_options).

`options` gives the settings to start from, such as how many files are
fetched at once.

### Workspace.fetch_thumbnails {#Workspace-fetch_thumbnails}

```python
Workspace.fetch_thumbnails(
    posts: PostSet | pl.DataFrame,
    dest: str | Path | None = None,
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    cache_limit: int = 1073741824,
) -> DownloadReport
```

Fetch each post's thumbnail, by default into the workspace's shared cache.

This is the site's thumbnail variant (on e621, a WebP of about 15 KB). Each
file is named by md5, so every selection, gallery and GUI shares one copy,
and a file already there is never fetched again. A post with no thumbnail,
such as a Flash post on e621, is reported `missing`, and its source links
are not tried. Returns the [`DownloadReport`](saving.md#DownloadReport).
`options` sets how many are fetched at once and the user agent. The shared
cache is kept within `cache_limit` bytes, and the thumbnails shown longest
ago go first (`boorulab.thumbnail_cache`).

With `dest`, the thumbnails go into that folder and not the shared cache.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.write_tag_files {#Workspace-write_tag_files}

```python
Workspace.write_tag_files(
    posts: PostSet | pl.DataFrame,
    pipeline: TagPipeline | TagFileOptions | None = None,
    *,
    dest: str | Path | None = None,
    report: DownloadReport | None = None,
    options: DownloadOptions | None = None,
    extra: Mapping[str, Any] | None = None,
    missing: Literal["skip", "separate"] = "skip",
    named: bool = False,
    chunk: int = 20000,
    newline: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> TagFileReport
```

Write a tag file beside each post's file.

`ws.write_tag_files(posts, report=report)` after a download names each tag
file after the file that was saved. `pipeline` is a `TagPipeline`, a
`TagFileOptions`, or `None` for the default. See
`boorulab.tag_writer.write_tag_files`.

`dest` and `options` name the tag files by the file name template a
download would use, whether or not anything was downloaded. `extra` adds
attributes for that template. `missing="separate"` writes the tag files of
posts whose file was never saved into `tag_files_no_post`, and the default
skips those posts. `named=True` takes the report's paths as the tag files'
own, not their pictures'. The work is done `chunk` posts at a time, so
memory follows the chunk. `newline=True` ends each file with a line break.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.resize {#Workspace-resize}

```python
Workspace.resize(
    source: DownloadReport | str | os.PathLike[str] | list,
    policy: ImagePolicy | None = None,
    *,
    root: Path | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> ResizeReport
```

Resize and convert images. See `boorulab.images.resize_images`.

`ws.resize(report, ImagePolicy(max_short_side=1024, output_dir="out/small"))` after a download works on exactly the files that
were saved. It needs no database, so it works on any folder too.

`source` is a download's report, a folder, or a list of paths. `policy`
is an [`ImagePolicy`](saving.md#ImagePolicy), and the defaults are used without one. With the
policy's `output_dir` set, a list of paths keeps its layout relative to
`root`.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.run {#Workspace-run}

```python
Workspace.run(
    profile: str | Path | Profile,
    *,
    only: Iterable[str] | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> RunReport
```

Take every batch of a profile through its stages. See `boorulab.runner`.

For example:

```python
profile = Profile(name="forest", query={"require": "forest", "min_score": 50}, output_dir="saved")
report = ws.run(profile)
print(report.describe())
```

`profile` is a [`Profile`](collections.md#Profile) or the path of one saved
as JSON. `only` runs some batches, by name. Everything is checked before
anything runs, and the result is a [`RunReport`](collections.md#RunReport). It is
safe to call from a worker thread, with a `Cancellation` to stop it from
another thread. `sites` are the other databases, by name, that a batch can
search with this one, and `home` is this one's name among them
(`boorulab.runner.sites`).

`written` gives, by database name, a query already read for that database.
It is asked of that database as it is.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

### Workspace.plan {#Workspace-plan}

```python
Workspace.plan(
    profile: str | Path | Profile,
    *,
    only: Iterable[str] | None = None,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> RunPlan
```

What [`run`](#Workspace-run) would do, without doing it: the posts, bytes, folders and
stages.

For example:

```python
profile = Profile(name="forest", query={"require": "forest", "min_score": 50}, output_dir="saved")
print(ws.plan(profile).posts)  # 7
```

It checks the profile exactly as a run would, so a profile with a clean plan
does not fail on its settings halfway through a run. It writes nothing.

`profile`, `only`, `sites`, `home` and `written` are as [`run`](#Workspace-run)
takes them.

### Workspace.preview_batches {#Workspace-preview_batches}

```python
Workspace.preview_batches(
    profile: Profile,
    *,
    only: Iterable[str] | None = None,
    n: int = 200,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> dict[str, PostSet]
```

Each batch's first `n` posts as [`run`](#Workspace-run) would take them, by batch name.
A plan's galleries show these. It reads no more than `n` posts a batch, and
writes nothing.

`profile`, `only`, `sites`, `home` and `written` are as [`run`](#Workspace-run)
takes them.

### Workspace.history {#Workspace-history}

```python
Workspace.history(name: str = "default") -> History
```

The ledger named `name`: the record of what this workspace has selected and
saved.

Making one touches nothing. The file appears on the first `record`. Each
name has its own ledger, so two recipes do not have to share a list of posts
to skip.

### Workspace.histories {#Workspace-histories}

```python
Workspace.histories() -> list[str]
```

The names of the ledgers that exist.

Source: [`boorulab/workspace/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/workspace/__init__.py)
