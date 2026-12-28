---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# More names

What the library's main names take and return, and a few functions beside them. Each is imported from its own module, which its entry names. These may change between versions more freely than the names `from boorulab import ...` gives. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## TagVocab {#TagVocab}

Import it with `from boorulab.db.tags import TagVocab`.

```python
TagVocab(
    names: pl.Series,
    categories: pl.Series,
    post_counts: pl.Series,
    sorted_names: pl.Series,
    sorted_ids: pl.Series,
    site: Site | None = None,
)
```

A database's tags: each tag's name, id, category and post count, and the lookups
a query makes over them. A workspace's is `ws.vocab`.

A build numbers the tags in order of post count, so the most-used tags have the
lowest ids. Tags added later, by appending an export, are numbered after them.
The names are kept twice, in id order and sorted, so a lookup by name is a binary
search.

### TagVocab.load {#TagVocab-load}

```python
TagVocab.load(
    path: Path,
    site: Site | None = None,
    *,
    aliases: Path | None = None,
) -> TagVocab
```

Called on the class itself.

The vocabulary in the file `path`. With `aliases`, the alias table in the
file `aliases` is read too.

`site` is the site the tags are from, and the default site is used without
one.

### TagVocab.from_names {#TagVocab-from_names}

```python
TagVocab.from_names(
    names: list,
    categories: Mapping[str, int],
    site: Site | None = None,
) -> TagVocab
```

Called on the class itself.

A small vocabulary of `names`, numbered in order. Each takes its category
code from `categories`, or 0 when none is given. It is for posts with no
database behind them, such as a live search's, whose tags come as names.

`site` is the site the tags are from, and the default site is used without
one.

### TagVocab.names {#TagVocab-names}

```python
TagVocab.names: pl.Series
```

Every tag's name, in id order.

### TagVocab.categories {#TagVocab-categories}

```python
TagVocab.categories: pl.Series
```

Every tag's category code, in id order.

### TagVocab.post_counts {#TagVocab-post_counts}

```python
TagVocab.post_counts: pl.Series
```

How many posts each tag is on, in id order.

### TagVocab.id_of {#TagVocab-id_of}

```python
TagVocab.id_of(name: str) -> int | None
```

The id of the tag `name`, or None when there is no such tag.

It is a binary search over the sorted names, which costs a microsecond and
needs no dictionary of every name.

### TagVocab.name_of {#TagVocab-name_of}

```python
TagVocab.name_of(local_id: int) -> str
```

The name of the tag whose id is `local_id`.

### TagVocab.alias_of {#TagVocab-alias_of}

```python
TagVocab.alias_of(name: str) -> str | None
```

The tag that `name` is an old name for, when the site's aliases say so and
that tag is here.

A site searched for an old name finds the posts of the tag it now means
(`trees` finds `tree`), and so does a query here. The target must be in
the vocabulary. Otherwise a typo could become an error about a different
name.

### TagVocab.category_of {#TagVocab-category_of}

```python
TagVocab.category_of(name: str) -> int | None
```

The category code of the tag `name`, or None when there is no such tag.

### TagVocab.post_count_of {#TagVocab-post_count_of}

```python
TagVocab.post_count_of(name: str) -> int | None
```

How many posts the tag `name` is on, or None when there is no such tag.

### TagVocab.resolve {#TagVocab-resolve}

```python
TagVocab.resolve(pattern: str) -> tuple[int, ...]
```

The ids of the tags that one query term matches.

A wildcard is expanded here, once, into a list of ids. The filter can then
compare sets of numbers, and need not run a pattern against every row of the
posts table.

A plain name is a binary search. A pattern that ends in a wildcard, such as
`art*`, is a range of the sorted names. Any other pattern is matched
against every name, narrowed by the letters the pattern begins with.

### TagVocab.search {#TagVocab-search}

```python
TagVocab.search(needle: str, limit: int = 25) -> list[dict[str, object]]
```

The tags that match what is being typed, best first, for autocomplete.

Names that start with `needle` come first, then names with a word that
starts with it (after `_` or a bracket), then the rest. Within each group
the most-used come first. A match can be anywhere in a name, because the part
people remember is often in the middle. `fores` gives `forest` before
`rainforest`.

`limit` is the most to give.

### TagVocab.search_stream {#TagVocab-search_stream}

```python
TagVocab.search_stream(
    needle: str,
    *,
    limit: int = 25,
    chunk: int = 200000,
) -> Iterator[dict[str, Any]]
```

Yield the tags that match `needle` as they are found, best first.

It is for an interface that shows results as they arrive and does not wait
for every name to be looked at. Ids are in order of use, so the first
`chunk` of names already holds the most-used matches.

`limit` is the most to give.

### TagVocab.suggest {#TagVocab-suggest}

```python
TagVocab.suggest(
    name: str,
    n: int = 3,
    *,
    cutoff: float = 0.6,
) -> list[dict[str, object]]
```

Real tags close to `name`, best first: for a typo, or for a prompt's
spelling.

`name` is read as a prompt writes it: spaces for underscores, any case, and
prompt escapes (`\(`) undone. A misspelling is compared with a limited set
of candidates, never the whole vocabulary. They are the most-used 2,000 names
that share its first three characters, the most-used 500 that share its first
character (`tial` is `tail`), and the most-used 200 that contain its
longest word.

A candidate corrects a typo only when it is a few edits away: one for a name
of up to four characters, two for up to eight, three beyond that. A candidate
that both joins or splits words and changes letters is left out. A prompt's
wording with one word more or fewer counts as well: `hands_behind_the_back`
is `hands_behind_back`. The name without its joining words (`a`, `the`
and so on) is compared too, and is looked up as an old name.

