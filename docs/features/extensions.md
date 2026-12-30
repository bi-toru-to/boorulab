---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Extensions

Add-ons that ship beside BooruLab. Each one is installed on its own, and its README in
the extensions repository says how.

## Show each pool as one post {#one-per-pool}

Show a comic or any other pool as a single post in the grid, so a forty-page pool is one
tile, not forty. Add the step **One post per pool** in the Filters panel, or write
`one_per_pool:first` in the search box. It needs a database that has the site's pools.

Use it from: App · Library · Extension one_per_pool · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/one_per_pool)

## Resize and convert videos {#videos}

Resize and convert videos with FFmpeg, as the Save dialog does images, to mp4 or webm at the size you choose. Add **Videos, with FFmpeg** under the Save dialog's Images.

Use it from: Extension video_ffmpeg · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/video_ffmpeg)

## Every video setting {#videos-advanced}

Every FFmpeg setting for saved videos: codecs from H.264 to AV1, frame rate, length and sound. Choose **Videos, with FFmpeg (advanced)** under the Save dialog's Images.

Use it from: Extension video_advanced · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/video_advanced)

## Find saved pictures that look alike {#similar-pictures}

Find the pictures you have saved that look like a post, or like a picture file of your own. Right-click a post and choose **Find similar saved pictures**.

Use it from: Extension similar_images · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/similar_images)

## Save each image in its smallest format {#smallest-format}

Save each image in whichever of the formats you allow makes it smallest, such as PNG or lossless WebP. Add **Smallest of several formats** under the Save dialog's Images.

Use it from: Extension smallest_format · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/smallest_format)

## Find a tag by its names in other languages {#other-names}

The search box finds a tag by its other names: 初音ミク finds `hatsune_miku`.

Use it from: Extension other_names · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/other_names)

## A checksum file for each saved folder {#checksums}

Each save writes a checksum of every file in the folder, so you can check them later. `sha256sum -c checksums.txt` checks them all.

Use it from: Extension checksums · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/checksums)

## Compare a collection's runs {#compare-runs}

See what each run of a collection chose and saved, and what two runs differ by, with **Compare runs…** on a folder's row in History.

Use it from: Extension compare_runs · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/compare_runs)

## Leave out the tags others imply {#drop-implied}

A tag-file step that leaves out the tags a post's other tags imply. With `red_fox`, for example, it leaves out `fox` and `canine`.

Use it from: Extension drop_implied · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/drop_implied)

## Write only the tags you name {#keep-only}

A tag-file step that writes only the tags you name. For example, `*_hair` keeps `long_hair` and `red_hair`, and nothing else.

Use it from: Extension keep_only · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/keep_only)

## Export posts as SQLite and more {#export-as}

Export posts, or a whole database, as an SQLite file or another format, with **File > Export as…**.

Use it from: Extension export_as · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/export_as)

## Write a saved folder's tag files again {#retag}

Write a saved folder's tag files again, another way, without fetching anything, with **Rewrite tag files…** on a folder's row in History.

Use it from: Extension retag · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/retag)

## Files for model-making tools {#handoff}

A save step that writes, beside a saved folder, the files that tools for making image models read, and `HANDOFF.md`, which says which file is for which tool.

Use it from: Extension trainer_handoff · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/trainer_handoff)

## A game while a save runs {#minigame}

Games that follow a save's or a fetch's progress while it runs, in the **Games** tab beside Grid, Table and Stats.

Use it from: Extension minigame · [Its README](https://github.com/bi-toru-to/boorulab-extensions/tree/main/minigame)

## See whether an extension has a newer version {#newer-versions}

Settings > Extensions > **Check for newer versions** says which installed extensions
have a newer version out, by asking the GitHub repository each extension names as its
home, and only when you click it. Nothing is downloaded or installed. To update one,
install it again as you installed it.

Use it from: App · Command line · [Writing an extension](../extending.md#versions)

## Turn an extension off {#manage}

Settings > Extensions lists what each extension added and can turn one off, and
`boorulab --no-extensions` runs without any. An extension is code that runs with your
rights, so install only ones you trust.

A [site module](../reference/site-modules.md), a Python file that adds a site, is code too
but not an extension: `--no-extensions` leaves it running. To run without one, take it out
of your sites folder.

Use it from: App · Command line · [Writing an extension](../extending.md)
