---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Save

Saving the posts a search finds: where they go, what they are called, and what comes
with them.

## Name folders and files after the posts {#named-folders}

Save into folders and file names built from any post attribute, such as
`{artist}/{date:%Y-%m}_{id}`, to sort downloads by artist, date or rating. In the app,
click **Save…** and fill in **Layout** and **File names**. On the command line, use
`boorulab get` with `--subdir` and `--filename`, and `boorulab attributes` lists what you
can use. A file already in the folder isn't fetched again.

Use it from: App · Command line · Library

## Write each other site's tags too {#other-sites-tags}

When you save from several sites, every other site that has a picture can write its own
tag file beside it, in its own words, such as `5.danbooru.txt` next to `5.png` and `5.txt`. Turn on
**Also write each other site's tags** in the tag file options, and name those files as you
like, such as `{database}/{name}.txt` for a folder per site. Nothing more is downloaded.

Use it from: App · Library · [How to](../how-to/search-several-sites.md#save-what-the-grid-shows)

## Write one site's tag files differently {#tags-by-site}

When you save from several sites, each site's tag files can follow options of their own:
its own categories, where one site has a category another lacks, its own tags to leave out,
or no tag files at all. In the tag file options, open **Differently for one site**.
Collections keep these as `tag_files_by_site`.

Use it from: App · Library · [How to](../how-to/search-several-sites.md#save-what-the-grid-shows)

## Write a tag file beside each picture {#tag-files}

Write a text file of the post's tags beside each picture, with its categories in the order
you choose and steps such as text before an artist's name, tags left out, or spaces for
underscores.
Turn on **A tag file beside each file** in the Save dialog, or use `--tag-files`.

Use it from: App · Command line · Library · [Save options](../reference/settings.md)

## Resize and convert faithfully {#resize}

Resize and convert images with libvips, keeping their transparency, colour depth and colour
profiles. Choose it under Images in the Save dialog, or run `boorulab resize` on a folder you
already saved.

Use it from: App · Command line · Library · [Save options](../reference/settings.md)

## Save again, and fetch only what's new {#never-twice}

A file already in the folder isn't fetched again, so a second save brings only what's new,
and a stopped save picks up where it left off. This goes by folder and file name: a post
saved elsewhere, or under another name, is fetched again. In the app, **Leave out posts
saved here before** goes by the folder's record instead, whatever its files are called.
Every original is checked against the site's md5.

Use it from: App · Command line · Library · [Leave out what you have elsewhere](search.md#already-have)

## A save your disk can't hold is refused {#disk-check}

Before it starts, a save adds up how much it will download and stops if the disk doesn't have room,
rather than filling it halfway through. It says, for example, `not enough space for this
save: the files still to fetch need 2.2 GB, and 1.0 GB is free at …`.

Use it from: App · Command line · Library
