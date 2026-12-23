---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Databases and exports

Building a database from an export, adding to one, writing part of one out as an export, and where a workspace keeps its files. Import each name from `boorulab`, as in `from boorulab import build_from_export`. [Databases and sites](../../python/sites-and-data.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## build_from_export {#build_from_export}

```python
build_from_export(
    root: str | Path,
    directory: str | Path,
    *,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    force: bool = False,
    memory: str | int | float | MemoryBudget | None = None,
    keep_intermediate: bool = False,
    site: Site | str | None = None,
) -> dict[str, BuildReport]
```

Build the database under `root` from the export in `directory`.

Nothing is built when the database was already built from this export as it
stands, unless `force` is set. `site` defaults to the export's site, and must
match it if given.

`memory` is the most memory the build may use, as [`MemoryBudget.parse`](#MemoryBudget-parse)
reads it. `keep_intermediate=True` keeps the build's working files.

An export of another site raises a ConfigError, and an export with no posts
raises a [`MalformedExportError`](errors.md#MalformedExportError).

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/db/from_export.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/from_export.py)

## append_export {#append_export}

```python
append_export(
    root: str | Path,
    directory: str | Path,
    *,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> BuildReport
```

Add the posts in the export at `directory` that the database under `root`
does not have yet. Returns a report of what was added.

All of it is added or none of it: an append that is stopped leaves the database
as it was.

With no database under `root`, it raises a [`DbNotFoundError`](errors.md#DbNotFoundError).

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/db/append.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/append.py)

## write_database_export {#write_database_export}

```python
write_database_export(
    workspace: Workspace,
    query: QueryBase,
    directory: str | os.PathLike[str],
    *,
    columns: Iterable[str] | None = None,
    format: ExportFormat = "parquet",
    tags: Literal["used", "all"] = "used",
    pools: bool = True,
    aliases: bool = True,
    replace: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> ExportReport
```

Write what `query` selects from `workspace` as a BooruLab export.

Posts keep their columns (`columns` picks the optional ones), with tags as
names. The tags table holds the tags the posts use (`tags="all"` for every
tag), with their counts across the site. A database built from the export then
ranks related tags and picks "rarest" names exactly as this one does. Pools that
hold any of the posts are written whole, and so are aliases that point at the
exported tags.

Memory follows one part of the database at a time. The selection is first reduced
to its ids (4 bytes a post). Then each stored part is read, narrowed to those
ids, and written out 50,000 rows at a time.

`directory` is the folder to write, and `format` the file format.
`pools=False` and `aliases=False` leave those tables out, and
`replace=True` writes over an export already there.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/database_export.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/database_export.py)

## ExportReport {#ExportReport}

```python
ExportReport(
    directory: str,
    posts: int,
    tags: int,
    pools: int,
    aliases: int,
    bytes: int,
    format: str,
)
```

What `db export` wrote.

### ExportReport.as_dict {#ExportReport-as_dict}

```python
ExportReport.as_dict() -> dict[str, Any]
```

The report as plain data.

### ExportReport.describe {#ExportReport-describe}

```python
ExportReport.describe() -> str
```

One line for a person: how many posts, tags, pools and aliases were written,
where, in which format and how large.

Source: [`boorulab/database_export.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/database_export.py)

## Manifest {#Manifest}

```python
Manifest(
    site: str,
    source: dict[str, Any] = {},
    tables: dict[str, dict[str, Any]] = {},
    format: str = "parquet",
    tag_counts: str = "site",
    site_posts: int | None = None,
    site_posts_estimated: bool = False,
    min_id: int | None = None,
    max_id: int | None = None,
    created_at: str = "",
    updated_at: str = "",
    cursor: dict[str, Any] = {},
    notes: dict[str, Any] = {},
    boorulab: str = "boorulab-export",
    version: int = 1,
)
```

What an export is, as plain data. It is saved as `manifest.json`.

More about some of its fields:

- `tables`: Each table by name: its `files`, its `rows`, its `columns`, and the `blank` columns it has no values for.
- `tag_counts`: Where the tag counts come from. `"site"` means they are the site's own, across every post it has. `"local"` means they were counted within these posts only.
- `site_posts`: How many posts the site has, when known. Site-wide tag counts are out of this number, and a ranking of related tags compares against it.
- `cursor`: Where an API fetch can continue from (`boorulab api sync`).

### Manifest.rows {#Manifest-rows}

```python
Manifest.rows(table: str = "posts") -> int
```

How many rows `table` holds.

### Manifest.as_dict {#Manifest-as_dict}

```python
Manifest.as_dict() -> dict[str, Any]
```

The manifest as plain data.

### Manifest.save {#Manifest-save}

```python
Manifest.save(directory: str | os.PathLike[str]) -> Path
```

Write the manifest into `directory`, whole.

### Manifest.load {#Manifest-load}

```python
Manifest.load(directory: str | os.PathLike[str]) -> Manifest
```

Called on the class itself.

The manifest of the export in `directory`. It is refused if it is missing
or from a newer BooruLab.

A folder that is not a BooruLab export raises a
[`MalformedExportError`](errors.md#MalformedExportError).

Source: [`boorulab/exchange.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/exchange.py)

## read_manifest {#read_manifest}

```python
read_manifest(directory: str | os.PathLike[str]) -> Manifest
```

The manifest of the export in `directory`.

Source: [`boorulab/exchange.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/exchange.py)

## DbPaths {#DbPaths}

```python
DbPaths(root: Path)
```

Where a workspace's built Parquet files are.

It only works out paths: making one creates nothing.

### DbPaths.of {#DbPaths-of}

```python
DbPaths.of(root: str | os.PathLike[str]) -> DbPaths
```

Called on the class itself.

The paths of the database under `root`.

### DbPaths.db_dir {#DbPaths-db_dir}

```python
DbPaths.db_dir: Path
```

The folder of the built tables.

### DbPaths.posts {#DbPaths-posts}

```python
DbPaths.posts: Path
```

The folder of the posts' Parquet files, each holding one range of scores.

It is a folder, not one file, for two reasons. The build writes within a
memory limit and cannot add to a single Parquet file. And polars skips whole
files by their statistics, which skips more than it can inside one file.

### DbPaths.posts_glob {#DbPaths-posts_glob}

```python
DbPaths.posts_glob: Path
```

What to give `scan_parquet` to read every post.

### DbPaths.tags {#DbPaths-tags}

```python
DbPaths.tags: Path
```

The tag vocabulary table.

### DbPaths.pools {#DbPaths-pools}

```python
DbPaths.pools: Path
```

The pools table.

### DbPaths.pool_members {#DbPaths-pool_members}

```python
DbPaths.pool_members: Path
```

The table of each pool's posts, in order.

### DbPaths.pool_stats {#DbPaths-pool_stats}

```python
DbPaths.pool_stats: Path
```

The table of each pool's statistics.

### DbPaths.tag_aliases {#DbPaths-tag_aliases}

```python
DbPaths.tag_aliases: Path
```

Old tag names and the tags they now mean. The table is optional.

### DbPaths.extra_dir {#DbPaths-extra_dir}

```python
DbPaths.extra_dir: Path
```

Where the extra tables a site or an extension declares are built.

### DbPaths.extra_table {#DbPaths-extra_table}

```python
DbPaths.extra_table(name: str) -> Path
```

One extra table (`boorulab.db.extra`).

### DbPaths.history_dir {#DbPaths-history_dir}

```python
DbPaths.history_dir: Path
```

Where the ledgers are, one Parquet file for each name.

### DbPaths.history {#DbPaths-history}

```python
DbPaths.history(name: str) -> Path
```

The ledger named `name`.

### DbPaths.meta {#DbPaths-meta}

```python
DbPaths.meta: Path
```

The build's report: the values each column was seen to hold, how many were
missing, and the check for badly split rows.

### DbPaths.work_dir {#DbPaths-work_dir}

```python
DbPaths.work_dir: Path
```

Working space for unpacked CSV files and Parquet files in the making.

### DbPaths.cache_dir {#DbPaths-cache_dir}

```python
DbPaths.cache_dir: Path
```

Files kept to save fetching them again. Anything here may be deleted.

### DbPaths.thumbnails {#DbPaths-thumbnails}

```python
DbPaths.thumbnails(site: str) -> Path
```

The shared thumbnail cache for one site: `<md5[:2]>/<md5>.<ext>`.

Source: [`boorulab/paths.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/paths.py)

## ensure_dirs {#ensure_dirs}

```python
ensure_dirs(*paths: str | os.PathLike[str]) -> None
```

Create folders, with their parents. It is the only place the library creates one.

`paths` are the folders.

Source: [`boorulab/paths.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/paths.py)

## safe_name {#safe_name}

```python
safe_name(name: str, *, fallback: str = "unnamed", max_length: int = 120) -> str
```

Turn any text into one safe part of a path.

For example:

```python
print(safe_name("a/b: c?"))  # a_b_ c_
```

It never returns empty text, a reserved device name, or anything with a path
separator, so the result cannot leave its parent folder.

`fallback` is returned when nothing of `name` is left, and the result is cut
to `max_length` characters.

Source: [`boorulab/paths.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/paths.py)

## MemoryBudget {#MemoryBudget}

```python
MemoryBudget(
    fraction: float | None = 0.5,
    absolute: int | None = None,
    floor: int = 268435456,
    ceiling: int | None = None,
)
```

How much memory a build may use.

It is either a share of what is free now, or a fixed amount. `"50%"`, `"4GB"`
and `"4.5 gb"` are all read.

The default takes half of what is free, not half of what is installed. A machine
with a browser and an editor open has far less to give than it has installed, and
what matters is how much can be taken without swapping.

### MemoryBudget.parse {#MemoryBudget-parse}

```python
MemoryBudget.parse(spec: str | int | float | None) -> MemoryBudget
```

Called on the class itself.

Read a budget from text or a number of bytes. None gives the default.

For example:

```python
budget = MemoryBudget.parse("2GB")
```

Text that cannot be read as a budget raises a ConfigError, and so does an
amount below zero, infinity or nan. A small amount, zero included, is raised to
`floor` when the budget is resolved.

### MemoryBudget.resolve {#MemoryBudget-resolve}

```python
MemoryBudget.resolve() -> int
```

The budget in bytes, given what is free now.

### MemoryBudget.describe {#MemoryBudget-describe}

```python
MemoryBudget.describe() -> str
```

The budget as text for a person, such as `4.00 GB (50% of 8.00 GB available)`.

Source: [`boorulab/memory.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/memory.py)

## FilterCache {#FilterCache}

```python
FilterCache(max_bytes: int = 536870912)
```

Keeps the frame that each run of filter steps gives, by those steps.

It is held within a limit in bytes, and the frames used longest ago are dropped
first. A cache with no limit, on a machine already short of memory, would swap
one speed problem for a worse one.

It is safe to share between threads. A GUI runs a profile on a worker thread
while the person goes on browsing on another, and both reach this cache through
the same Workspace. One lock makes them take turns. The lock is held across a
collect, so a second collect waits for the first. On a machine short of memory
that is the right order anyway, since two large collects at once would start it
swapping. `count` only peeks ([`peek`](#FilterCache-peek)), which never waits, and `preview`
never comes here, so both stay fast.

### FilterCache.bytes_held {#FilterCache-bytes_held}

```python
FilterCache.bytes_held: int
```

The memory the cached frames take.

### FilterCache.clear {#FilterCache-clear}

```python
FilterCache.clear() -> None
```

Drop every cached frame.

### FilterCache.put {#FilterCache-put}

```python
FilterCache.put(key: tuple[FilterStep, ...], frame: pl.DataFrame) -> None
```

Keep `frame` for the steps `key`, unless it is larger than the cache.

### FilterCache.peek {#FilterCache-peek}

```python
FilterCache.peek(steps: tuple[FilterStep, ...]) -> pl.DataFrame | None
```

The frame kept for exactly `steps`, if there is one and the cache is free.
It returns `None` instead of waiting while another thread holds the cache.

### FilterCache.longest_prefix {#FilterCache-longest_prefix}

```python
FilterCache.longest_prefix(
    steps: tuple[FilterStep, ...],
) -> tuple[int, pl.DataFrame | None]
```

The longest run of the first steps of `steps` that the cache holds exactly.

### FilterCache.best_source {#FilterCache-best_source}

```python
FilterCache.best_source(
    steps: tuple[FilterStep, ...],
) -> tuple[pl.DataFrame | None, tuple[FilterStep, ...], bool]
```

The cheapest cached frame to start from, and what still has to be applied.

A frame need not match the first steps exactly to be reused. A frame filtered
to `min_score >= 100` holds every row a `min_score >= 150` query wants,
so it can be the starting point if the tighter step is applied on top. That
matters because batches share a filter far more often than they share its
exact value. Three batches that want scores over 100, 150 and 200 have no
steps in common when values must be equal, and each would scan the table
again.

Returns the frame, the steps still to apply, and whether the match was exact.

### FilterCache.resolve {#FilterCache-resolve}

```python
FilterCache.resolve(
    steps: tuple[FilterStep, ...],
    base: pl.LazyFrame,
    ctx: FilterContext,
    *,
    store_intermediates: bool = True,
) -> pl.DataFrame
```

Apply `steps` to `base`, reusing what is cached and adding to it.

`ctx` is the filters' context. `store_intermediates=False` does not keep
the frames between the steps.

### FilterCache.worth_keeping {#FilterCache-worth_keeping}

```python
FilterCache.worth_keeping(rows: int, base: pl.LazyFrame) -> bool
```

Whether a frame of `rows` rows of `base` would be kept: it is kept at no
more than half the limit. This is asked before a frame is built, because
building one only to refuse it costs its whole size in memory for nothing.

Source: [`boorulab/cache.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/cache.py)

## CacheStats {#CacheStats}

```python
CacheStats(
    lookups: int = 0,
    hits: int = 0,
    partial_hits: int = 0,
    misses: int = 0,
    steps_applied: int = 0,
    steps_skipped: int = 0,
    evictions: int = 0,
    stored_bytes: int = 0,
)
```

What the cache did, for reports and for tests that check reuse.

### CacheStats.hit_rate {#CacheStats-hit_rate}

```python
CacheStats.hit_rate: float
```

The share of lookups the cache answered.

### CacheStats.describe {#CacheStats-describe}

```python
CacheStats.describe() -> str
```

One line for a person: the lookups, how many were hits, and how many filter
steps were reused.

Source: [`boorulab/cache.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/cache.py)
