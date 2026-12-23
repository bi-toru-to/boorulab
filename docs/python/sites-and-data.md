---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Databases and sites

A script can copy part of a database, build a database from a BooruLab export, and fetch
posts through a site's API.
This page shows each. The samples use the [Quick start](../get-started/quick-start.md)'s
database and start like this:

```python
from boorulab import SITES, Query, Workspace, build_from_export, fetch, sync, write_database_export

ws = Workspace("my_workspace").load_db()
```

## Which site a database is from {#site}

Every workspace has a site, which decides how its tags, ratings and file addresses are
read. `SITES` holds the sites BooruLab knows.

```python
print(ws.site.name)  # e621
print([site.name for site in SITES])  # ['danbooru', 'e621', 'gelbooru', 'safebooru']
```

A site is data, so a script can add one: [Add a site](../sites/add-a-site.md).

## Build a database from a site's exports {#build}

Where a site lists its export files, as e621 does, `plan_exports()` asks for the list
and says what a folder lacks of it, and `download_database()` downloads the files, builds
the database and, with `topup=True`, adds the tags and details of newer posts through the
site's API. Both reach the site. The export files hold each post's tags and details as of
their date, and no images or videos.

```python
from boorulab import download_database, plan_exports, update_database

plan = plan_exports("e621_workspace", "e621", build=True)
print("\n".join(plan.lines()))  # each export file, its size and date, and the room needed
report = download_database("e621_workspace", "e621", topup=True)
print(report.describe())

# Later: the current export files for the database's tables, if the folder lacks
# them, what changed built again, then the tags and details of newer posts.
print(update_database("e621_workspace").describe())
```

`update_database()` brings any database up to date, using whatever its site offers, so the
same call serves one that was fetched through an API.

For files you downloaded yourself, the command line builds them: `boorulab db build` in
the workspace's folder, as [Build a database](../sites/build-a-database.md#by-hand) shows.
A script then opens the result with `Workspace(folder).load_db()`.

## Copy part of a database {#copy}

`write_database_export()` writes the posts a query selects, with their tags, to a folder.
`build_from_export()` builds a database from that folder. Together they make a small
database out of a large one, which opens faster and can be given to someone else.

```python
written = write_database_export(ws, Query(require="forest"), "exports/forest")
print(written.describe()[:17])  # 10 posts, 11 tags
build_from_export("forest_workspace", "exports/forest")
print(Workspace("forest_workspace").load_db().total_posts())  # 10
```

The export is parquet unless you ask for `format="csv"`.
[Reading a database with other tools](../sites/database-files.md) lists its files and
columns.

## Fetch through a site's API {#fetch}

`fetch()` asks a site for the posts a search matches and writes them as an export. Build a
database from it the same way. This step reaches the site.

```python
report = fetch("safebooru", "exports/sky", search="sky", limit=200)
print(report.describe())
build_from_export("sky_workspace", "exports/sky")
```

`search` is written as on the site. Always give a `limit` the first time, because a broad
search can match millions of posts, and each request returns at most a few hundred.

Later, `sync()` adds the posts the site has gained since. It runs the same search again,
upward from the newest post the export has, so one that stops at its limit of requests
has left no gap: the next carries on from there.

```python
sync("exports/sky")
build_from_export("sky_workspace", "exports/sky")
```

The build runs again only when the export has changed.

## Keys {#keys}

Some sites need an account's API key, and others answer more requests with one. Store it
once with `boorulab auth set` and the site's name, and every script and the app use it from
there. Don't write a key in a script: a script gets shared, and the key goes with it.
Each [site's page](../sites/index.md) says whether it needs one and where to get it.

## Memory {#memory}

BooruLab sizes its work to the memory the computer has free. A workspace keeps what its
searches have read, so the next search is faster, in up to 15% of the free memory. To give
it less, pass `cache_budget` as an amount, such as `"500MB"`, or as a share of the free
memory written as text, such as `"10%"`. A plain number is a number of bytes.

```python
small = Workspace("my_workspace", cache_budget="500MB").load_db()
print(small.total_posts())  # 12
```

A build takes up to half of the free memory. `build_from_export()` takes `memory` the same
way, such as `memory="2GB"`.

**Next:** [Progress, stopping and errors](progress-errors.md).
