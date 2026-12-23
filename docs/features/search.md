---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Search

Ask a whole catalogue anything, offline, in the words you'd use on the site.

## Search the way the site does, without its limits {#booru-search}

Type tags as on the booru: `forest river` needs both, `-night` leaves one out, `a | b` takes
either, `*` matches any run of letters, and `order:score` sorts. There is no limit on how many
tags you use, and every page is there, since the whole catalogue is on your disk. In the app
it's the search box at the top, and Help > Search syntax lists every term.

Use it from: App · Command line · Library · [Search syntax](../reference/query-syntax.md)

## Narrow by score, size, date and more {#filters}

Set ranges on score, favourites, file size, width and height, aspect ratio, duration and
upload date, and choose ratings, media and file types. In the app they're in the Filters
panel, or written in the search box as `score:>=50`. `boorulab filters` lists every one.

Use it from: App · Command line · Library · [Search syntax](../reference/query-syntax.md)

## Balance a selection {#shaping}

Cap the posts any one artist or character gives, keep the top share by score, or drop
thin groups, with `limit_per:group=artist;n=3` in the search box or a step in the Filters
panel. A post with several artists counts for the rarest, so another artist
can pass the cap, and `assign=all` gives each their own best N. For a random sample that repeats, sort with
`order:random randseed:7` and keep the first N. Balancing a whole site takes
[about 1.8 GB](../measured.md#balancing-a-selection) of memory, so filter first.

Use it from: App · Command line · Library · [Search syntax](../reference/query-syntax.md)

## See the tags that go with a search {#related-tags}

See which tags come with a search, how often, and how much more often than across the site,
or find a tag by part of its name. The Tags screen and the Inspector show them;
`boorulab tags related` and `boorulab tags search` do the same in a terminal.

Use it from: App · Command line · Library

## Search pools {#pools}

Find pools by name, by what they are about, or by a post they hold, and search the posts of a
pool, in its order. `boorulab pools` finds them, and `pool:` in the search box searches one. It
needs a database built with the site's pools.

Use it from: App · Command line · Library

## Keep lists of posts, and search by them {#post-lists}

A post list is a named file of post ids or md5s: `list:NAME` searches its posts, and
`-list:NAME` leaves them out. Make one from what's selected, from the files in a folder (by
their md5, whatever their names), from a save's record, or link a file kept elsewhere. The
Lists panel holds them, and `boorulab lists` makes them in a terminal.

Use it from: App · Command line · Library

## Leave out what you already have {#already-have}

Search the posts you have on disk, found by their files' md5s, or leave them out of every
search, so a save brings only new pictures. Make a list from your folder, then add
`-list:NAME` to a search.

Use it from: App · Command line · Library

## Save a search to use again {#saved-searches}

Keep a search under a name with the ☆ beside the search box, and open it again from the
**Saved searches** panel: `forest -night` kept as "Forests" is one click away next time. A
saved search keeps the words you typed, so it reads them the same way each time.

Use it from: App

## Your own words for searches {#aliases}

Give a long search a short name of your own, and every search reads it as the long one.
Settings > Search aliases keeps them, for every site or for one.

Use it from: App

## Leave out tags everywhere {#always-leave-out}

List tags you never want, your blacklist, and every search leaves them out. Settings >
Always leave out keeps them, for every site or for one, and one switch turns it off until you
turn it on again.

Use it from: App