Each candidate is scored by how alike it is, with a little added for how
widely it is used. So `blue_skye` suggests `blue_sky`, and `wolfff`
suggests `wolf` before a rarer near-spelling. A candidate that scores well
behind the best is left out. `n` is how many to give.

`cutoff` is the lowest score kept, from 0 to 1.

### TagVocab.slips {#TagVocab-slips}

```python
TagVocab.slips(
    name: str,
    n: int = 3,
    *,
    rare_below: int = 100,
) -> list[dict[str, object]]
```

For a tag here that is on few posts (fewer than `rare_below`), the tags it
reads as a slip for. `sitting_on_the_ground`, on one post, is a slip for
`sitting_on_ground`.

A rare tag is mostly meant as written, so this is narrower than
[`suggest`](#TagVocab-suggest). A tag is given only when the rare one reads as a slip for
it, it is used a hundred times as much, and it is not rare itself. It must
also be in the rare tag's category, unless nobody chose that category. The
list is empty for a tag that is not here, is on no post, or is not rare.
`check_prompt`, a tag's lookup and a search's notes use it for a rare tag.

`n` is how many to give.

### TagVocab.ids_in_categories {#TagVocab-ids_in_categories}

```python
TagVocab.ids_in_categories(categories: set[int]) -> set[int]
```

The ids of every tag in `categories`, which are category codes.

Source: [`boorulab/db/tags.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/tags.py)

## PoolIndex {#PoolIndex}

Import it with `from boorulab.db.pools import PoolIndex`.

```python
PoolIndex(paths: DbPaths, *, site_has_pools: bool = True, site: str = "")
```

Lookups over a database's pool tables, which are read on first use. A workspace's
is `ws.pools`.

Making one reads nothing. A workspace with no pools export, or one that never
asks about pools, pays nothing for it.

### PoolIndex.built {#PoolIndex-built}

```python
PoolIndex.built: bool
```

Whether the pool tables have been built.

### PoolIndex.frame {#PoolIndex-frame}

```python
PoolIndex.frame: pl.DataFrame
```

Every pool with its statistics and a column to search by. It is the table a
pool query filters.

### PoolIndex.members {#PoolIndex-members}

```python
PoolIndex.members: pl.DataFrame
```

`(post_id, pool_id, position)` for every post in a pool.

### PoolIndex.by_id {#PoolIndex-by_id}

```python
PoolIndex.by_id(pool_id: int) -> dict[str, Any] | None
```

The pool whose id is `pool_id`, as a dict, or None when there is none.

### PoolIndex.by_name {#PoolIndex-by_name}

```python
PoolIndex.by_name(name: str) -> dict[str, Any] | None
```

The pool with exactly this name, as a dict, or None. Case is ignored, and a
space counts as an underscore.

### PoolIndex.resolve {#PoolIndex-resolve}

```python
PoolIndex.resolve(names_or_ids: Iterable[int | str]) -> list[int]
```

The pool ids for a mix of ids and exact names, in the order given.

An unknown name raises a [`ConfigError`](errors.md#ConfigError) that names the closest real
ones. A typo is then caught before a query matches nothing.

### PoolIndex.search {#PoolIndex-search}

```python
PoolIndex.search(text: str, *, limit: int | None = 25) -> pl.DataFrame
```

Pools whose name contains every word of `text`, in any order.

`"fun circle"` finds `My_Pool_by_Tom/Fun_Circle`. Each word matches the
start of a word in the name, so `"circ"` works and `"ircle"` does not.
The pools with the most posts come first.

`limit` is the most to give, and `limit=None` gives them all.

### PoolIndex.top {#PoolIndex-top}

```python
PoolIndex.top(
    by: str = "present_count",
    *,
    category: str | None = None,
    limit: int = 50,
    descending: bool = True,
) -> pl.DataFrame
```

The leading pools by the column `by`, such as post count, median score, how
recent, or size. `category` keeps one category's pools, and
`descending=False` gives the lowest first.

`limit` is the most to give.

A column that pools cannot be ranked by raises a ConfigError.

### PoolIndex.member_ids {#PoolIndex-member_ids}

```python
PoolIndex.member_ids(pool_ids: Iterable[int]) -> pl.Series
```

The id of every post in these pools.

### PoolIndex.positions {#PoolIndex-positions}

```python
PoolIndex.positions(pool_ids: Iterable[int]) -> pl.DataFrame
```

`(id, pool_id, pool, pool_rank, pool_position)` for the posts of these
pools.

A post in two of them takes the first pool in the order given, so a selection
has one position for each post. `pool_rank` is that order.
`sort_by="pool_order"` sorts on it before the page number.

### PoolIndex.pools_for {#PoolIndex-pools_for}

```python
PoolIndex.pools_for(post_id: int) -> pl.DataFrame
```

The pools a post belongs to, with its page number in each.

Source: [`boorulab/db/pools.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/pools.py)

## ExtraTables {#ExtraTables}

Import it with `from boorulab.db.extra import ExtraTables`.

```python
ExtraTables(paths: DbPaths, site: Site | None = None)
```

A database's extra tables. Each is read on first use and kept while its file is
unchanged. `get(name)` gives a table, and `names()` lists those built.

### ExtraTables.names {#ExtraTables-names}

```python
ExtraTables.names() -> list[str]
```

The extra tables this database has, by name.

### ExtraTables.get {#ExtraTables-get}

```python
ExtraTables.get(name: str) -> pl.DataFrame
```

The table `name`. When it is not built, a ConfigError says which export to
download. When the site declares no such table, the error says so, and that
an extension may add one.

Source: [`boorulab/db/extra.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/extra.py)

## DbStatus {#DbStatus}

Import it with `from boorulab.db.resolve import DbStatus`.

```python
DbStatus(
    root: str,
    exports: dict[str, dict[str, Any]],
    built: dict[str, dict[str, Any]],
    ready: bool,
    missing: list[str],
    stale: list[str] = [],
    unverified: list[str] = [],
    site: str = "",
    site_note: str = "",
    source: str = "",
    as_of: str = "",
    topped_up: str = "",
)
```

What a workspace has: its exports, the tables built from them, and whether they
are current. `boorulab db status` prints it, and a UI can read it.

More about some of its fields:

- `stale`: Exports that differ from the ones the database was built from, and those whose origin cannot be checked because the build predates fingerprints.
- `site`: The site the database was built from, and anything worth saying about that.
- `source`: The BooruLab export the database was built from, when it was not built from the site's own exports (an API fetch, or another database's export).
- `as_of`: The date of the posts export the database was built from (`2026-12-17`), or "" where its name gave none: what the database holds is as of that day, whatever newer export files lie beside it.
- `topped_up`: When posts newer than the exports were last added through the API (a UTC time, ISO), or "": the exports' own date says how old the rest is.

### DbStatus.lines {#DbStatus-lines}

```python
DbStatus.lines() -> list[str]
```

The status as the lines `boorulab db status` prints.

Source: [`boorulab/db/resolve.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/resolve.py)

## BuildReport {#BuildReport}

Import it with `from boorulab.db.common import BuildReport`.

```python
BuildReport(
    source: str = "",
    rows: int = 0,
    physical_lines: int = 0,
    canary_bad_md5: int = 0,
    domains: dict[str, list[str]] = {},
    nulls: dict[str, int] = {},
    notes: dict[str, object] = {},
    elapsed: float = 0.0,
    output_bytes: int = 0,
    exports: dict[str, dict[str, object]] = {},
    canary_name: str = "md5",
    site: str = "",
    site_fingerprint: str = "",
    blank_columns: dict[str, list[str]] = {},
)
```

What a build saw, as data, so a UI can show it as a table.

It is written beside the tables as `build_meta.json`, and `boorulab db status` reads it back.

More about some of its fields:

- `exports`: The export file each table was built from, by kind: its name, size and `mtime_ns`. A name alone cannot say whether the database is current, because an export downloaded again is usually called `posts.csv.gz` again.
- `canary_name`: What the check for broken rows looked at: the md5 for posts, the list of post ids for pools. Either way, a count above zero means rows were split in the wrong places.
- `site`: The name of the site profile the exports were read with. With `site_fingerprint`, a hash of what the profile declares, a database says which site it is from and notices that the profile was edited. It is blank for a database built before sites were recorded, which came from e621.
- `blank_columns`: Optional columns written with no values, by table, because the site does not supply them or this export lacks them. A query that filters on one is told so.

### BuildReport.canary_rate {#BuildReport-canary_rate}

```python
BuildReport.canary_rate: float
```

The share of posts whose md5 did not read as one.

### BuildReport.null_rate {#BuildReport-null_rate}

```python
BuildReport.null_rate(column: str) -> float
```

The share of posts with no value in `column`.

### BuildReport.emit {#BuildReport-emit}

```python
BuildReport.emit(stage: Stage) -> None
```

Send the report through `stage` as notes.

### BuildReport.save {#BuildReport-save}

```python
BuildReport.save(path: Path) -> None
```

Write the build's record to `path`, whole, with its format version.

### BuildReport.load {#BuildReport-load}

```python
BuildReport.load(path: Path) -> BuildReport
```

Called on the class itself.

The record of a build, read from `path`. One made by a newer BooruLab is
refused.

Source: [`boorulab/db/common.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/db/common.py)

## FilterStep {#FilterStep}

Import it with `from boorulab.registry import FilterStep`.

```python
FilterStep(
    spec: FilterSpec,
    value: Any,
    key: Hashable,
    on_missing: MissingPolicy = "keep",
    deps: tuple[tuple[str, Any], ...] = (),
    dep_key: Hashable = (),
)
```

A filter with a value: what the cache keeps results by.

Two steps are equal when they have the same filter, the same value in its normal
form, and the same rule for unknown values. So `min_score=300` reached in two
ways is one cache entry, and a different rule for unknown values is another. For
a filter with `depends_on`, different values of the filters it depends on are
different entries too.

More about some of its fields:

- `deps`: `(name, value)` for each filter in `spec.depends_on`, as the query set them.
- `dep_key`: The same, normalised, which is what identity compares.

### FilterStep.bind {#FilterStep-bind}

```python
FilterStep.bind(
    spec: FilterSpec,
    value: Any,
    on_missing: MissingPolicy = "keep",
    deps: tuple[tuple[str, Any], ...] = (),
) -> FilterStep
```

Called on the class itself.

A step of `spec` with `value`, with its cache key and its rule for
unknown values settled.

`on_missing` is the query's rule for unknown values, and `deps` are the
values of the filters the spec depends on.

### FilterStep.name {#FilterStep-name}

```python
FilterStep.name: str
```

The filter's name.

### FilterStep.cost {#FilterStep-cost}

```python
FilterStep.cost: int
```

The filter's cost: cheaper steps run first.

### FilterStep.describe {#FilterStep-describe}

```python
FilterStep.describe() -> str
```

The step in words, for an explanation.

### FilterStep.subsumes {#FilterStep-subsumes}

```python
FilterStep.subsumes(wanted: FilterStep) -> bool
```

Whether a frame filtered by this step holds every row that `wanted`
selects.

A batch that asks for `min_score >= 150` can then start from the frame
already filtered to `>= 100`, and need not read the table again. Batches
often share a filter and seldom share its exact value.

The answer is False unless it is certain, because a wrong True would give
wrong rows.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## FilterContext {#FilterContext}

Import it with `from boorulab.registry import FilterContext`.

```python
FilterContext(
    vocab: Any = None,
    pools: Any = None,
    store: Any = None,
    on_missing: MissingPolicy = "keep",
    extras: dict[str, Any] = {},
    values: Mapping[str, Any] = {},
    site: Any = None,
)
```

What a filter needs, beyond its own value, to build its expression.

It is given when the filter is applied and is not kept on the spec. Specs then
hold no state, and one registry serves every workspace in the process.

More about some of its fields:

- `vocab`: The database's tags: a [`TagVocab`](#TagVocab).
- `pools`: The database's pools: a [`PoolIndex`](#PoolIndex).
- `store`: The workspace, for a filter that searches something else through it.
- `on_missing`: The query's rule for rows whose value is unknown.
- `values`: The values of the filters a step named in `depends_on`, set for each step by the engine. It is empty for a filter that depends on nothing.
- `site`: The workspace's [`Site`](sites.md#Site), for a filter whose values are the site's own words, such as rating names. `None` means the default site.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## TagPipeline {#TagPipeline}

Import it with `from boorulab.tagfiles import TagPipeline`.

The steps that turn a post's tags into its line of text, in order. A pipeline is
never changed: adding or removing steps gives a new one.

Add steps with `TagPipeline.default().then(prefix("@", category="artist"))`,
and remove them by name with `.without("underscores_to_spaces")`. A pipeline
whose steps are all plain data can be saved with [`to_json`](#TagPipeline-to_json) and read back.
[`steps`](#TagPipeline-steps) describes it for a UI.

Every field is a keyword argument:

| Option | Title | Default | What it does |
|---|---|---|---|
| `ops` | Ops |  |  |

### TagPipeline.default {#TagPipeline-default}

```python
TagPipeline.default() -> TagPipeline
```

Called on the class itself.

The recommended output.

It keeps the site's content categories in the site's own order (on e621,
artists first). Underscores become spaces tag by tag, so a separator is never
rewritten. A tag that repeats is written once, and `", "` goes between
tags.

### TagPipeline.prompt {#TagPipeline-prompt}

```python
TagPipeline.prompt(syntax: str = "comfyui") -> TagPipeline
```

Called on the class itself.

A post's tags as a text-to-image prompt.

It is the default output without the tags that describe the file and not its
subject (on e621 the `meta` and `invalid` categories: `hi_res`,
`2024` and the like). Every character the prompt syntax reads as syntax is
escaped, so `3d \(artwork\)` stays a tag and does not become a weight.

`syntax` is `"comfyui"`, `"a1111"`, `"prompt_control"`, or the
characters to escape. `"comfyui"` is also right for a folder that ComfyUI's
Load Image-Text node reads, because that node parses tag files the same way.

### TagPipeline.then {#TagPipeline-then}

```python
TagPipeline.then(*ops: TagOp) -> TagPipeline
```

This pipeline with `ops` added. A `join` replaces the separator the
pipeline has, and does not add a second one.

### TagPipeline.without {#TagPipeline-without}

```python
TagPipeline.without(*names: str) -> TagPipeline
```

This pipeline without the steps named.

`names` are the steps' names.

### TagPipeline.separator {#TagPipeline-separator}

```python
TagPipeline.separator: str
```

The text the pipeline puts between tags: its last `join` step's, or `", "`.

### TagPipeline.steps {#TagPipeline-steps}

```python
TagPipeline.steps() -> list[dict[str, Any]]
```

The pipeline as rows for a UI: each step's name, its tier, and whether it can
be saved.

### TagPipeline.check {#TagPipeline-check}

```python
TagPipeline.check(
    site: Site | None = None,
    *,
    field_path: tuple = (),
    key: str | None = "ops",
) -> TagPipeline
```

Raise a ConfigError if `site` lacks a category or a rating that a step
names.

Making a pipeline checks only its shape, because a pipeline is plain data
that can be saved for one site and loaded for another. This is the check
against a site, and a run makes it before anything starts. The error's field
path points at the step, as in `("ops", 2, "category")`. `key=None`
leaves out `"ops"`, for steps held in a field of their own. Templates are
checked too, against the site's attributes.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

### TagPipeline.to_json {#TagPipeline-to_json}

```python
TagPipeline.to_json() -> str
```

The pipeline as JSON text. A pipeline with a step that holds Python code
cannot be saved: a ConfigError names the step.

### TagPipeline.from_json {#TagPipeline-from_json}

```python
TagPipeline.from_json(text: str) -> TagPipeline
```

Called on the class itself.

The pipeline that [`to_json`](#TagPipeline-to_json) wrote as `text`.

### TagPipeline.tag_table {#TagPipeline-tag_table}

```python
TagPipeline.tag_table(tag_ids: pl.Series, vocab: TagVocab) -> pl.DataFrame
```

The first tier: the steps that work tag by tag, applied to a set of distinct
tag ids.

An id past the end of the vocabulary is a rating tag that a rating step adds,
named from the site.

### TagPipeline.render {#TagPipeline-render}

```python
TagPipeline.render(
    frame: pl.DataFrame,
    table: pl.DataFrame,
    vocab: TagVocab,
    *,
    extra: Mapping[str, Any] | None = None,
    offset: int = 0,
    total: int | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]
```

The second tier, for one chunk of posts: `(id, line)` for every post, and
the entries.

The entries frame `(id, text, category)` is what the lines are made of,
before any step that changes a whole line. Tag counts taken from it therefore
agree with the files.

`frame` holds the chunk's posts, and `table` is what [`tag_table`](#TagPipeline-tag_table)
gave. `extra` adds attributes that a template can use. `offset` and
`total` say where the chunk is in the whole selection, for a template that
reads a post's place in it.

### TagPipeline.lines {#TagPipeline-lines}

```python
TagPipeline.lines(
    posts: pl.DataFrame | PostSet,
    vocab: TagVocab | None = None,
    *,
    extra: Mapping[str, Any] | None = None,
) -> pl.DataFrame
```

`(id, line)` for a small selection, all at once. Use the tag file writer
for a large one.

`vocab` is taken from a PostSet's workspace when not given, and `extra`
adds attributes that a template can use.

Without a vocabulary it raises a ConfigError.

Source: [`boorulab/tagfiles/pipeline.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/tagfiles/pipeline.py)

## TagFileReport {#TagFileReport}

Import it with `from boorulab.tag_writer import TagFileReport`.

```python
TagFileReport(
    df: pl.DataFrame,
    counts: pl.DataFrame,
    elapsed: float = 0.0,
    dest: str = "",
    site: Any = None,
)
```

What the tag file writer did for each post, and what the files contain.

`df` is `(id, path, status)`. The status is `written`, `unchanged`,
`no_file` (the post's file was never saved, so no tag file was written),
`separate` (written to the `tag_files_no_post` folder) or `cancelled` (the
run was stopped before reaching it, and running again finishes the job).

`counts` is `(tag, category, count)` over every file written or found
unchanged, taken from the entries the lines were joined from. `category` is
null for a tag that a step put before or after the others, which belongs to no
category.

More about some of its fields:

- `site`: The site whose category names the counts are filed under.

### TagFileReport.summary {#TagFileReport-summary}

```python
TagFileReport.summary() -> dict[str, int]
```

How many posts ended in each status.

### TagFileReport.describe {#TagFileReport-describe}

```python
TagFileReport.describe() -> str
```

The report in one line: the count of each status, and the time taken.

### TagFileReport.as_dict {#TagFileReport-as_dict}

```python
TagFileReport.as_dict() -> dict[str, Any]
```

The report as plain data: the folder, the count of each status, how many
distinct tags, and the time taken.

### TagFileReport.save {#TagFileReport-save}

```python
TagFileReport.save(path: str | os.PathLike[str]) -> Path
```

Write each post's outcome to a parquet file at `path`, in the shape the
other reports save.

### TagFileReport.tag_counts {#TagFileReport-tag_counts}

```python
TagFileReport.tag_counts(category: str | None = None) -> pl.DataFrame
```

`(tag, count)`, most common first. With `category`, only that category's
tags.

### TagFileReport.save_counts {#TagFileReport-save_counts}

```python
TagFileReport.save_counts(directory: str | os.PathLike[str]) -> list[Path]
```

Write `tags.csv`, and one `<category>.csv` for each category present,
into `directory`.

Rows are sorted by count, highest first, then by name. Every file is made
from the same counts, so `tags.csv` and the category files always agree.

Source: [`boorulab/tag_writer.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/tag_writer.py)

## ResizeReport {#ResizeReport}

Import it with `from boorulab.images import ResizeReport`.

```python
ResizeReport(df: pl.DataFrame, elapsed: float = 0.0, output_dir: str = "")
```

What happened to every file, as data.

The statuses are `resized` (made smaller), `converted` (format changed, size
kept), `reencoded` (`on_no_work="reencode"`), `copied` (needed nothing, and
was copied byte for byte to `output_dir`), `unchanged` (needed nothing, and
was left in place), `skipped` (an output newer than its source is already
there), `not_image` (a video or a Flash file, copied or left), `failed` (with
the reason) and `cancelled`.

### ResizeReport.empty {#ResizeReport-empty}

```python
ResizeReport.empty() -> ResizeReport
```

Called on the class itself.

A report of a resize that had nothing to do.

### ResizeReport.summary {#ResizeReport-summary}

```python
ResizeReport.summary() -> dict[str, int]
```

How many files ended in each status.

### ResizeReport.failed {#ResizeReport-failed}

```python
ResizeReport.failed: pl.DataFrame
```

The files that could not be processed.

### ResizeReport.done {#ResizeReport-done}

```python
ResizeReport.done: pl.DataFrame
```

The files that ended well: resized, converted, re-encoded, copied, or already as wanted.

### ResizeReport.describe {#ResizeReport-describe}

```python
ResizeReport.describe() -> str
```

The report in one line: the count of each status, the megabytes in and out,
and the time taken.

### ResizeReport.as_dict {#ResizeReport-as_dict}

```python
ResizeReport.as_dict() -> dict[str, Any]
```

The report as plain data, with each status's count.

### ResizeReport.save {#ResizeReport-save}

```python
ResizeReport.save(path: str | os.PathLike[str]) -> Path
```

Write the per-file outcomes to a parquet file at `path`.

Source: [`boorulab/images.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/images.py)

## PromptSyntax {#PromptSyntax}

Import it with `from boorulab.prompts import PromptSyntax`.

```python
PromptSyntax(
    name: str,
    escape: str,
    brackets: str = "text",
    networks: bool = False,
    keywords: tuple[str, ...] = ("BREAK",),
    help: str = "",
)
```

How one tool reads a prompt.

`escape` holds every character a tag must escape to stay text. `brackets`
says what `[...]` is: `"text"` (ComfyUI: plain characters), `"weaken"`
(A1111: the weight divided by 1.1) or `"schedule"` (prompt-control: a schedule,
read as one term). `networks` says whether `<...>` names a LoRA or an
embedding.

More about some of its fields:

- `keywords`: Words that split a prompt rather than being part of it.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## PromptTerm {#PromptTerm}

Import it with `from boorulab.prompts import PromptTerm`.

```python
PromptTerm(
    text: str,
    tag: str,
    weight: float = 1.0,
    kind: str = "tag",
    start: int = 0,
    end: int = 0,
)
```

One term of a prompt, as the commas divide it.

`text` is the term as written, escapes included, without its weighting
brackets. `tag` is the term as the vocabulary spells it (`blue sky` is
`blue_sky`). `weight` is what the syntax gives it: `(blue sky:1.2)` is 1.2,
and `((x))` is 1.21. `kind` is `"tag"`, or `"network"`, `"embedding"`,
`"schedule"` or `"keyword"` for a term that is not a tag. `start` and
`end` say where it is in the text.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## PromptCheck {#PromptCheck}

Import it with `from boorulab.prompts import PromptCheck`.

```python
PromptCheck(text: str, syntax: str, rare_below: int, terms: list[CheckedTerm])
```

A prompt read term by term against a site's tags. It is plain data, for a GUI.

### PromptCheck.unknown {#PromptCheck-unknown}

```python
PromptCheck.unknown: list[CheckedTerm]
```

The terms that are not tags the site has.

### PromptCheck.rare {#PromptCheck-rare}

```python
PromptCheck.rare: list[CheckedTerm]
```

The terms whose tag is on few posts.

### PromptCheck.ok {#PromptCheck-ok}

```python
PromptCheck.ok: bool
```

Whether no term has a problem.

### PromptCheck.cleaned {#PromptCheck-cleaned}

```python
PromptCheck.cleaned(
    *,
    drop_unknown: bool = True,
    fix: bool = False,
    drop_duplicates: bool = True,
) -> str
```

The prompt written again, with every tag spelled and escaped as the syntax
wants and its weight kept.

A tag written with unescaped brackets becomes the tag it spells, and an old
name becomes the tag the site says it now means. An unknown tag is dropped,
or with `fix=True` replaced by its closest real tag. With `fix=True` a tag
on no post is replaced the same way, and otherwise it is kept. A tag is not
replaced by a rare one: `masterpiece` does not become
`master_piece`, a name on two posts, and stays as written. A repeated tag
is written once. Networks, schedules and keywords are kept as written.

`drop_unknown=False` keeps unknown tags, and `drop_duplicates=False`
keeps repeats.

### PromptCheck.summary {#PromptCheck-summary}

```python
PromptCheck.summary() -> str
```

The check in one line: how many tags, and how many have each problem.

### PromptCheck.as_dict {#PromptCheck-as_dict}

```python
PromptCheck.as_dict() -> dict[str, Any]
```

The check as plain data, with its summary and the cleaned prompt.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## CheckedTerm {#CheckedTerm}

Import it with `from boorulab.prompts import CheckedTerm`.

```python
CheckedTerm(
    text: str,
    tag: str,
    weight: float,
    kind: str,
    known: bool,
    post_count: int | None = None,
    category: str | None = None,
    rare: bool = False,
    duplicate: bool = False,
    suggestions: tuple[dict, ...] = (),
    meant: str | None = None,
    alias_of: str | None = None,
)
```

One term of a checked prompt: what it is, and what the vocabulary says of it.

More about some of its fields:

- `meant`: The real tag this term's text spells when its brackets are read as text. To ComfyUI `3d (artwork)` is `3d artwork` at weight 1.1, but the writer meant `3d_(artwork)`.
- `alias_of`: The tag this term is an old name for, by the site's own aliases: `trees` is `tree`. Tag files use the current name.

### CheckedTerm.problem {#CheckedTerm-problem}

```python
CheckedTerm.problem: str | None
```

The term's problem, or None: `unescaped`, `alias` (an old name),
`unknown`, `unused` (a tag on no post: a typo or a retired name),
`duplicate` or `rare`.

Source: [`boorulab/prompts.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/prompts.py)

## Diagnostic {#Diagnostic}

Import it with `from boorulab.diagnostics import Diagnostic`.

```python
Diagnostic(
    kind: str,
    message: str,
    field_path: tuple[str, ...] = (),
    severity: str = "warning",
    detail: Mapping[str, Any] = {},
)
```

One thing noticed about a query, as data.

### Diagnostic.as_dict {#Diagnostic-as_dict}

```python
Diagnostic.as_dict() -> dict[str, Any]
```

The diagnostic as plain data.

Source: [`boorulab/diagnostics.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/diagnostics.py)

## BatchPlan {#BatchPlan}

Import it with `from boorulab.runner.plan import BatchPlan`.

```python
BatchPlan(
    name: str,
    dest: str,
    query: dict[str, Any],
    posts: int,
    bytes: int,
    already_obtained: int = 0,
    shared: int = 0,
    sites: dict[str, int] = {},
    unsized: int = 0,
)
```

What one batch would do: how many posts, how many bytes, where they would go.

More about some of its fields:

- `shared`: Posts that an earlier batch of the same run saves into the same folder. They are left out here, as the run leaves them out.
- `sites`: For a batch that searches several sites: how many of `posts` each database gives, by name, in the order the sites are preferred.
- `unsized`: How many of `posts` the site gives no file size for: `bytes` leaves them out.

### BatchPlan.as_dict {#BatchPlan-as_dict}

```python
BatchPlan.as_dict() -> dict[str, Any]
```

The batch's plan as plain data.

Source: [`boorulab/runner/plan.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/plan.py)

## BatchResult {#BatchResult}

Import it with `from boorulab.runner.report import BatchResult`.

```python
BatchResult(
    name: str,
    dest: str,
    selected: int = 0,
    already_obtained: int = 0,
    stages: dict[str, Any] = {},
    not_run: tuple[str, ...] = (),
    elapsed: float = 0.0,
    seed: int | None = None,
    parts: dict[str, BatchResult] = {},
)
```

What happened to one batch: its selection, and each stage's own report.

More about some of its fields:

- `seed`: The seed of a batch in random order: the same seed gives the same posts again.
- `parts`: For a batch that searches several sites: each database's part, by name, in the order the sites are preferred. A part has its own selection and stages, and all save into this batch's folder. `stages` then holds only what spans the parts (the other sites' tag files).

### BatchResult.failures {#BatchResult-failures}

```python
BatchResult.failures: int
```

How many items failed across the batch's stages, and its parts'.

### BatchResult.as_dict {#BatchResult-as_dict}

```python
BatchResult.as_dict() -> dict[str, Any]
```

The batch's result as plain data.

### BatchResult.describe {#BatchResult-describe}

```python
BatchResult.describe() -> list[str]
```

The batch's result as lines of text: its selection, then each stage's report.

Source: [`boorulab/runner/report.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/report.py)

## fetch_async {#fetch_async}

Import it with `from boorulab.api.fetch import fetch_async`.

```python
await fetch_async(
    site: Site | str,
    into: str | Path,
    *,
    search: str = "",
    query: QueryBase | None = None,
    limit: int | None = None,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    tag_counts: TagCounts = "site",
    aliases: bool = False,
    pools: bool = True,
    extra: bool = True,
    format: Literal["parquet", "csv"] = "parquet",
    replace: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    newer_than: int | None = None,
    order: Literal["newest", "oldest"] = "newest",
    client_options: dict[str, Any] | None = None,
) -> FetchReport
```

Fetch what `search` and `query` select from `site` into the export folder
`into`. `order="oldest"` starts from the site's first posts, so a `limit`
keeps the oldest. `newer_than` keeps only the posts above that post id, which is
what bringing a database up to date needs: they are read from that id upward,
oldest first whatever `order` says, so a fetch that stops at `max_requests`
has every post up to where it stopped and the next one carries on from there.
A site whose profile gives no way to list upward
(`upward`) is read newest first down to that id,
and one that lists posts in an order of its own is read whole: stopped at
`max_requests`, either may have passed posts over, and its report says so.
`site` is a site or its name, such as `"safebooru"`.

For example:

```python
report = fetch("safebooru", "exports/sky", search="sky", limit=200)
build_from_export("sky_workspace", "exports/sky")
```

A site that takes a key is sent `credentials`, if given, or else the key stored
for it in the environment, the keyring or the credentials file.
`anonymous=True` sends none. A site that answers only an account's requests
raises an [`AuthError`](errors.md#AuthError) when there is no key.

The fetch stops after `limit` posts, or once `max_requests` requests have been
made, whichever comes first, and the report says which. Retries, and requests that
prepare the search, count. By default, `max_requests` is the number in the site's
profile.
`rate` is the most requests a second, at most the site's own rate, which is
used without it. `client_options` are further settings for the HTTP client,
such as `timeout` and `max_retries`.

`tag_counts="site"` looks up the site's own counts and categories for every tag
on the posts. `"local"` counts within the posts, and costs no requests.
`aliases=True` also fetches the tag aliases that point at those tags.
`pools=False` leaves out the pools the posts belong to, and `extra=False`
leaves out the site's extra tables. `format` is the export's file format, and
`replace=True` writes over an export already in `into`.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## sync_async {#sync_async}

Import it with `from boorulab.api.fetch import sync_async`.

```python
await sync_async(
    directory: str | Path,
    *,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    site: Site | str | None = None,
    client_options: dict[str, Any] | None = None,
) -> FetchReport
```

Add the posts the site has gained since an API export was fetched. It runs the
same search, upward from the newest post the export holds, so a sync that stops at
`max_requests` has left no gap and the next carries on (where the site can list
upward: see [`fetch_async`](#fetch_async)). Tags new to the export are
looked up, and the tags already there keep their counts. `site` defaults to the
export's site, and a [`Site`](sites.md#Site) of that name may be given
instead.

`directory` is the export's folder. `credentials`, `anonymous`, `rate`,
`max_requests` and `client_options` are as [`fetch_async`](#fetch_async) takes them.

An export that was not fetched through an API raises a ConfigError, because it
has no search to continue.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## plan_exports_async {#plan_exports_async}

Import it with `from boorulab.api.site_exports import plan_exports_async`.

```python
await plan_exports_async(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = False,
    listing: ExportListing | None = None,
    rate: float | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> ExportPlan
```

Which of `site`'s export files the workspace at `root` lacks, where each
would go, and the room they need. It asks the site for its list (one request)
unless `listing` is given, and downloads nothing.

`site` is a name or a Site; None is the site the workspace's database was built
from, else the default site. `tables` narrows the plan to those tables: by
default, every table the site's profile and the enabled extensions read. `build`
adds the room a build of the posts needs. `rate` is how many requests a second
the list may be asked at, at most the site's own limit.

A file counts as here when one of its name, and of its size where the list gives
it, is in the folder the build reads that table from. Naming a table the site has
no export of raises a ConfigError.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## PlannedExport {#PlannedExport}

Import it with `from boorulab.api.site_exports import PlannedExport`.

```python
PlannedExport(remote: RemoteExport, target: Path, present: bool, saved: int = 0)
```

One listed file, and what a workspace has of it.

More about some of its fields:

- `target`: Where the file goes, or is.
- `present`: Whether a file of that name, and that size where the list gives one, is there.
- `saved`: Bytes of it an earlier try saved, in the part beside where it goes.

### PlannedExport.as_dict {#PlannedExport-as_dict}

```python
PlannedExport.as_dict() -> dict[str, Any]
```

The file as plain values, for JSON.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## RemoteExport {#RemoteExport}

Import it with `from boorulab.api.site_exports import RemoteExport`.

```python
RemoteExport(
    table: str,
    stem: str,
    url: str,
    size: int | None,
    checksum: str | None,
    checksum_kind: str,
    updated: str | None,
    date: str,
)
```

One export file a site lists, for a table BooruLab reads.

More about some of its fields:

- `table`: The table it builds: `posts`, `tags`, or an extra table's name.
- `stem`: The table's file-name stem in the site's profile.
- `size`: Its size in bytes, or None when the list does not say.
- `checksum`: Its checksum in lower-case hex, or None when the list gives none.
- `updated`: When the site wrote it, as the list says it, or None.
- `date`: The date in its file name: the day the site wrote it, by the site's own clock.

### RemoteExport.file_name {#RemoteExport-file_name}

```python
RemoteExport.file_name: str
```

The name the file is saved under, which the build reads the date from.

### RemoteExport.as_dict {#RemoteExport-as_dict}

```python
RemoteExport.as_dict() -> dict[str, Any]
```

The entry as plain values, for JSON.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## ExportDownload {#ExportDownload}

Import it with `from boorulab.api.site_exports import ExportDownload`.

```python
ExportDownload(
    plan: ExportPlan,
    fetched: tuple[Path, ...] = (),
    bytes: int = 0,
    carried_on: tuple[str, ...] = (),
    started_over: tuple[str, ...] = (),
    older: tuple[Path, ...] = (),
    older_bytes: int = 0,
    removed: bool = False,
    left: tuple[Path, ...] = (),
    left_bytes: int = 0,
)
```

What a download of a site's export files did.

More about some of its fields:

- `fetched`: The files fetched, as they are now named.
- `bytes`: Bytes fetched by this run.
- `carried_on`: Tables whose file was carried on from an earlier try's part.
- `started_over`: Tables whose earlier part was of another file, and was fetched from the start.
- `older`: Other export files of the same tables in the workspace, and their size.
- `removed`: Whether those were deleted, but for any in `left`.
- `left`: Those that could not be deleted, as another program has them open or they are read-only, and their size.

### ExportDownload.as_dict {#ExportDownload-as_dict}

```python
ExportDownload.as_dict() -> dict[str, Any]
```

What was done as plain values, for JSON.

### ExportDownload.describe {#ExportDownload-describe}

```python
ExportDownload.describe() -> str
```

What happened, as the lines `boorulab db download` prints.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## ExportListing {#ExportListing}

Import it with `from boorulab.api.site_exports import ExportListing`.

```python
ExportListing(
    site: str,
    address: str,
    exports: dict[str, RemoteExport] = {},
    refused: dict[str, str] = {},
    unread: tuple[str, ...] = (),
    hosts: tuple[str, ...] = (),
)
```

What a site's export list said, read against the site's profile.

More about some of its fields:

- `address`: The list's own address.
- `exports`: The files taken, by table.
- `refused`: Tables whose entry was refused, and why.
- `unread`: Names the list has that no table of the profile reads.
- `hosts`: The hosts a file may be on: the list's own, and those the profile names.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## UpdateWay {#UpdateWay}

Import it with `from boorulab.api.update import UpdateWay`.

```python
UpdateWay(
    root: Path,
    site: str,
    title: str,
    source: str,
    steps: tuple[str, ...],
    why_not: str = "",
)
```

How a database can be brought up to date, read from the workspace alone.

More about some of its fields:

- `source`: The BooruLab export a database fetched through the API was built from, or "".
- `steps`: What an update would do, in order: "exports", "posts", "sync".
- `why_not`: Why there is nothing to do, when `steps` is empty.

### UpdateWay.lines {#UpdateWay-lines}

```python
UpdateWay.lines() -> list[str]
```

What an update would do, in words.

Source: [`boorulab/api/update.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/update.py)

## register_extra_table {#register_extra_table}

Import it with `from boorulab.sites.tables import register_extra_table`.

```python
register_extra_table(
    site: str,
    name: str,
    table: ExtraTable | Mapping[str, Any],
) -> SiteTable
```

Have `site`'s database build the table `name` from its export, as `table`
says. It is for a table the site's profile does not declare. A table the profile
declares wins.

Source: [`boorulab/sites/tables.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/tables.py)

## Event {#Event}

Any of the events a `Reporter` takes.

```python
Event = RunStarted | StageStarted | Progress | ItemFailed | StageFinished | Note
```

Import it with `from boorulab.events import Event`.

Source: [`boorulab/events.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/events.py)

## MissingPolicy {#MissingPolicy}

What a filter does with a row whose value is unknown: `"keep"` or `"drop"`.

```python
MissingPolicy = str
```

Import it with `from boorulab.registry import MissingPolicy`.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## SortBy {#SortBy}

The orders a query can sort by.

```python
SortBy = Literal[
    "score_desc",
    "score_asc",
    "fav_count_desc",
    "fav_count_asc",
    "date_desc",
    "date_asc",
    "id_desc",
    "id_asc",
    "pool_order",
    "random",
]
```

Import it with `from boorulab.options.query import SortBy`.

Source: [`boorulab/options/query.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/query.py)

## TagCounts {#TagCounts}

Where a fetch takes its tag counts from: the site, or the posts it fetched.

```python
TagCounts = Literal["site", "local"]
```

Import it with `from boorulab.api.fetch import TagCounts`.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## ExportFormat {#ExportFormat}

The file formats an export can be written in.

```python
ExportFormat = Literal["parquet", "csv"]
```

Import it with `from boorulab.exchange import ExportFormat`.

Source: [`boorulab/exchange.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/exchange.py)

## Thumbnails {#Thumbnails}

Whether a gallery's thumbnails are files beside the page, or the site's own addresses.

```python
Thumbnails = Literal["local", "remote"]
```

Import it with `from boorulab.gallery import Thumbnails`.

Source: [`boorulab/gallery/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/gallery/__init__.py)
