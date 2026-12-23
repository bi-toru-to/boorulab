---
type: how-to
version: 0.1.0
owner: bi-toru-to
---

# Run a collection

A `Profile` is a whole job written as data: the searches, the folder each one saves into,
and the options for every step. The app calls it a collection. This page shows how to write
one, check it, run it and keep it. The samples use the
[Quick start](../get-started/quick-start.md)'s database and start like this:

```python
from boorulab import Profile, Workspace

ws = Workspace("my_workspace").load_db()
```

## Write one {#write}

`query` holds the filters every search shares. Each entry of `batches` is one search, with
the filters it adds, and it saves into a folder of its own under `output_dir`.

```python
profile = Profile(
    name="scenery",
    query={"min_score": 50},
    batches={"forest": {"require": "forest"}, "lake": {"require": "lake"}},
    output_dir="saved",
)
print(profile.batch_names())  # ['forest', 'lake']
```

With no `batches`, the profile is one search, saved into a folder named after the
profile, under `output_dir`. [A collection](../reference/settings.md#a-collection) lists
every field of a profile, and [a batch](../reference/settings.md#a-batch) every field of
a batch.

## Check it before it runs {#check}

`ws.plan()` reaches no site and writes nothing. It counts each batch and says where its
files would go.

```python
plan = ws.plan(profile)
for batch in plan.batches:
    print(batch.name, batch.posts)
print(plan.describe().splitlines()[0][:26])  # profile 'scenery': 8 posts
```

A batch that matches nothing, or far more than you meant, shows here.

## Run it {#run}

This step reaches the site.

```python
report = ws.run(profile)
print(report.describe())
print(report.ok)
```

Each batch goes through the profile's steps in order, which are `download` and then
`tag_files` unless you set `stages`. Everything is checked before anything runs, so a
mistake in the last batch stops the run at the start, not an hour in. `only=["lake"]` runs
some of the batches.

`report.ok` is true when every step of every batch finished. `report.failures` counts the
items that failed.

## What a second run does {#again}

A second run fetches only what is missing, because a file already in the folder is left
alone. Rebuild the database with newer posts, run the profile again, and only the new
posts are fetched.

A run also writes down which posts it chose and which it saved, in the workspace's record.
`ws.history(profile.name).unobtained()` gives the posts that were wanted and never saved.
With `history={"skip_obtained": True}`, a run leaves out posts an earlier run saved, even
when their files have since been moved or resized.
[The folder's record](../reference/settings.md#the-folders-record) lists the options.

## Keep it as a file {#file}

A profile saves as JSON, and loads back the same.

```python
profile.save("scenery.json")
print(Profile.load("scenery.json") == profile)  # True
```

The file is the one the app's Collections page reads and writes. The command line runs it
with `boorulab run scenery.json`, and `ws.run("scenery.json")` takes the path too.

## Add a step of your own {#stages}

A step is a function that is given the batch: its posts, its folder and the options. The
`stage` decorator registers one under a name, and a profile runs it by listing that name in
`stages`.

```python
from boorulab import stage


@stage("count_posts", help="Print how many posts the batch has.")
def count_posts(ctx):
    print(len(ctx.posts))


counted = Profile(
    name="count", query={"require": "lake"}, stages=["count_posts"], output_dir="saved"
)
print(ws.run(counted).ok)  # True
```

This run reaches no site, because its only step is yours.
[`StageContext`](../reference/python/collections.md#StageContext) lists what a step is
given. To give the step to the app and the command line as well, put it in an extension:
[Writing an extension](../extending.md).

**Next:** [Databases and sites](sites-and-data.md).
