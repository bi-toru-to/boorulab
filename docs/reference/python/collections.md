---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Collections and runs

A collection is a whole job as data: several searches, each saved to its own folder. The library calls it a `Profile`, each search in it a `Batch`, and each step of a run a stage. Import each name from `boorulab`, as in `from boorulab import Profile`. [Run a collection](../../python/collections.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Profile {#Profile}

A whole job as data: what to select, and what to do with it. The app calls it a
collection.

For example:

```python
profile = Profile(
    name="scenery",
    query={"min_score": 50},
    batches={"forest": {"require": "forest"}, "lake": {"require": "lake"}},
    output_dir="saved",
)
print(profile.batch_names())  # ['forest', 'lake']
```

A UI names, saves and opens it, and `ws.run(profile)` and `boorulab run profile.json` run it. One profile can hold several **batches**. They are named
selections that share the profile's `query` and differ only where each says so.
Each batch gets its own folder under `output_dir` and goes through the same
**stages**: download, tag files, resize, or any stage a recipe registers.

Queries are held as plain dicts, not as query objects. A profile can then be
loaded before the registry knows every filter, and an older saved profile still
loads after a filter is renamed. A bad key is reported, with its field path, when
the profile is checked or run (see [`compile_queries`](#Profile-compile_queries)).

Every field is a keyword argument. They are listed in [A collection](../settings.md#a-collection).

### Profile.batch_names {#Profile-batch_names}

```python
Profile.batch_names() -> list[str]
```

The batches, in the order they run. A profile without batches has one, under
its own name.

### Profile.batch_query {#Profile-batch_query}

```python
Profile.batch_query(name: str) -> dict[str, Any]
```

All the criteria for one batch, as plain data: the shared ones, then the
batch's own.

An unknown batch name raises a ConfigError that lists the batches.

### Profile.batch_folder {#Profile-batch_folder}

```python
Profile.batch_folder(name: str) -> str
```

A batch's folder relative to `output_dir`: its `dest` or its name, with
`<repeats>_` before the last part when the batch or profile sets repeats.

### Profile.meets_the_reports {#Profile-meets_the_reports}

```python
Profile.meets_the_reports(name: str) -> bool
```

Whether the batch `name` would save into the reports' folder or a folder
inside it, or keep its own reports (`<reports>/<name>`) where the run's
report, `run.json`, is. Folder names are compared as Windows and macOS
compare them, ignoring case.

### Profile.batch_sites {#Profile-batch_sites}

```python
Profile.batch_sites(name: str) -> tuple[tuple[str, ...], str]
```

The other databases a batch searches with this one, in the order they are
preferred, and how their pictures combine. A batch of one site gives `((), "any")`.

### Profile.tag_files_for {#Profile-tag_files_for}

```python
Profile.tag_files_for(db: str | None) -> TagFileOptions
```

The tag file options that one database's pictures take in a batch of several
sites: `tag_files`, with what `tag_files_by_site` changes for that
database.

### Profile.for_site {#Profile-for_site}

```python
Profile.for_site(db: str | None) -> Profile
```

This profile as one database's part of a several-site batch runs it, with
that database's own tag file options. It is the profile itself when nothing
differs.

### Profile.batch_shape_across {#Profile-batch_shape_across}

```python
Profile.batch_shape_across(name: str) -> bool
```

Whether a batch's shaping runs on its sites' pictures together.

### Profile.batch_prefer {#Profile-batch_prefer}

```python
Profile.batch_prefer(name: str) -> str
```

Whose post a picture comes with when it is on several of a batch's sites: the
name of a `prefer` rule. It is `"order"` for a batch of one
site.

### Profile.batch_dest {#Profile-batch_dest}

```python
Profile.batch_dest(name: str) -> str
```

Where a batch's files go: `output_dir/<batch_folder>`, as text.

### Profile.compile_queries {#Profile-compile_queries}

```python
Profile.compile_queries(only: Iterable[str] | None = None) -> dict[str, QueryBase]
```

Every batch's query, checked, in order. A bad key raises a ConfigError that
names the field.

Nothing touches the disk or the database, so a UI can call it on every edit.
The field path points at where the bad key was set, either the batch or the
shared query, so the UI can mark the right widget.

`only` checks some batches, by name.

### Profile.query_field_path {#Profile-query_field_path}

```python
Profile.query_field_path(batch: str, loc: Sequence[str | int]) -> tuple
```

Where in this profile a batch's query key was set.

A batch's criteria come from three places: the batch's own query, the shared
query and `pool_query`. So an error about `require` must say which one to
fix: `("batches", "forest", "query", "require")` or `("query", "require")`.

### Profile.build_query {#Profile-build_query}

```python
Profile.build_query(model: type[QueryBase]) -> QueryBase
```

Check the shared query dict and return it as a query object.

### Profile.to_json {#Profile-to_json}

```python
Profile.to_json(*, indent: int = 2) -> str
```

The profile as JSON text. [`from_json`](#Profile-from_json) reads back exactly the same
profile.

A tag pipeline that holds Python code cannot be written as JSON, and leaving
it out would change what the profile does without saying so. So it is
refused, by name.

`indent` is how many spaces the JSON is indented by.

The refusal is a ConfigError.

### Profile.from_json {#Profile-from_json}

```python
Profile.from_json(text: str) -> Profile
```

Called on the class itself.

The profile that `text` holds, as [`to_json`](#Profile-to_json) writes it.

### Profile.save {#Profile-save}

```python
Profile.save(path: Path | str) -> Path
```

Write the profile to the file at `path`, and return that path.

### Profile.load {#Profile-load}

```python
Profile.load(path: Path | str) -> Profile
```

Called on the class itself.

The profile in the file at `path`, as [`save`](#Profile-save) writes it.

Source: [`boorulab/options/profile.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/profile.py)

## Batch {#Batch}

One named selection in a [`Profile`](#Profile): its own criteria, and its folder.

`query` holds only what this batch changes. It is laid over the profile's
shared `query` key by key. So `{"require": "forest"}` under a shared
`{"min_score": 100, "ratings": ["safe"]}` has all three. What differs between
batches is said in each batch, and the rest is said once.

Every field is a keyword argument. They are listed in [A batch](../settings.md#a-batch).

Source: [`boorulab/options/profile.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/profile.py)

## HistoryOptions {#HistoryOptions}

The ledger a run keeps ([`Workspace.history`](workspace.md#Workspace-history)), and how a run uses it.

Every field is a keyword argument. They are listed in [The folder's record](../settings.md#the-folders-record).

Source: [`boorulab/options/profile.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/profile.py)

## RunPlan {#RunPlan}

```python
RunPlan(
    profile: str,
    batches: list[BatchPlan],
    stages: list[tuple[str, str]],
    diagnostics: list[Diagnostic] = [],
)
```

A dry run: every batch counted and every stage described, with nothing written.

`bytes` is the size of the selected files as the database records them. The
download can be smaller, because files already on disk are not fetched again.

### RunPlan.posts {#RunPlan-posts}

```python
RunPlan.posts: int
```

How many posts the batches select in all.

### RunPlan.bytes {#RunPlan-bytes}

```python
RunPlan.bytes: int
```

The most the batches' files come to, in bytes. Posts whose site gives no file
size are left out: `unsized` counts them.

### RunPlan.unsized {#RunPlan-unsized}

```python
RunPlan.unsized: int
```

How many of the posts their site gives no file size for.

### RunPlan.as_dict {#RunPlan-as_dict}

```python
RunPlan.as_dict() -> dict[str, Any]
```

The plan as plain data, for JSON.

### RunPlan.describe {#RunPlan-describe}

```python
RunPlan.describe() -> str
```

The plan as text for a person: each batch's posts, size and folder, then
each stage a batch goes through.

Source: [`boorulab/runner/plan.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/plan.py)

## RunReport {#RunReport}

```python
RunReport(
    profile: str,
    batches: list[BatchResult] = [],
    not_run: list[str] = [],
    cancelled: bool = False,
    elapsed: float = 0.0,
    started_at: str = "",
)
```

Everything a run did, batch by batch, as data for a UI and as text for a person.

`cancelled` is true when a [`Cancellation`](progress.md#Cancellation) stopped the
run, and `not_run` lists the batches it never reached. Running the same profile
again carries on from where it stopped: files already on disk are skipped, and
partial ones are resumed.

### RunReport.failures {#RunReport-failures}

```python
RunReport.failures: int
```

The items any stage reported as failed. `missing` posts are not failures.

### RunReport.ok {#RunReport-ok}

```python
RunReport.ok: bool
```

Whether the run finished every batch with nothing failed.

### RunReport.as_dict {#RunReport-as_dict}

```python
RunReport.as_dict() -> dict[str, Any]
```

The run's report as plain data.

### RunReport.describe {#RunReport-describe}

```python
RunReport.describe() -> str
```

The run as text for a person: each batch and what its stages did, then the
batches that were not started.

### RunReport.save {#RunReport-save}

```python
RunReport.save(path: str | os.PathLike[str]) -> Path
```

Write the report as JSON at `path`.

Source: [`boorulab/runner/report.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/report.py)

## STAGES {#STAGES}

Every step a run can go through, by name. `register_stage` and `stage` add to it.

Source: [`boorulab/runner/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/__init__.py)

## StageSpec {#StageSpec}

```python
StageSpec(
    name: str,
    run: Callable[[StageContext], Any],
    order: int = 50,
    label: str = "",
    help: str = "",
    options: type[BaseModel] | None = None,
    profile_field: str | None = None,
    check: Callable[[Any, Profile], None] | None = None,
    summary: Callable[[Any, Profile], str] | None = None,
    enabled: Callable[[Profile], bool] | None = None,
    scope: Literal["posts", "folder"] = "posts",
)
```

One step a batch can go through.

`run` takes a [`StageContext`](#StageContext) and returns the stage's report, which may
be any object. A run's report uses its `describe()`, `as_dict()` and
`save(path)` when it has them. `order` places the stage among the others,
whatever order a profile lists them in. Download is 10, tag files 20 and resize
30, and a new stage is 50 by default, after all three.

Options come from the profile. They come from the profile's own field when
`profile_field` is set, and otherwise from `profile.stage_options[name]`,
checked against `options`. `check(options, profile)` runs before any batch
starts, so a mistake stops the run early. It raises a ConfigError whose
`field_path` starts at the profile, such as `("images", "output_dir")`, so a
UI marks the right widget. A check that also takes a `site` keyword is given
the workspace's [`Site`](sites.md#Site), for options that name the site's
categories or attributes. `summary` is the one line a dry run shows.
`enabled` lets a stage turn itself off from its options, as
`TagFileOptions.enabled` does. A report's `save` is called with
`<reports_dir>/<batch>/<stage>.parquet`.

`scope` says what a stage works on. `"posts"`, the default, works on a
batch's posts. In a batch of several sites it runs once for each site, on the
posts that site gives. `"folder"` works on the folder as a whole, as a checksum
file, a manifest or a trainer's config does. In a batch of several sites it runs
once, after every site's part, with every site's reports merged in
`ctx.results` and each site's posts in `ctx.parts`. In a batch of one site
the two run alike.

### StageSpec.options_for {#StageSpec-options_for}

```python
StageSpec.options_for(profile: Profile) -> Any
```

This stage's options in `profile`, checked. A bad one raises a ConfigError
that names it.

Source: [`boorulab/runner/stages.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/stages.py)

## StageContext {#StageContext}

```python
StageContext(
    workspace: Workspace,
    profile: Profile,
    batch: str,
    query: QueryBase,
    posts: PostSet,
    dest: Path,
    options: Any,
    results: dict[str, Any],
    reporter: Reporter,
    cancel: Cancellation,
    reports_dir: Path | None,
    site: str | None = None,
    paths: pl.DataFrame | None = None,
    parts: Mapping[str, PostSet] | None = None,
    saved_before: pl.Series | None = None,
)
```

Everything a stage needs for one batch.

`results` holds the reports of the stages already run on this batch, by name,
so a stage can build on them. The tag writer reads `results["download"]` to
name tag files after the files that were saved. `reporter` marks every event
with the batch's name.

In a batch that searches several sites, the stages run once for each site, each
on the posts that site gives, and all into the batch's one folder. `site` names
the site's database. `paths` (`id`, `path`) are the file names worked out
across every site's part, so no two sites' files share a name. Both are None for
a batch of one site.

More about some of its fields:

- `parts`: Set for a `scope="folder"` stage in a batch of several sites: each site's posts, by database name. `posts` is then the first site's. `results` then hold every site's reports merged, which cover the files the whole folder got.
- `saved_before`: The ids of the posts that the batch's record says an earlier run saved into `dest`. The download may fetch such a post again over its file when the size is wrong (resized since, or damaged). It leaves alone any other post's file that is in its way.

Source: [`boorulab/runner/stages.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/stages.py)

## register_stage {#register_stage}

```python
register_stage(spec: StageSpec) -> StageSpec
```

Make a stage available to every profile, by name.

Source: [`boorulab/runner/stages.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/stages.py)

## stage {#stage}

```python
stage(
    name: str,
    *,
    order: int = 50,
    label: str = "",
    help: str = "",
    options: type[BaseModel] | None = None,
    check: Callable[[Any, Profile], None] | None = None,
    summary: Callable[[Any, Profile], str] | None = None,
    scope: Literal["posts", "folder"] = "posts",
) -> Callable[[Callable[[StageContext], Any]], Callable[[StageContext], Any]]
```

The decorator form of [`register_stage`](#register_stage).

For example:

```python
@stage("count_posts", help="Print how many posts the batch has.")
def count_posts(ctx):
    print(len(ctx.posts))
```

Without `help`, the first paragraph of the function's docstring is the stage's
help. Without `label`, the stage's name with spaces for underscores is its
label.

`name`, `order`, `options`, `check`, `summary` and `scope` are as
[`StageSpec`](#StageSpec) takes them.

Source: [`boorulab/runner/stages.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/runner/stages.py)
