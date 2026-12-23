---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Sites and databases

The boorus BooruLab works with, how it keeps a copy of a site's catalogue, and searching
several sites at once. Each site's details, the steps to build a database and how to add a
site are under [The built-in sites](../sites/index.md).

## Search the boorus you use {#built-in-sites}

Danbooru, Safebooru, e621 and Gelbooru are built in. `boorulab sites` lists the sites known,
and `boorulab site NAME` shows one's ratings and tag categories.

Use it from: App · Command line · Library · [The built-in sites](../sites/index.md)

## Add a booru that isn't built in {#add-a-site}

Describe any other booru in a site profile, a file (not code) that gives its ratings, tag
categories, the columns of its exports and its API. Put it in your sites folder, for example
as `mybooru.json`, and every command and the app can use it (`boorulab sites` lists it). A built-in site can be changed
the same way, but a site that isn't laid out as a booru, such as one whose posts are
galleries, can't be added.

Use it from: App · Command line · Library · [Add a site](../sites/add-a-site.md)

## Keep a site's whole catalogue on your disk {#local-database}

Build a site's export files into a database that answers any search in seconds, offline.
It holds each post's tags and details as of the exports' date, not its image or video
([what a database holds](../sites/build-a-database.md#what-it-holds)). Where a site lists
its exports, Sources > **Build from a site's exports…** or `boorulab db download --build`
downloads them when you ask and builds. `boorulab db build` builds files you downloaded
yourself.

Use it from: App · Command line · Library · [Build a database](../sites/build-a-database.md#from-exports)

## Bring a database up to date {#update}

**Update…** on a database's card, or `boorulab db update`, brings it up to date, using
whatever its site offers: the newer export files and a build of what changed, then the
tags and details of newer posts, through the site's API. It says what it would do first.
Images and videos you saved are not touched, and none is downloaded.

Use it from: App · Command line · Library · [Build a database](../sites/build-a-database.md#update)

## Search a site live, with nothing to download {#live-search}

Choose a site marked "live" in the database picker to search it through its API, page by
page, with nothing built first. It's the quickest way to try BooruLab: Safebooru needs no
account, and **Search Safebooru now** on the Sources screen starts it.

Use it from: App · Library · [Three ways to reach a site](../sites/index.md#routes)

## Fetch posts through a site's API {#api-fetch}

For a site without exports, fetch a search through the site's API into a database, at
the rate the site asks for. What is fetched is each post's tags and details, not its
image or video. In Sources, **Fetch from a site…** makes one, and **Update…** runs
the database's search again to add the tags and details of newer posts. `boorulab api` does both in
a terminal.

Use it from: App · Command line · Library · [Build a database](../sites/build-a-database.md#from-an-api)

## Use your account's API key {#accounts}

Some sites need an account's key, and others give more with one. Give it once, in the app's
Sources screen or with `boorulab auth set`. It is kept in your system keychain or, where
there is none, in a file in your config folder, and never in a file you share.
`boorulab auth test` checks that it works.

Use it from: App · Command line · [Accounts and API keys](../sites/index.md#accounts)

## Pass a database on as an export {#exports}

Write part of a database as a BooruLab export, for another computer or person, and add an
export's new posts to a database without building it again, with `boorulab db export` and
`boorulab db append`.

Use it from: Command line · Library · [Build a database](../sites/build-a-database.md#from-a-boorulab-export)

## See several sites in one grid {#several-sites}

Search two or more sites you have a database for, such as Danbooru, e621 and Gelbooru,
and get one combined grid, to merge, compare or mix results from several boorus. The same picture
found on more than one site shows up once, with a badge for each site, and **Save…**
saves it once. In the Workbench, click **+ Sites** beside the database picker. Live
searches can't be combined.

Use it from: App · Library · Language models · [How to](../how-to/search-several-sites.md)

## Show only the pictures several sites agree on {#combine}

Choose which pictures a search of several sites shows, by which sites have them: on any of
them, on every one, only on the first, or on at least as many as you set. In **+ Sites**,
choose under **Show images**. The count, the grid, saves and collections all follow it.

Use it from: App · Library · Language models · [How to](../how-to/search-several-sites.md)

## Balance several sites' pictures as one set {#shape-together}

Steps such as "at most 3 per artist" and "the best 100" count every site's pictures
together, artists matched by name. To shape each site on its own, untick **Shape them
together** in **+ Sites**, which shows when the search has such a step. Steps that work on
one site's pools can't count sites together.

Use it from: App · Library · Language models · [How to](../how-to/search-several-sites.md)

## Choose which site's post a shared picture comes with {#site-order}

A picture several sites have comes with one site's tags and post details. In **+ Sites**,
under **When several have a picture, take the post**, choose the first site in your
order, the post with the most tags, the highest score or the most favourites. Move the
sites up or down to set the order, which also settles a tie. The grid, saves and
collections all follow it.

Use it from: App · Library · Language models · [How to](../how-to/search-several-sites.md)
