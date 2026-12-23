---
type: explanation
version: 0.1.0
owner: bi-toru-to
---

# The Python library

BooruLab is a Python library first, and the app and the `boorulab` command are built on it.
A script can do what they do: search a database, look at what a search finds, and save
files. These pages show how, one task at a time. The
[Python library reference](../reference/python/index.md) lists every name, with its
signature and what it does.

## Install it for a script {#install}

A script needs BooruLab installed in the Python that runs it. The `boorulab` command from
[Install](../get-started/install.md) lives in a folder of its own, which your scripts can't
import from.
[Using it from Python](https://github.com/bi-toru-to/boorulab/blob/main/README.md#using-it-from-python)
gives the two ways to set that up. Then a script starts with one line:

```python
from boorulab import Query, Workspace
```

Every name on these pages is imported from `boorulab` like that, unless the page says
otherwise.

## The main objects {#objects}

A script usually goes through the same four steps, and each has its own object.

| Step | Object | What it is |
|---|---|---|
| Open a database | `Workspace` | A folder with one site's database in it. |
| Say what you want | `Query` | The filters, the order and how many posts to keep. |
| Look at what matched | `PostSet` | The posts a query selected, as a table you can count, sample and combine. |
| Save | `DownloadOptions`, `TagFileOptions`, `ImagePolicy` | How files are named and fetched, what a tag file holds, and how images are resized. |

A `Profile` holds all four as data, for a job you run more than once. The app calls it a
collection.

```python
ws = Workspace("my_workspace").load_db()
query = Query(require="forest, river", min_score=50)
posts = ws.collect(query)
print(len(posts))  # 6
```

## The pages {#pages}

Read them in order the first time. Each one stands on its own after that.

1. [Your first script](first-script.md) goes from an open database to saved files.
2. [Build a query](queries.md) covers the filters, the order and how to even out a selection.
3. [Work with a selection](selections.md) covers counting, sampling, combining and keeping
   the posts a query found.
4. [Save files](saving.md) covers file names, tag files, resizing and the record of what
   was saved.
5. [Run a collection](collections.md) covers a whole job as data: several searches, each
   into its own folder.
6. [Databases and sites](sites-and-data.md) covers building a database, copying part of
   one, and fetching through a site's API.
7. [Progress, stopping and errors](progress-errors.md) covers how a script follows long
   work, stops it, and reads what went wrong.

## What is stable {#stable}

- The names `from boorulab import ...` gives keep their signatures within a minor version:
  0.1.1 takes what 0.1.0 took.
- A name imported from a module inside the library, such as
  `from boorulab.tagfiles import TagPipeline`, may change in any version.
  [More names](../reference/python/more.md) lists the ones the main names take and return.
- A name that starts with `_` is private.

## To add to BooruLab itself {#extend}

A script uses the library. To add a filter, a save step or a site that the app and the
command line also get, write an extension: [Writing an extension](../extending.md).
