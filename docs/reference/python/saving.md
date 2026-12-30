---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Saving files

Downloading a selection's files, what a save's options are, the record a folder keeps of what was saved, and a page of thumbnails to look at first. Import each name from `boorulab`, as in `from boorulab import download`. [Save files](../../python/saving.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## download {#download}

```python
download(
    posts: PostSet | pl.DataFrame,
    dest: str | os.PathLike[str],
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    paths: pl.DataFrame | None = None,
    replaceable: Iterable[int] | bool = (),
    tables: Any = None,
) -> DownloadReport
```

The blocking form of [`download_async`](#download_async), for scripts and the command line.

Fetch every post's file into `dest`, and return what happened to each.

For example:

```python
report = download(posts, "saved/forest")
print(report.describe())
```

`tables` are the database's extra tables (`Workspace.tables`), for a site
whose `file_address` hook reads one. A workspace's own downloads pass them.

`paths` (`id`, `path`), worked out elsewhere, name the files of those posts
([`plan_downloads`](#plan_downloads)).

A file already at a post's name but of the wrong size is left as it is, and the
post is reported failed, since the file may be another picture. `replaceable`
says when the file is BooruLab's own and may be replaced. It is True for a folder
only BooruLab writes, such as a cache. Or it is the ids of the posts an earlier
run saved into `dest`, as its ledger says, whose files may since have been
resized or damaged. With `skip_existing` off, any file is replaced.

The CDN is tried first. Then, unless that is turned off, the posts the CDN no
longer has are tried again from the direct file links in their `source` column.

`options` is a [`DownloadOptions`](#DownloadOptions), and the defaults are used without one.
`vocab` is the database's tags, which a file name template needs for a tag
attribute such as `{artist}`. It is taken from a PostSet's workspace when not
given. `extra` adds attributes that a template can use, for this call.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/download/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/download/__init__.py)

## download_async {#download_async}

```python
await download_async(
    posts: PostSet | pl.DataFrame,
    dest: str | os.PathLike[str],
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    paths: pl.DataFrame | None = None,
    replaceable: Iterable[int] | bool = (),
    tables: Any = None,
) -> DownloadReport
```

Fetch every post's file into `dest`, and return what happened to each.

For example:

```python
report = download(posts, "saved/forest")
print(report.describe())
```

`tables` are the database's extra tables (`Workspace.tables`), for a site
whose `file_address` hook reads one. A workspace's own downloads pass them.

`paths` (`id`, `path`), worked out elsewhere, name the files of those posts
([`plan_downloads`](#plan_downloads)).

A file already at a post's name but of the wrong size is left as it is, and the
post is reported failed, since the file may be another picture. `replaceable`
says when the file is BooruLab's own and may be replaced. It is True for a folder
only BooruLab writes, such as a cache. Or it is the ids of the posts an earlier
run saved into `dest`, as its ledger says, whose files may since have been
resized or damaged. With `skip_existing` off, any file is replaced.

The CDN is tried first. Then, unless that is turned off, the posts the CDN no
longer has are tried again from the direct file links in their `source` column.

`options` is a [`DownloadOptions`](#DownloadOptions), and the defaults are used without one.
`vocab` is the database's tags, which a file name template needs for a tag
attribute such as `{artist}`. It is taken from a PostSet's workspace when not
given. `extra` adds attributes that a template can use, for this call.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/download/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/download/__init__.py)

## plan_downloads {#plan_downloads}

```python
plan_downloads(
    posts: PostSet | pl.DataFrame,
    dest: str | os.PathLike[str],
    options: DownloadOptions | None = None,
    *,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    pools: Any = None,
    paths: pl.DataFrame | None = None,
) -> pl.DataFrame
```

Turn a selection of posts into `(id, url, path, expected_size, expected_md5)`.
The expected size and md5 are the original's, so they are null for a variant the
site makes smaller.

For example:

```python
plan = plan_downloads(posts, "saved/forest")
print(plan.columns)  # ['id', 'url', 'path', 'expected_size', 'expected_md5']
```

Names come from `options.filename` and `options.subdir`, through
`Template`, which builds every name in the library.
`vocab` is needed only by tag attributes such as `{artist}`, and `pools`
only by `{pools}`. Both are taken from the PostSet's workspace when not given.
`extra` adds attributes for this call. `paths` (`id`, `path`) are paths
worked out for these posts elsewhere (by `resolve_across`, for the parts of
a several-site save). They replace the ones worked out here for those ids.

It builds paths as text and creates no folders, so a UI can show exactly what a
run would write before anything is written.

A selection that lacks a column the addresses need raises a
[`BooruLabError`](errors.md#BooruLabError) that names the column.

Source: [`boorulab/download/plan.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/download/plan.py)

## DownloadOptions {#DownloadOptions}

The downloader's settings: where files come from, their names, and how many are
fetched at once.

Every field is a keyword argument. They are listed in [Downloading](../settings.md#downloading).

Source: [`boorulab/options/stage_options.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/stage_options.py)

## CdnLayout {#CdnLayout}

Which of the site's files to fetch, and from which host.

This is data, not code in the downloader, because sites change their layouts and
add redirects. The shape of a path is the site's own
(`boorulab.sites.Site.cdn`). This chooses among the site's variants, and
can point at another host, such as a mirror or a test server.

Every field is a keyword argument:

| Option | Title | Default | What it does |
|---|---|---|---|
| `base_url` | File host address |  | Root of the static file host, without a trailing slash. None uses the site's own (e.g. e621's, https://static1.e621.net/data). |
| `variant` | Variant | `original` | Which of the site's files to fetch. 'original' is the post as uploaded. e621 also has 'sample', a downscaled copy that is far smaller and useful for a trial run but does not exist for every post, and 'preview', its thumbnail. |

### CdnLayout.check {#CdnLayout-check}

```python
CdnLayout.check(site: Site | None = None, *, field_path: tuple = ("cdn",)) -> None
```

Raise unless `site` has this variant. Without `site`, the default site is
checked.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

Source: [`boorulab/options/stage_options.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/stage_options.py)

## DownloadReport {#DownloadReport}

```python
DownloadReport(
    df: pl.DataFrame,
    elapsed: float = 0.0,
    bytes_downloaded: int = 0,
    requested: int = 0,
    cancelled: bool = False,
    dest: str = "",
)
```

What happened to every post, as data.

It is held as a polars frame, so it stays small for a large run and joins back
onto the posts. The tag-file and resize stages both need to know which file was
saved, and with which extension.

The statuses are `ok` (fetched), `skipped` (already there and the right
size), `missing` (the CDN and every other source answered 404), `failed` (an
error that outlasted the retries) and `cancelled` (never tried).

An `ok` file from another source whose md5 is not the site's is another host's
copy. Its reason starts with `UNVERIFIED` (see [`unverified`](#DownloadReport-unverified)).

### DownloadReport.empty {#DownloadReport-empty}

```python
DownloadReport.empty(dest: str = "") -> DownloadReport
```

Called on the class itself.

A report of a download that had nothing to do.

`dest` is the folder the report is for.

### DownloadReport.counts {#DownloadReport-counts}

```python
DownloadReport.counts() -> dict[str, int]
```

How many posts ended in each status.

### DownloadReport.ids {#DownloadReport-ids}

```python
DownloadReport.ids(status: str) -> list[int]
```

The ids of the posts that ended in `status`.

### DownloadReport.ok {#DownloadReport-ok}

```python
DownloadReport.ok: pl.DataFrame
```

The posts whose file is on disk, whether fetched now or already there.

### DownloadReport.unverified {#DownloadReport-unverified}

```python
DownloadReport.unverified: pl.DataFrame
```

The posts whose file came from another host and is not known to be the
site's: kept, but not checked against the site's md5.

### DownloadReport.missing {#DownloadReport-missing}

```python
DownloadReport.missing: pl.DataFrame
```

The posts no source had a file for.

### DownloadReport.failed {#DownloadReport-failed}

```python
DownloadReport.failed: pl.DataFrame
```

The posts whose download failed. Running again tries them again.

### DownloadReport.accounts_for_all {#DownloadReport-accounts_for_all}

```python
DownloadReport.accounts_for_all() -> bool
```

Whether every requested post has exactly one outcome.

A failure in any batch is reported, never only the last batch's.

### DownloadReport.paths {#DownloadReport-paths}

```python
DownloadReport.paths() -> list[str]
```

The paths of the files that were saved.

### DownloadReport.merge {#DownloadReport-merge}

```python
DownloadReport.merge(other: DownloadReport) -> DownloadReport
```

Add a later pass to this report. For the posts that pass tried again, its
outcome replaces this one's.

### DownloadReport.as_dict {#DownloadReport-as_dict}

```python
DownloadReport.as_dict() -> dict[str, Any]
```

The report as plain data, with each status's count.

### DownloadReport.describe {#DownloadReport-describe}

```python
DownloadReport.describe() -> str
```

One line for a person: how many posts ended in each status, how much was
downloaded and how fast.

### DownloadReport.save {#DownloadReport-save}

```python
DownloadReport.save(path: str | os.PathLike[str]) -> Path
```

Write the per-post outcomes to a parquet file at `path`.

Source: [`boorulab/download/report.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/download/report.py)

## History {#History}

```python
History(path: str | os.PathLike[str], name: str = "")
```

A log of post ids and what happened to each. Rows are added as posts are saved,
and only [`forget`](#History-forget) and [`clear`](#History-clear) remove them.

Each name has its own file, so "nature" and "reference-sheets" keep separate
ledgers, and a recipe can carry its own. The whole file is rewritten when rows are
added, which is cheap because it holds five narrow columns and no post data.

It is safe to use from several threads and several programs at once. A change reads
the file, changes it and puts it back while holding the folder's lock file
(`.lock`), so another change waits for it, and neither undoes the other. Reading
takes no lock and makes no file: it sees the ledger as the last change left it. On a
disk without file locks, as some network drives are, changes go on without one, and
there only one program at a time should save.

### History.exists {#History-exists}

```python
History.exists: bool
```

Whether the record's file has been written yet.

### History.frame {#History-frame}

```python
History.frame() -> pl.DataFrame
```

Every row recorded, the oldest first. Each row has its post's md5 where any
row of that post has one.

### History.ids_in {#History-ids_in}

```python
History.ids_in(run: str, statuses: Iterable[str]) -> pl.Series
```

The distinct ids recorded in `run` with one of `statuses`. Only the
matching rows and the id column are unpacked from the file. Every save asks this
of its folder, and [`frame`](#History-frame) would hold the whole ledger with its md5s.

### History.selected {#History-selected}

```python
History.selected() -> list[int]
```

Every post recorded, whatever became of it: what was wanted.

Recording an outcome means the post was wanted. So this is the distinct ids
across all statuses, not only those written as `selected`.

### History.obtained {#History-obtained}

```python
History.obtained() -> list[int]
```

The posts known to be on disk: what was saved. The next run skips these.

### History.unobtained {#History-unobtained}

```python
History.unobtained() -> list[int]
```

The posts that were wanted and never saved. A retry takes these.

A post is here only while no recorded attempt succeeded. Trying again and
succeeding takes it off the list, with no row rewritten.

### History.md5s {#History-md5s}

```python
History.md5s(status: Iterable[str] | None = None) -> list[str]
```

The md5 of each post in the record, once each, in the order they were first
recorded. `status` keeps only the posts in those statuses.

### History.runs {#History-runs}

```python
History.runs() -> list[str]
```

The distinct run labels recorded, in the order first seen.

### History.summary {#History-summary}

```python
History.summary() -> dict[str, int]
```

How many rows of the record each status has.

### History.record {#History-record}

```python
History.record(
    source: PostSet | DownloadReport | pl.DataFrame,
    *,
    run: str = "",
    status: str | None = None,
    unfinished: bool = False,
) -> int
```

Add what happened. Returns the number of rows added.

A [`PostSet`](queries.md#PostSet) records `selected`: these are the
posts a query chose. A [`DownloadReport`](#DownloadReport) records the
downloader's own outcome for each post, failures included, so the record says
what the run did.

`unfinished` records the saved files as `UNFINISHED`, because the
save still has steps to run for them. [`finish`](#History-finish) then says they are done.

`run` names the run the rows belong to. `status` records every row with
that status, whatever the source says.

### History.finish {#History-finish}

```python
History.finish(source: DownloadReport | pl.DataFrame, *, run: str = "") -> int
```

Say that every step of the save has run for the saved files of `source`.
Each one's latest `UNFINISHED` row in `run` takes the downloader's
outcome (`ok` or `skipped`). Returns the number of rows that did.

The row is completed, and no row is added. A finished save's record reads as
the downloader reported it, with one row for each post.

### History.forget {#History-forget}

```python
History.forget(ids: Sequence[int] | None = None, *, run: str | None = None) -> int
```

Drop the rows for these posts, so they can be selected again. With `run`,
only that run's rows are dropped, and a post saved into another folder stays
recorded there. With a run and no ids, the whole run is forgotten. Returns
the number of rows dropped.

Apart from [`clear`](#History-clear), which deletes the whole record, this is the one call
that removes rows. A log that only grows is useful only if removing something
has to be asked for.

`ids` are the posts' ids.

With neither ids nor a run, it raises a ConfigError.

### History.relabel {#History-relabel}

```python
History.relabel(run: str, to: str) -> int
```

Make the rows of `run` rows of `to`, for a folder that was renamed with
its saved files still in it. Returns the number of rows that changed.

### History.clear {#History-clear}

```python
History.clear() -> None
```

Delete the record's file. The saved files stay where they are.

Source: [`boorulab/history.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/history.py)

## TagFileOptions {#TagFileOptions}

How a post's tags become its tag file (the `.txt` beside it), as the switches a
form shows.

They compile to a [`TagPipeline`](more.md#TagPipeline) ([`to_pipeline`](#TagFileOptions-to_pipeline)),
and the pipeline is what runs. What these switches cannot say goes in `steps`,
which takes any registered tag step, an extension's included. Beyond that, a
recipe can write a whole pipeline.

Every field is a keyword argument. They are listed in [Tag files](../settings.md#tag-files).

### TagFileOptions.to_pipeline {#TagFileOptions-to_pipeline}

```python
TagFileOptions.to_pipeline() -> TagPipeline
```

The [`TagPipeline`](more.md#TagPipeline) these settings describe.

### TagFileOptions.check {#TagFileOptions-check}

```python
TagFileOptions.check(site: Site | None = None, *, field_path: tuple = ()) -> None
```

Raise a ConfigError that names the field if `site` has no tag category of a
name listed here. Without `site`, the default site is checked.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

Source: [`boorulab/options/stage_options.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/stage_options.py)

## ImagePolicy {#ImagePolicy}

Resizing and converting, done with libvips (`boorulab.images`).

`on_no_work='passthrough'` is the default. Encoding a file again when it needs
neither resizing nor converting loses quality for nothing.

Every field is a keyword argument. They are listed in [Images](../settings.md#images).

Source: [`boorulab/options/stage_options.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/options/stage_options.py)

## write_gallery {#write_gallery}

```python
write_gallery(
    posts: PostSet | pl.DataFrame,
    path: str | os.PathLike[str],
    *,
    title: str | None = None,
    total: int | None = None,
    criteria: Sequence[str] = (),
    notes: Sequence[str] = (),
    captions: Any = None,
    thumbnails: Thumbnails = "local",
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
) -> GalleryReport
```

Write `posts` as a page of thumbnails at `path`.

For example:

```python
report = write_gallery(posts, "gallery.html", thumbnails="remote")
print(report.pictured)  # 3
```

`total` is how many posts the selection has when `posts` is only its first
few, so the page can say "the first 200 of 4,120". `criteria` are lines that
say what selected the posts, and `notes` are any other lines. Local thumbnails,
the default, need a workspace. They are fetched into its cache (`options` sets
how) and copied to `<name>_files/` beside the page. `thumbnails="remote"` is
for a page that a server serves.

`title` is the page's heading, and the file's name is used without one.
`captions` is a [`TagPipeline`](more.md#TagPipeline) that writes each tile's
tags, or `False` for no captions. Without it, the default tag file's pipeline
writes them.

Local thumbnails for posts that have no workspace raise a ConfigError.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/gallery/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/gallery/__init__.py)

## GalleryReport {#GalleryReport}

```python
GalleryReport(
    path: Path,
    title: str,
    shown: int,
    total: int,
    pictured: int,
    thumbnails: str = "local",
    download: DownloadReport | None = None,
    covers: list[str] = [],
    referrer: str = "",
)
```

One gallery that was written: where, how many posts it shows, and of how many.

More about some of its fields:

- `pictured`: Tiles with a picture; the rest show why they have none.
- `download`: The thumbnail fetch, for local copies.
- `covers`: The first few image sources as the page uses them, for an index page's strip.
- `referrer`: The referrer policy the page's images carry; empty for local copies.

### GalleryReport.as_dict {#GalleryReport-as_dict}

```python
GalleryReport.as_dict() -> dict[str, Any]
```

The report as plain data, for JSON.

### GalleryReport.describe {#GalleryReport-describe}

```python
GalleryReport.describe() -> str
```

One line for a person: the page's path, how many posts it shows and of how
many, and how many have no thumbnail.

Source: [`boorulab/gallery/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/gallery/__init__.py)
