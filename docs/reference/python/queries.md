---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Queries and selections

A query says which posts or pools to select. Collecting one gives a selection: a `PostSet` or a `PoolSet`. Import each name from `boorulab`, as in `from boorulab import Query`. [Build a query](../../python/queries.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Query {#Query}

A kind of [`QueryBase`](#QueryBase): it has everything that class has.

What a search for posts asks for. It has one field for each post filter, made from the filter registry: `REGISTRY.for_entity("post")` lists them.

Every field is a keyword argument: those of [`QueryBase`](#QueryBase), and one for each post filter. The filters are listed in [Search syntax](../query-syntax.md#filters).

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## PoolQuery {#PoolQuery}

A kind of [`QueryBase`](#QueryBase): it has everything that class has.

What a search for pools asks for. It has one field for each pool filter, made from the filter registry: `REGISTRY.for_entity("pool")` lists them.

Every field is a keyword argument: those of [`QueryBase`](#QueryBase), and one for each pool filter:

| Filter | What it does |
|---|---|
| `categories` | Category. What kind of pool: a series is ordered, like a comic, and a collection is not. |
| `is_active` | Still being added to. Whether the site still marks the pool active. A finished pool is not. |
| `creator_ids` | Created by user ids. Pools made by these site users, by their numeric ids. |
| `min_post_count` | At least this many posts. Counts the member posts that exist in the database. Deleted pages are not counted. |
| `max_post_count` | At most this many posts. Counts the member posts that exist in the database. Deleted pages are not counted. |
| `max_median_score` | Median score at most. The other end of a range: with min_median_score, a band. |
| `min_median_score` | Median score at least. The middle score of the pool's posts: one popular page does not lift a pool, as it would a mean. |
| `created_after` | Pool created after. YYYY, YYYY-MM or YYYY-MM-DD. |
| `created_before` | Pool created before. YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `dominant_rating` | Mostly rated. The commonest rating among the pool's posts, by the site's names or codes. |
| `dominant_media` | Mostly. The commonest kind of media among the pool's posts. |
| `name` | Name contains the words. Words from the pool's name, in any order. |
| `name_matches` | Name matches. A glob over the exact name, ignoring case, e.g. '*_by_tom*'. |
| `any_top_tag` | About any of. Tags, comma-separated. Matches pools where one of them is among their 20 commonest, which is what a pool is about, not a tag that appears on one page. |
| `all_top_tags` | About all of. Tags, comma-separated. Every one must be among the pool's 20 commonest. |
| `description_contains` | Description contains. Text in the pool's description, ignoring case. |
| `any_post` | Contains a post matching. Pools with at least one post matching this post query, e.g. 'require=domestic_cat; min_score=100'. |
| `all_posts` | Every post matches. Pools whose every existing post matches this post query, e.g. 'ratings=safe'. A pool with no existing posts does not match. |
| `frac_posts` | At least this share of posts matches. Pools where at least a fraction of the existing posts match, e.g. 'at_least=0.9; ratings=safe'. |

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## QueryBase {#QueryBase}

What every query class shares.

For example:

```python
query = Query(require="forest, river", exclude="night", min_score=50)
best = query.sort("score_desc", top_n=200)
```

Every field is a keyword argument:

| Option | Title | Default | What it does |
|---|---|---|---|
| `on_missing` | On missing | `keep` | What to do with rows whose value is unknown. 'keep' (the default) means an unknown value is not grounds for exclusion. Override per filter with a mapping, e.g. {'min_area': 'drop'}. |
| `scoped` | Scoped |  | Conditional override blocks added by .when(). |
| `shape` | Shape |  | Whole-selection shaping steps, applied in the order given, after every filter and before sorting. Never cached: their verdict on a row depends on the other rows, so they do not commute with subsetting. Each is {'op': name, ...}, with the parameters of a registered shaper. |
| `sort_by` | Sort by |  | Ordering applied after filtering. |
| `top_n` | Top n |  | Keep only the first N rows after sorting. |
| `seed` | Seed |  | Seed for sort_by='random', so a sample is repeatable. |

Attributes of the class:

- `entity: ClassVar[str] = "post"`: The kind of thing the query searches: `"post"` or `"pool"`. `Query` and `PoolQuery` each set it.

### QueryBase.filter_values {#QueryBase-filter_values}

```python
QueryBase.filter_values() -> dict[str, Any]
```

The filter fields that were set. The query's own options, such as its order,
are left out.

### QueryBase.steps {#QueryBase-steps}

```python
QueryBase.steps() -> tuple[FilterStep, ...]
```

The filter steps, the cheapest first.

This tuple is the cache key. The first few steps of it name a partly filtered
frame that another query can reuse.

### QueryBase.cache_key {#QueryBase-cache_key}

```python
QueryBase.cache_key() -> tuple
```

The query's filter steps and `when` blocks as a value that can be hashed:
what the cache keeps its frames by.

### QueryBase.identity {#QueryBase-identity}

```python
QueryBase.identity() -> tuple
```

Everything that decides which rows this query returns, as a value that can be
hashed.

It is `cache_key` with the shaping, the order and the limit. Those do not
change a cached frame, but they do change the result: "the top 50" is not
"all of them". A query inside another (the bridge between posts and pools) is
identified by this, so the outer step's cache key changes whenever the inner
result could.

### QueryBase.steps_describe_result {#QueryBase-steps_describe_result}

```python
QueryBase.steps_describe_result() -> bool
```

Whether this query's result is exactly the frame that `steps()` describes.

Only then may a result be labelled with its steps, because that label is a
cache key. It says "this frame is every row that matches these filters". A
`when` block narrows further, and a sort or `top_n` reorders or cuts, so
with any of them the label would be false. A later query with the same first
steps would then get a frame with rows already missing.

### QueryBase.explain {#QueryBase-explain}

```python
QueryBase.explain() -> list[dict[str, Any]]
```

What this query will do, step by step and in order, for `--explain` and for
a UI.

### QueryBase.where {#QueryBase-where}

```python
QueryBase.where(name: str | None = None, /, **values: Any) -> QueryBase
```

Return a copy with more filters set.

For example:

```python
print(ws.count(Query().where(min_score=100)))  # 3
```

It takes any registered filter by name, including one that a type checker
does not yet know as a keyword argument. It is also how a UI builds a query
one field at a time.

The filters are keyword arguments, as in `.where(min_score=300)`, and
`values` holds them. `name` is not used: giving it raises a UsageError.

### QueryBase.when {#QueryBase-when}

```python
QueryBase.when(**kwargs: Any) -> QueryBase
```

Apply overrides only to the rows that match a condition.

The condition is made of the keys `media`, `ratings`, `extensions`,
`min_date` and `max_date`, which select those rows. Every other key is an
override applied to them.

For example:

```python
videos = Query(min_area=640 * 480).when(media={"video"}, min_duration=5)
print(len(videos.scoped))  # 1
```

Here `media` is the condition, and `min_duration` the override.

`kwargs` holds the condition and the overrides together.

Without a condition it raises a ConfigError.

### QueryBase.shaped {#QueryBase-shaped}

```python
QueryBase.shaped(op: str, **params: Any) -> QueryBase
```

Add a shaping step.

The steps run in the order they are added, and the order matters.
`.shaped("min_group_size", ...).shaped("limit_per", ...)` drops the thin
groups and then levels what is left. The reverse order gives a different
result.

`op` is the step's name, and `params` are its settings as keyword
arguments.

### QueryBase.top_percent {#QueryBase-top_percent}

```python
QueryBase.top_percent(
    q: float,
    *,
    by: str = "score",
    within: str | None = None,
) -> QueryBase
```

Keep the best `q` of the selection, or of each group.

For example:

```python
print(len(ws.collect(Query(require="forest").top_percent(0.25))))  # 3
```

`q` is a fraction, so 0.05 keeps the best 5%. `by` is what ranks the
posts: `score`, `fav_count`, `date`, `id` or `file_size`.
`within` names a grouping, such as `"year"`, and the best `q` of each
group is then kept.

### QueryBase.limit_per {#QueryBase-limit_per}

```python
QueryBase.limit_per(group: str, n: int, **params: Any) -> QueryBase
```

Keep at most `n` posts from any one group.

For example:

```python
print(len(ws.collect(Query(require="forest").limit_per("artist", 2))))  # 4
```

`group` names the grouping, and `params` are the step's other settings as
keyword arguments.

### QueryBase.min_group_size {#QueryBase-min_group_size}

```python
QueryBase.min_group_size(group: str, n: int, **params: Any) -> QueryBase
```

Drop groups with fewer than `n` posts.

`group` names the grouping, and `params` are the step's other settings as
keyword arguments.

### QueryBase.sort {#QueryBase-sort}

```python
QueryBase.sort(
    by: str,
    *,
    top_n: int | None = None,
    seed: int | None = None,
) -> QueryBase
```

A copy of the query sorted by `by`, such as `"score_desc"`. `top_n`
keeps only that many from the top, and `seed` fixes a random order.

For example:

```python
best = ws.collect(query.sort("score_desc", top_n=2))
print(best.df["id"].to_list())  # [9, 1]
```

### QueryBase.limit {#QueryBase-limit}

```python
QueryBase.limit(n: int) -> QueryBase
```

A copy of the query that keeps only the first `n` in its order.

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## ScopedBlock {#ScopedBlock}

An override for some rows: `overrides` apply only to the rows that match
`condition`.

It compiles to `~cond | (cond & overrides)`, so rows outside the condition pass
through unchanged. This is how one query sets a threshold for each kind of media.
"Images of at least 1 MP, videos of at least 720p" is two blocks over the same
column.

Every field is a keyword argument:

| Option | Title | Default | What it does |
|---|---|---|---|
| `condition` | Condition |  | The filters that pick the rows the overrides apply to, by filter name. |
| `overrides` | Overrides |  | The filters applied only to those rows, by filter name. |

### ScopedBlock.cache_key {#ScopedBlock-cache_key}

```python
ScopedBlock.cache_key(entity: str) -> tuple
```

The block's condition and overrides as a value that can be hashed, for the
cache.

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## build_query_model {#build_query_model}

```python
build_query_model(entity: str, class_name: str) -> type[QueryBase]
```

Make a query class from every filter registered for an entity.

This is the one place where a registered filter becomes a keyword argument, which
is why adding a filter needs no edit here.

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## PostSet {#PostSet}

```python
PostSet(
    df: pl.DataFrame,
    query: QueryBase | None = None,
    workspace: Workspace | None = None,
    origin: str = "",
    meta: dict[str, Any] = {},
)
```

A selection of posts read into memory, with how it was made.

It carries its query and where it came from, so a later stage can say what it is
working on. That matters when a download names files after it, and when the posts
come from pools and have an order to keep.

### PostSet.ids {#PostSet-ids}

```python
PostSet.ids() -> list[int]
```

The posts' ids, in order.

### PostSet.md5s {#PostSet-md5s}

```python
PostSet.md5s() -> list[str]
```

The posts' md5s, in order.

### PostSet.urls {#PostSet-urls}

```python
PostSet.urls(variant: str = "original", *, base_url: str | None = None) -> pl.Series
```

Each post's file URL in one of the site's CDN variants, such as `original`,
`sample` or `preview` on e621. It is null where the site has no such
file.

The URLs are built by the site's rule, as the downloader builds them.
`base_url` points at a mirror.

`variant` names the variant, and is `original` by default.

### PostSet.thumbnail_urls {#PostSet-thumbnail_urls}

```python
PostSet.thumbnail_urls() -> pl.Series
```

Each post's thumbnail URL, as the site makes it, for a UI to show straight
from the CDN. It is null where there is none: a Flash post on e621, or every
post on a site that declares no thumbnail variant.

### PostSet.page_urls {#PostSet-page_urls}

```python
PostSet.page_urls() -> pl.Series
```

Each post's page on the site, or null if the site names none.

### PostSet.head {#PostSet-head}

```python
PostSet.head(n: int = 20) -> PostSet
```

The first `n` posts.

### PostSet.sample {#PostSet-sample}

```python
PostSet.sample(n: int, seed: int | None = None) -> PostSet
```

`n` posts at random. Without a seed, one is drawn and kept in the result's
`meta["seed"]`, so the same sample can be drawn again.

For example:

```python
picked = ws.collect(Query(require="forest")).sample(3, seed=1)
print(len(picked))  # 3
```

### PostSet.sort_by {#PostSet-sort_by}

```python
PostSet.sort_by(column: str, *, descending: bool = False) -> PostSet
```

The posts ordered by `column`, with unknown values last and ties by id. A
cut of the top N among equal scores is then the same every time.

`descending=True` puts the highest first.

### PostSet.refine {#PostSet-refine}

```python
PostSet.refine(query: QueryBase) -> PostSet
```

Filter further, reusing the workspace cache where it can.

A set that has no workspace raises a ConfigError.

### PostSet.select {#PostSet-select}

```python
PostSet.select(query: QueryBase) -> PostSet
```

Filter further, reusing the workspace cache where it can.

A set that has no workspace raises a ConfigError.

### PostSet.sample_weighted {#PostSet-sample_weighted}

```python
PostSet.sample_weighted(
    n: int,
    weights: pl.Series | pl.Expr | str,
    *,
    seed: int | None = None,
) -> PostSet
```

Sample `n` posts in proportion to `weights`, each post at most once.

polars' `DataFrame.sample` takes no weights, so this is done here. Each row
draws a uniform `u` and is keyed on `u ** (1 / w)`, and the `n` largest
keys are kept (the Efraimidis-Spirakis method). The same seed gives the same
sample.

Without `seed` one is chosen, and it is kept in `meta["seed"]`.

### PostSet.save {#PostSet-save}

```python
PostSet.save(path: str | Path) -> Path
```

Write the selection to a file, so a later run can use it without running the
query again.

For example:

```python
posts.save("picked.parquet")
again = PostSet.load("picked.parquet", ws)
print(len(again) == len(posts))  # True
```

The file also holds the names of the posts' tags, when the set has a
workspace. A database numbers its tags again each time it is built, so
[`load`](#PostSet-load) needs the names to find the same tags in a rebuilt one.

### PostSet.load {#PostSet-load}

```python
PostSet.load(path: str | Path, workspace: Workspace | None = None) -> PostSet
```

Called on the class itself.

A set saved with [`save`](#PostSet-save), read back for `workspace`.

With a workspace, each post's tags are found by name in that workspace's
database, so a set saved before the database was rebuilt keeps its tags. A
tag that database no longer has is left out, and `meta["tags_not_found"]`
names it. A file saved without a workspace, or by an older BooruLab, holds
no names, and its tags are read as they were saved.

### PostSet.union {#PostSet-union}

```python
PostSet.union(other: PostSet) -> PostSet
```

Posts in either set. Duplicates are removed, and this set's posts come first.

For example:

```python
forest = ws.collect(Query(require="forest"))
lake = ws.collect(Query(require="lake"))
print(len(forest), len(lake), len(forest.union(lake)))  # 10 3 11
```

It makes several batches that share one folder into one selection before
anything is downloaded, where the duplicates can be seen.

### PostSet.intersect {#PostSet-intersect}

```python
PostSet.intersect(other: PostSet) -> PostSet
```

Posts in both sets.

### PostSet.difference {#PostSet-difference}

```python
PostSet.difference(other: PostSet) -> PostSet
```

Posts in this set but not the other.

### PostSet.symmetric_difference {#PostSet-symmetric_difference}

```python
PostSet.symmetric_difference(other: PostSet) -> PostSet
```

Posts in exactly one of the two sets.

### PostSet.unique {#PostSet-unique}

```python
PostSet.unique() -> PostSet
```

Drop repeated posts, keeping the first occurrence.

### PostSet.tag_counts {#PostSet-tag_counts}

```python
PostSet.tag_counts(
    *,
    category: str | None = None,
    limit: int | None = None,
) -> pl.DataFrame
```

How often each tag occurs in this selection, the commonest first.

For example:

```python
forest = ws.collect(Query(require="forest"))
print(forest.tag_counts(limit=1)["name"].to_list())  # ['forest']
```

This is the count within the selection, not the tag's `post_count` across
the site. The balance that matters is the balance of the set being built.

`category` counts one tag category's tags only, and `limit` keeps that
many of the commonest.

### PostSet.rarity {#PostSet-rarity}

```python
PostSet.rarity(*, category: str | None = None) -> pl.Series
```

For each post, how often its rarest tag occurs in this selection.

Weighting by the inverse of frequency is built from this number. A post whose
rarest tag appears twice is a much better pick for coverage than one whose
rarest tag appears a thousand times.

`category` counts one tag category's tags only.

### PostSet.associated_tags {#PostSet-associated_tags}

```python
PostSet.associated_tags(
    n: int = 30,
    *,
    category: str | Sequence[str] | None = None,
    min_posts: int = 3,
    min_share: float = 0.02,
    exclude: Iterable[str] = (),
    sample: int | None = None,
    seed: int = 0,
) -> pl.DataFrame
```

The tags most characteristic of this selection: common here, and much more
common here than across the site. See `boorulab.related`.

`exclude` takes tag names to leave out, such as the tags that chose these
posts. `sample` limits how many posts are counted (all of them by default).

`n` is how many tags to give. `category` keeps one tag category or
several, by the site's names. A tag is given only when it is on at least
`min_posts` of the posts counted, and on at least the share `min_share`
of them (2% by default). `seed` picks a different sample.

### PostSet.tag_names {#PostSet-tag_names}

```python
PostSet.tag_names(index: int) -> list[str]
```

One row's tags as names, looked up in the vocabulary.

Posts that come with no database raise a ConfigError, because their tags
cannot be named.

Source: [`boorulab/collect/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/collect/__init__.py)

## PoolSet {#PoolSet}

```python
PoolSet(
    df: pl.DataFrame,
    query: QueryBase | None = None,
    workspace: Workspace | None = None,
)
```

A selection of pools read into memory, with their statistics.

It is to pools what [`PostSet`](#PostSet) is to posts. `posts()` gives the posts of
those pools, in page order, ready to download.

### PoolSet.ids {#PoolSet-ids}

```python
PoolSet.ids() -> list[int]
```

The pools' ids, in order.

### PoolSet.names {#PoolSet-names}

```python
PoolSet.names() -> list[str]
```

The pools' names, in order.

### PoolSet.head {#PoolSet-head}

```python
PoolSet.head(n: int = 20) -> PoolSet
```

The first `n` pools.

### PoolSet.posts {#PoolSet-posts}

```python
PoolSet.posts(query: QueryBase | None = None, **criteria: Any) -> PostSet
```

The posts of these pools, in pool order and then page order.

`query` or keyword criteria narrow them further, as in "the safe pages that
score over 100". They go through the ordinary post query and its cache.

The keyword `criteria` are post filters, as `Query` takes them.

A set that has no workspace raises a ConfigError.

Source: [`boorulab/collect/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/collect/__init__.py)

## Page {#Page}

```python
Page(posts: PostSet, offset: int, limit: int, total: int | None = None)
```

One page of a query's matches, in its order: what a GUI's grid shows at a time.

`total` is how many posts match in all (None when not asked for). With it a UI
can say "201-300 of 4,120" and know whether there is a next page.

### Page.has_more {#Page-has_more}

```python
Page.has_more: bool
```

Whether more posts follow this page.

### Page.next_offset {#Page-next_offset}

```python
Page.next_offset: int | None
```

Where the next page starts, or None after the last.

### Page.as_dict {#Page-as_dict}

```python
Page.as_dict() -> dict[str, Any]
```

The page as plain data: where it starts, its post ids, and whether more follow.

Source: [`boorulab/collect/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/collect/__init__.py)
