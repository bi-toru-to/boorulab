---
type: how-to
version: 0.1.1
owner: bi-toru-to
---

# Build a database

A database is a site's posts, tags and pools kept on your disk, where any search is answered
offline. Build one from the site's exports where it has them, or fetch one through its API.
Which a site has is on [its page](index.md#compare).

Each database lives in a **workspace**: a folder for one site, holding the site's exports,
the database built from them in `db/`, and that database's saved searches, collections and
records of what was saved. Keep one workspace for each site, or for each fetch.

## What a database holds {#what-it-holds}

A database holds what the site says about each post, not the post's image or video: its id,
tags, rating, score, favourites, width and height, file type and size, md5, date, source
link, parent and pools. [Reading a database with other tools](database-files.md) lists
every column. That is why e621's 6 million posts take about 1 GB
([measured](../measured.md#disk)).

- **Images and videos** reach your disk only when you save posts, into the folder you
  choose: [Save](../features/save.md).
- **Thumbnails** the app shows are fetched from the site as you browse and kept in the
  workspace's `.cache/` folder, up to **Thumbnails kept on disk** in Settings > Memory and
  speed (1 GB for each database by default). The least recently shown are deleted first,
  and anything there may be deleted: it is fetched again when needed.

This is the same for a database built from exports and one fetched through an API.

## From a site's exports {#from-exports}

An export is a set of files a site publishes of its whole catalogue's data: every post's
tags and details, as they were on the day the site wrote them. e621 is the built-in site
with exports, and it lists them, so BooruLab can download them for you. It does that only
when you ask. **You need** free disk and memory for the build:

--8<-- "docs/measured.md:build-cost"

- **In the app:** in **Sources**, click **Build from a site's exports…**. Choose the site
  and an empty folder, and give the database a name, such as `e621`. The dialog shows each
  export file the site lists with its size and date, and the room needed and free. Click
  **Download the exports and build**. Progress shows on the database's card and in Jobs.
- **In a terminal:**

    ```bash
    boorulab db download --root e621 --build --topup
    ```

    `--dry-run` shows the files, their sizes, dates and addresses and the room needed, and
    downloads nothing. `--tables posts,tags` takes only those tables.

What to know about the download:

- **Export files, and nothing else.** For e621 that is about 2 GB. No image or video is
  downloaded.
- **Only the tables BooruLab reads:** posts, tags, pools and tag aliases, and any
  other the site's profile or an enabled extension reads. For e621 that is seven files
  ([which ones](e621.md#exports)). Other files a site lists are left alone.
- **Each file is checked** against the size and checksum the site lists for it. One that
  doesn't match is removed, and the error says to run the command again.
- **A stopped download carries on.** Run the same command again, or click **Resume** on
  the job. If the site has replaced the file since, it starts again and says so.
- **Each file is named for its date,** the day the site wrote it, such as
  `posts-2026-01-01.csv.gz`.
- **Newer posts.** e621 writes its exports once a day, so they can be up to a day old.
  `--topup`, or the ticked box in the app, then adds the tags and details of the posts
  uploaded since the exports were written, through the site's API.

### From files you downloaded yourself {#by-hand}

1. Make a folder for the workspace, such as `e621`.
2. Download the site's exports into it from
   [e621's export page](https://e621.net/db_export/). You need `posts` and `tags`; `pools`
   and `tag_aliases` are optional. Keep the names they download with.
3. Build the database.

    - **In the app:** in **Sources**, click **Add a folder…**, choose the folder and give
      it a name, such as `e621`. It says which exports it found and which site they are.
      Click **Add and build**.
    - **In a terminal:**

        ```bash
        boorulab db build --root e621 --threads 4
        ```

    The site is recognised from the posts file's columns; `--site NAME` names it instead.
    `--memory` sets how much memory reading the posts may use: by default half of what is
    free, or a size such as `2GB`. The build as a whole uses more than that, as
    **You need** above says.

4. Check it: `boorulab db status --root e621` says which export files are there and what
   is built from them.

When a folder has several exports of a table, the newest is built: by the date in its
name, or, where a name has no date, the file written last.

## Through a site's API {#from-an-api}

For a site with no exports, such as Danbooru, Safebooru or Gelbooru, BooruLab fetches a
search's posts through the site's API and keeps them as a database. It holds only what the
search found, not the whole site.

**You need** an account's key for Gelbooru. Danbooru and e621 use one if you have it
([Accounts and API keys](index.md#accounts)).

- **In the app:** in **Sources**, click **Fetch from a site…**. Choose the site, write the
  search in the site's own words, such as `forest river`, say how many posts at most, and
  choose an empty folder for the new database.
- **In a terminal:**

    ```bash
    boorulab api fetch --site safebooru --require "forest, river" --limit 500 --root safebooru_forest
    ```

    The search takes the same flags as `boorulab query`, such as `--require`, `--exclude`
    and `--min-score`. `--search` passes words in the site's own syntax as they are
    written.

What to know about a fetch:

- **The site's search does what it can.** BooruLab sends as much of your search as the site
  takes, within its limit on tags, and checks the rest on each page it gets. A search the
  site can't narrow may need many pages for a few posts.
- **Newest first.** `--oldest` starts from the oldest posts instead, so `--limit` keeps the
  oldest.
- **At most 200 pages** unless `--max-requests` allows more. How many posts a page holds is
  on each site's page. An update adds newer posts oldest first, so one that stops there
  has missed none up to where it stopped, and says the site may have more: update again for
  the rest. The exception is a site you added whose profile gives no way to list its posts
  oldest first. An update of it that stops there may have missed some newer posts, which
  later updates do not go back for, and says so.
- **One request a second**, the rate each built-in site asks for. A fetch of 20,000
  Danbooru posts takes 100 pages, so at least 100 seconds, then a few more requests for the
  tags.
- **Tag counts** are the site's own, from a few more requests, and `--tag-counts fetched`
  counts only within the posts fetched. `--aliases` also fetches the tag aliases that point at the
  posts' tags, and pools are looked up where the site has them (`--no-pools` skips them).

The fetched posts are kept as a BooruLab export in the workspace, in `exports/<site>-api`,
and the database is built from it. What is fetched is each post's tags and details, as
the site gives them at that moment, and no image or video.

## Bring a database up to date {#update}

A database holds a site's tags and details as they were when its export files were
written, or when it was fetched. If it was built from export files with a date in their
names, as the ones BooruLab downloads have, its card in **Sources** and `boorulab db status`
give that date. One action brings a database up to date, using whatever its site offers:

| How the database was made | What an update does |
|---|---|
| Built from export files, and the site lists its current ones | Downloads the site's current export files for the database's tables, if you don't have them, builds what changed, then adds the tags and details of newer posts, through the site's API. |
| Built from export files, and the site has an API but no such list | Adds the tags and details of newer posts, through the site's API. |
| Fetched through the site's API | Runs the same search again, adds the tags and details of the newer posts it finds, and builds the database again. |

Some databases can't be updated this way, and `boorulab db update` says why:

- One built from another database's export (`boorulab db build --from`): export that
  database again and build from the new export.
- One whose site has neither a list of its export files nor an API: download its newer
  export files yourself and run `boorulab db build`.
- One fetched through an API whose fetched export (`exports/<site>-api` in the workspace,
  unless you chose another folder) was deleted or moved: put the export back, or fetch the
  search again into a new folder.

To update a database:

- **In the app:** **Update…** on the database's card. It says what it would do, with the
  export files' sizes and dates and the room needed, before it does anything.
- **In a terminal:** `boorulab db update --root e621`. `--dry-run` says what it would do,
  `--posts-only` leaves the export files as they are, and `--exports-only` asks nothing of
  the API: posts that an earlier update added through it, and that the new export files
  lack, are then removed from the database, and the update says so.
- **Which tables:** an update keeps up to date the tables the database was built with and
  those the folder has export files of. One you left out when you built the database stays
  out; `boorulab db download --tables` adds it.

What to know about an update:

- **Nothing newer, nothing downloaded.** When your export files are the ones the site
  lists, only the tags and details of newer posts are added. If you deleted yours to save
  room, an update downloads the site's current ones.
- **Only tags and details change.** Images and videos you saved are not touched, and none
  is downloaded.
- **The database is closed while it is built again:** minutes for a large site.
- **Older export files are kept.** In a terminal, the update says how much room they take.
  `--remove-older`, or **Delete the older export files** under More options, deletes them
  once the new ones are checked. **Remember this choice** beside it makes every update in
  the app start that way, and Settings > Storage changes it. Only files named as a site's
  exports are, such as `posts.csv.gz` or `posts-2026-12-17.csv.gz`, are deleted, never
  `posts-my notes.csv`. One that another program has open, or that is read-only, stays, and
  the update says so and goes on.
- **Posts added through the API hold what the site says now.** The next export replaces
  them with its own rows.
- **Deleted posts leave only with new export files.** When a database is built from newer
  ones, the posts e621 has deleted by then are left out. An update through the API only
  adds newer posts: one the database already holds stays as it was fetched, even after
  the site changes or deletes it. If your database was fetched through an API, fetch the
  search again into an empty folder to hold only what the site lists now.

`boorulab api topup` does only what the second row says, and takes search flags to add only
some of the newer posts. `boorulab api sync` does only what the third row says.

## Keep what a live search found {#from-a-live-search}

A live search in the app keeps nothing. To search what it found offline, or with others,
click **Keep these…**. Its posts are then fetched into a database of their own, as above.

## From a BooruLab export {#from-a-boorulab-export}

A database can be passed on as a BooruLab export: part of it or all of it, with the tags,
pools and aliases its posts use, for another computer or person.

```bash
boorulab db export forest_export --root e621 --require "forest, river"
boorulab db build --from forest_export --root forest_copy
```

`--format csv` writes files any spreadsheet opens. The default, Parquet, keeps each
column's type. `boorulab db append forest_export --root e621` adds an export's new posts to a
database that already exists, without building it again.

## Several databases {#several}

The app remembers every database added in **Sources**, by name, and its database picker
offers each. `boorulab app --db e621=PATH --db danbooru=PATH` opens some by name when it
starts. A search of several at once is [its own how-to](../how-to/search-several-sites.md).
