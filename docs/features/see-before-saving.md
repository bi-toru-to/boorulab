---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# See it before you save it

Every search shows what it found before anything is downloaded.

## See the count as you type {#live-count}

The number of posts a search finds updates as you type, out of the whole catalogue.
`boorulab query` counts one in a terminal.

Use it from: App · Command line · Library

## See what each filter removed {#funnel}

The Funnel lists each filter in turn, with how many posts were left after it and how many it
removed, so you see which one narrowed the search. `boorulab query --explain` prints the same.

Use it from: App · Command line · Library

## Browse as a grid, a table or stats {#views}

See the results as labelled thumbnails, a table of their details, or stats by rating, media,
file type, score and date, with their size on disk, and switch with Grid,
Table and **Stats**. Stats for `sky cloud` shows, say, 459 posts and 690 MB. With
several sites, Stats counts each picture once, but past 200,000 posts on a site it counts
each site on its own. On the keyboard, the grid is one Tab stop: arrows move, Space picks
and Enter enlarges.

Use it from: App

## Look closely at one post {#inspector}

The **Inspector** shows the tags the selected posts share. Pick ten posts of a forest, for
example, and `tree` and `outdoors` head its list. Double-click a post to see it large, with its tags,
details and links to its page on the site.

Use it from: App

## Plan a save before you make it {#dry-run}

Before anything is fetched, the Save dialog shows how many posts, how much disk, and the
first files as they would be saved. `--dry-run` on `boorulab get` or `boorulab run` prints
the plan and downloads nothing.

Use it from: App · Command line · Library
