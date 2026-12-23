---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Save files

Saving is three steps, and each works on its own: fetch the files, write a tag file beside
each, and resize. This page shows each one and the record BooruLab keeps of what was
saved. The samples use the [Quick start](../get-started/quick-start.md)'s database and start
like this:

```python
from pathlib import Path

from boorulab import DownloadOptions, ImagePolicy, Query, TagFileOptions, Workspace

ws = Workspace("my_workspace").load_db()
posts = ws.collect(Query(require="forest, river", min_score=50).sort("score_desc"))
```

## Name the files {#names}

A `DownloadOptions` holds how files are named and fetched. `filename` and `subdir` are
templates: a name in braces is filled in from each post.

```python
options = DownloadOptions(filename="{artist}_{id}", subdir="{rating}")
plan = ws.plan_download(posts, "saved/forest", options)
print(plan["path"][0])  # saved/forest/safe/artist_alpha_9.png
```

`ws.plan_download()` fetches nothing. It gives the path each file would be saved at, so a
script can check the names first. [Downloading](../reference/settings.md#downloading) lists
every option, such as how many files are fetched at once.

## Fetch the files {#fetch}

This step reaches the site.

```python
report = ws.download(posts, "saved/forest", options=options)
print(report.describe())
print(len(report.failed))
```

The report has a row for each post. `report.ok` holds the files that are in place.
`report.failed` holds the downloads that failed, each with its reason, and
`report.missing` the posts that no source had a file for. A file that is already
there with the right size is not fetched again, so a run that stopped halfway can be
started again.

## Write tag files {#tag-files}

A tag file is a `.txt` with a post's tags, beside the post's file. After a download, give
the report, and each tag file is named after the file that was saved:

```python
ws.write_tag_files(posts, report=report)
```

Without a download, give the folder and the options, and the tag files get the names the
files would have:

```python
written = ws.write_tag_files(posts, dest="saved/tags", options=DownloadOptions())
print(written.describe()[:9])  # 6 written
text = Path("saved/tags/9.txt").read_text(encoding="utf-8")
print(text)  # artist alpha, forest, river, lake, landscape, sky
```

A `TagFileOptions` changes what a tag file holds: which categories, tags to put first,
tags to leave out.

```python
tag_options = TagFileOptions(categories=["general"], prepend_tags=["scenery"])
ws.write_tag_files(posts, tag_options, dest="saved/tags", options=DownloadOptions())
text = Path("saved/tags/9.txt").read_text(encoding="utf-8")
print(text)  # scenery, forest, river, lake, landscape, sky
```

[Tag files](../reference/settings.md#tag-files) lists every option.

## Resize {#resize}

`ws.resize()` works on the files a download saved, or on any folder. It needs the optional
image part of BooruLab: [Install](../get-started/install.md).

```python
policy = ImagePolicy(max_short_side=1024, ext="webp", output_dir="saved/small")
resized = ws.resize(report, policy)
print(resized.describe())
```

With `output_dir`, the originals are left as they are and the new files go there.
[Images](../reference/settings.md#images) lists every option.

## The record of what was saved {#record}

A run of a collection writes down which posts it chose and which it saved.
`ws.history()` reads that record, by the collection's name.

```python
history = ws.history("scenery")
print(history.exists)  # False
```

It is empty until a collection has run: [Run a collection](collections.md).
[`History`](../reference/python/saving.md#History) lists what it can answer, such as which
posts were wanted and never saved.

**Next:** [Run a collection](collections.md).
