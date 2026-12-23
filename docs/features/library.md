---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# The Python library

BooruLab is a Python library first: the app and the command line are built on it.

## Use BooruLab from Python {#python}

Open a database, search it, count and explain, and save, with the same results the app
shows. Start with `Workspace("my_workspace").load_db()`, then call `count`, `explain`,
`collect` and `download`. The [Quick start](../get-started/quick-start.md) shows it in a
few lines, and the guide goes through each task: queries, selections, saving, collections,
sites, progress and errors.

Use it from: Library · [The Python library](../python/index.md)

## Look up a class or a function {#reference}

The Python library reference lists every name the library gives, each with how it is
called and what it does. It is written from the code, so it says what this version has.

Use it from: Library · [Python library reference](../reference/python/index.md)

## Read a database with other tools {#other-tools}

A database is a folder of Parquet files that polars, pandas, DuckDB and others read
directly. For example, `pl.read_parquet("my_workspace/db/tags.parquet")` gives every tag and how many posts carry
it.

Use it from: Library · [Reading a database](../sites/database-files.md)
