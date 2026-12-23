---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Work with a selection

`ws.collect(query)` gives a `PostSet`: the posts a query selected, read into memory. This
page shows how to look at one, combine several, and keep one for later. The samples use the
[Quick start](../get-started/quick-start.md)'s database and start like this:

```python
from boorulab import PostSet, Query, Workspace, write_gallery

ws = Workspace("my_workspace").load_db()
forest = ws.collect(Query(require="forest"))
lake = ws.collect(Query(require="lake"))
```

## Look at the posts {#look}

A `PostSet` has a length, and its `df` is a polars table with a row for each post.

```python
print(len(forest))  # 10
print(forest.df.select("id", "score").sort("score", descending=True).row(0))  # (9, 250)
```

Tags are kept as numbers in the table. `tag_names()` gives one row's tags as names, and
`urls()` gives each post's address on the site.

```python
print(forest.sort_by("score", descending=True).tag_names(0)[:3])  # ['forest', 'river', 'lake']
print(forest.urls().len())  # 10
```

## See which tags it holds {#tags}

`tag_counts()` counts how often each tag occurs in the selection, the commonest first.

```python
print(forest.tag_counts(limit=1).row(0))  # ('forest', 1, 10)
```

`ws.associated_tags(query)` goes further. It gives the tags that are commoner in a search's
posts than on the site as a whole. That shows what an artist or a theme is usually tagged
with.

```python
related = ws.associated_tags(Query(require="waterfall"), n=3)
print(related["name"].to_list())  # ['river']
```

## Take part of it {#part}

```python
print(len(forest.head(3)), len(forest.sample(3, seed=1)))  # 3 3
```

`head(n)` takes the first posts in the set's order, and `sample(n)` takes posts at random.
Give `sample` a `seed` to get the same posts every time.

## Combine selections {#combine}

Two sets combine the way sets do. Each result is a `PostSet` too, with every post once.

```python
print(len(forest.union(lake)))  # 11
print(len(forest.intersect(lake)))  # 2
print(len(forest.difference(lake)))  # 8
```

This reaches what one query can't say. "Forest and river together, or any lake post" is two
queries and a `union`.

## Keep it for later {#keep}

`save()` writes the selection to a file, and `PostSet.load()` reads it back. A later run
then works on the same posts without running the query again, even after the database has
been rebuilt with newer posts.

The file keeps the names of the posts' tags, because a rebuild numbers the tags again.
`load()` finds each tag by its name in the workspace you give it. A tag that the rebuilt
database no longer has is left out, and `again.meta["tags_not_found"]` names it.

```python
forest.save("forest.parquet")
again = PostSet.load("forest.parquet", ws)
print(len(again))  # 10
```

## See it as a page of thumbnails {#gallery}

`write_gallery()` writes the selection as one HTML page that opens in any browser.

```python
report = write_gallery(forest.head(6), "forest.html", thumbnails="remote")
print(report.describe())  # forest.html: 6 of 6 posts
```

`thumbnails="remote"` shows the site's own thumbnails, so the page needs the site to open.
Without it, the thumbnails are fetched once and kept beside the page, which then opens
offline.

**Next:** [Save files](saving.md).
