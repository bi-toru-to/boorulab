---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Build a query

A `Query` says which posts you want: the filters, the order, and how many to keep. This page
shows each part. The samples use the [Quick start](../get-started/quick-start.md)'s database
and start like this:

```python
from boorulab import BooruLabError, Query, Workspace

ws = Workspace("my_workspace").load_db()
```

## Filters are keyword arguments {#filters}

Each filter is one keyword. Filters you leave out do nothing.

```python
query = Query(require="forest", min_score=50, ratings={"safe"})
print(ws.count(query))  # 7
```

[Search syntax](../reference/query-syntax.md#filters) lists every filter with what it
takes. A filter an extension adds is a keyword too.

A query never changes. `.where()` gives a copy with more filters set, which is how a script
builds one a step at a time.

```python
stricter = query.where(min_score=100)
print(ws.count(stricter), ws.count(query))  # 3 7
```

## Tags {#tags}

`require` and `exclude` take tags as the site writes them. A comma means "and", `|` means
"or", and `*` stands for any letters.

```python
print(ws.count(Query(require="forest, river")))  # 7
print(ws.count(Query(require="forest, river | lake")))  # 9
print(ws.count(Query(require="water*")))  # 4
print(ws.count(Query(require="forest", exclude="night")))  # 8
```

A tag the database doesn't have is an error, not an empty result, so a typo is caught
before anything runs. The error suggests the closest real tag.

```python
try:
    ws.count(Query(require="forrest"))
except BooruLabError as error:
    print(error)  # tag 'forrest' matches nothing in the tag vocabulary; did you mean 'forest'?
```

## Check a query before running it {#check}

`ws.explain(query)` runs the filters one at a time and says what each removed.
`ws.diagnose(query)` runs nothing, and lists what is worth knowing about the query, such as
an exclusion that would cancel a required tag.

```python
for note in ws.diagnose(Query(require="forest", exclude="forest")):
    print(note.kind)  # tag_conflict
```

## Order, and how many to keep {#order}

`.sort()` sets the order, and `top_n` keeps that many from the top. The orders are
`score_desc`, `score_asc`, `fav_count_desc`, `fav_count_asc`, `date_desc`, `date_asc`,
`id_desc`, `id_asc`, `pool_order` and `random`.

```python
best = ws.collect(Query(require="forest").sort("score_desc", top_n=3))
print(best.df["id"].to_list())  # [9, 6, 1]
```

A random order takes a `seed`. The same seed gives the same posts again, so a run can be
repeated.

```python
first = ws.collect(Query(require="forest").sort("random", seed=7, top_n=3))
again = ws.collect(Query(require="forest").sort("random", seed=7, top_n=3))
print(first.df["id"].to_list() == again.df["id"].to_list())  # True
```

## Even out a selection {#shape}

A plain search often brings a great many posts from a few artists. Shaping steps fix that
after the filters have run. Each is a method that gives a new query, and they run in the
order you add them.

```python
forest = Query(require="forest")
print(len(ws.collect(forest.limit_per("artist", 2))))  # 4
print(len(ws.collect(forest.top_percent(0.25))))  # 3
```

- `limit_per(group, n)` keeps at most `n` posts from any one group, such as one artist.
- `min_group_size(group, n)` drops groups with fewer than `n` posts.
- `top_percent(q, within=...)` keeps the best share `q`, of the whole selection or of each
  group. `top_percent(0.05, within="year")` keeps the best 5% of each year, which is fairer
  to new posts than one score for all years.

## Filters for only some posts {#when}

`.when()` applies filters to the posts that match a condition, and leaves the rest alone.
The condition is made of `media`, `ratings`, `extensions`, `min_date` and `max_date`, and
any other filter given is applied to the posts that match it. This asks for more of videos
than of pictures:

```python
query = Query(min_score=50).when(media={"video"}, min_duration=5)
```

## Pools {#pools}

A database built with a site's pools export can search pools as well. `PoolQuery` takes the
pool filters, `ws.collect_pools()` reads the pools that match, and `ws.posts_in()` gives
their posts in page order. The reference has each:
[`PoolQuery`](../reference/python/queries.md#PoolQuery) and
[`Workspace.posts_in`](../reference/python/workspace.md#Workspace-posts_in).

**Next:** [Work with a selection](selections.md).
