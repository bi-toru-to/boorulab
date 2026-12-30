---
type: how-to
version: 0.1.1
owner: bi-toru-to
---

# Add a site

Any booru can be added with a **site profile**, a JSON file that describes it, which you
put in your sites folder. It's data, not code, so a profile someone else wrote runs nothing on your
computer. A built-in site can be changed the same way.

Start with step 1, finding out what the site offers. At the end of step 5, BooruLab lists
the site beside the built-in ones and has a database of it.

**You need:** BooruLab installed ([Install](../get-started/install.md)), the site's own
help pages for its exports or API, a text editor, and enough JSON to edit a file of it.
You need no Python unless the site needs code. The site must be laid out as a booru, as
[Sites that can't be added](#cannot-add) explains.

## 1. Find out what the site offers {#find-out}

Read the site's help pages, or its API's, for:

- whether it publishes exports, and their columns;
- whether it has an API, whether it needs an account, and how fast it may be asked;
- its ratings and tag categories, with the codes or numbers it uses for them;
- where its files are kept.

A site running the same software as a built-in one is the simplest case. Start from that
site's profile and change its name and addresses. For example, Safebooru runs Gelbooru's
software, and Danbooru runs its own, which other boorus run too.

## 2. Write the profile {#write}

Here is a profile for a site with exports, whose posts file has the columns `post_id`, `hash`, `rating`, `tags`,
`extension` and `points`, and whose tags file has `name`, `type` and `count`:

```json
{
  "name": "mybooru",
  "title": "My booru",
  "description": "mybooru.example, from its exports.",
  "exports": {
    "posts": {
      "stem": "posts",
      "columns": {
        "id": {"sources": ["post_id"], "parse": "int"},
        "md5": {"sources": ["hash"], "parse": "text"},
        "rating": {"sources": ["rating"], "parse": "rating"},
        "tags": {"sources": ["tags"], "parse": {"kind": "split", "sep": " "}},
        "file_ext": {"sources": ["extension"], "parse": "text"},
        "score": {"sources": ["points"], "parse": "int"}
      }
    },
    "tags": {
      "stem": "tags",
      "columns": {
        "name": {"sources": ["name"], "parse": "text"},
        "category": {"sources": ["type"], "parse": "category"},
        "post_count": {"sources": ["count"], "parse": "int"}
      }
    }
  },
  "ratings": [["g", "general"], ["s", "sensitive"], ["q", "questionable"], ["e", "explicit"]],
  "tag_categories": [[0, "general"], [1, "artist"], [3, "copyright"], [4, "character"], [5, "meta"]],
  "tag_attributes": [
    {"name": "artist", "category": "artist"},
    {"name": "artists", "category": "artist", "pick": "all"}
  ],
  "tag_order": ["artist", "copyright", "character", "general", "meta"],
  "cdn": {
    "base_url": "https://cdn.mybooru.example",
    "variants": {"original": {"url": "{base_url}/{md5|slice:0:2}/{md5}.{file_ext}"}}
  },
  "post_page": "https://mybooru.example/posts/{id}"
}
```

- `stem` is how the export's files begin: `posts` reads `posts-2026-01-01.csv.gz`.
- `sources` lists the names a column may have in the file, and BooruLab reads whichever the
  file has.
- `parse` says how its text is read: `int`, `float`, `text`, `bool`, `rating`, `category`,
  `split` (a list, with its separator), `lines`, `timestamp` (with its `formats`, such as
  `["%Y-%m-%d %H:%M:%S"]`) and others.
- `drop_rows`, in a table beside its `columns`, leaves out rows by one column's values,
  such as posts the site has deleted: `"drop_rows": {"sources": ["is_deleted"], "values":
  ["t"], "kept": ["f"]}`. An export without that column isn't built, because those rows
  couldn't be told from the rest. `kept` is optional and lists the values of the other rows:
  with it, an export that has any other value there isn't built either. A row with no value
  there is always kept.
- `tag_attributes` names what file names and tag files can use, such as the artist used on
  the fewest posts, or every artist with `"pick": "all"`.
- A file address is a template over the post's columns. For example, `{md5|slice:0:2}` is
  the md5's first two letters.

A site that lists its export files as JSON can have BooruLab download them
(`boorulab db download`, and **Build from a site's exports…** in the app). Its profile
names the list in an `export_list` part, beside an `api` part that gives the site's address:
`"export_list": {"path": "/db_exports.json", "hosts": ["files.mybooru.example"]}`.

- `path` is the list's address: a path under the API's base URL, or a whole https address.
- `hosts` names the hosts a file may be on besides the list's own. A file anywhere else
  is refused.
- The list is read as a JSON list of entries, each with its table's `name` (the `stem`
  above), the file's `url`, and, where the site gives them, its `file_size` in bytes, its
  `checksum` (SHA-256) and when it was written, `updated_at`. A site that names these
  otherwise says so with `name`, `url`, `size`, `checksum`, `checksum_kind` (`sha256` or
  `md5`) and `updated`, and with `items` where the entries are inside the answer.
- Only entries for tables the profile reads are taken, and each file is saved under a
  name BooruLab makes, `<stem>-<date>.csv.gz`.

Without the `exports` part, and with an `api` part, the profile describes a site reached
through its API, as Danbooru, Safebooru and Gelbooru are. An API's part is longer, so start
from a built-in site's: `boorulab site safebooru --save` writes Safebooru's whole profile to
`safebooru.json` in the sites folder. Rename that file and change the `name` in it, or it
replaces Safebooru.

A site whose pages continue by a search term (`"paging": {"kind": "search", ...}`, as
Gelbooru's and Safebooru's do with `id:<N`) should also name the term that makes it list
oldest first, as `"ascending": "sort:id:asc"`. With it, an update reads newer posts
oldest first, starting just after the newest one the database holds, so one that stops at
its limit of requests has left no gap. Without it, BooruLab can't list the site's posts
oldest first, and an update that stops at that limit may miss some newer posts; it says so
when it does.

## 3. Put it in the sites folder {#sites-folder}

The sites folder is `sites` in BooruLab's config folder: `%APPDATA%\boorulab\sites` on
Windows, `~/.config/boorulab/sites` elsewhere. In the app, **Settings > Search aliases >
Open the sites folder** opens it. Save the profile there as `mybooru.json`.

Every command and the app read the folder when they start, so stop the app and start it
again after adding a file. Closing its browser tab doesn't stop it: press Ctrl+C in its
terminal, or close that window. A file that can't be read is named in a warning, with what
is wrong in it, and the other sites still load.

## 4. Check it {#check}

```bash
boorulab sites
boorulab site mybooru
```

`boorulab sites` lists it beside the built-in sites, with how it is reached.
`boorulab site mybooru` shows its ratings, categories, the names it offers, and, for each export, which
column comes from which header.

## 5. Build a database of it {#build}

Put the site's exports in a workspace folder and build them, as for e621
([Build a database](build-a-database.md#by-hand)). A profile with an `export_list` can
use `boorulab db download --site mybooru --root mybooru --build` instead.

```bash
boorulab db build --root mybooru
```

BooruLab tells the site from the posts file's columns. If another site's profile reads them
as well, `--site mybooru` says which. For a site with an API,
`boorulab api fetch --site mybooru` fetches a search, and `boorulab auth set mybooru` keeps its key, as for a built-in
site. In the app, **Sources** offers it like the others.

A key `auth set` keeps is sent only to the API address the profile had then. A key in
`BOORULAB_MYBOORU_API_KEY`, or one an older BooruLab kept, records no address, so it goes to
whatever address the profile says: keep the profile somewhere only you can change, or store
the key with `auth set` instead.

From then on the database records which site it is, and every search, save and collection
on it uses the site's words.

## What a profile says {#what}

- **Its words:** its name in BooruLab, its ratings and tag categories, and which categories
  give names such as `{artist}` for file names and tag files.
- **Its exports**, if it has any: for each file, which column holds each of BooruLab's
  columns, and how its text is read.
- **Its API**, if it has one: where each column is in its answers, how pages continue, how
  its search writes a tag or a rating, how many tags a search takes, and how fast it may
  be asked.
- **Its files:** how a file's address is made from a post, its thumbnails, and each post's
  page on the site.

A column a profile doesn't name is left blank, and every search still works. A filter on a
blank column keeps the post, since an unknown value is no reason to leave it out.
[Site profiles](../reference/site-profiles.md) lists every field, and
`boorulab schema --of site` prints the whole format.

## Sites that can't be added {#cannot-add}

A profile describes a site laid out as a booru: every post is one file, with an id and a
hash of that file, and the site publishes exports or has an API that lists posts as JSON.

A site whose post is a set of files, such as a gallery or a comic with its pages, can't be
added, because neither a profile nor a site module has a way to describe it. For such a site, use the
site itself.

Other kinds can't be described by a profile alone. They need
[a site module with a function that asks the site](../reference/site-modules.md#asked-another-way):

- a site whose posts can only be listed by reading its web pages or a feed, as it has no
  exports and no API that searches;
- a site whose API has to be sent a request body, where a booru's takes an address with
  parameters;
- a site that gives each file's address on request, or whose addresses stop working after
  a while ([A file's address that has to be asked for](../reference/site-modules.md#file-address));
- a site that publishes no hash of its files, or no id that is a number
  ([A site with no hash](../reference/site-modules.md#no-hash)).

## Change a built-in site {#change-a-built-in}

A profile in the sites folder with a built-in site's name replaces that site. This helps
when a site renames a column of its exports. A build then stops, and names the column it
misses and those in the file that BooruLab doesn't know. If the column is one a database can
lack, such as e621's `fav_count`, the build goes on instead, leaves it blank and says so.

1. See whether a newer BooruLab knows the new name: `boorulab update`.
2. If not, save the site's profile in the sites folder. The command prints where it is:

    ```bash
    boorulab site e621 --save
    ```

3. Open the file and add the new name after the old one, in the `sources` of the column, or
   of `drop_rows` if the message names that. For an `is_deleted` that became `deleted`:

    ```json
    "drop_rows": {"sources": ["is_deleted", "deleted"], "values": ["t"], "kept": ["f"]}
    ```

4. If the app is running, stop it and start it again, as it reads the sites folder when it
   starts. Closing its browser tab doesn't stop it: press Ctrl+C in its terminal, or close
   that window.
5. Build again. BooruLab reads whichever name the file has. If the last build went on
   without the column, add `--force`. In the app, right-click the database in **Sources**
   and choose **Rebuild everything…**.
6. If the build stops again because the column has values the profile doesn't know, add them
   to `values` when they mark a deleted post, or else to `kept`.

Delete the file once a newer BooruLab builds without it: while it is there, what an update
changes about that site doesn't reach you.

## Read more of a site's exports {#extra-tables}

A site's exports can hold tables BooruLab doesn't use itself, such as e621's tag
implications and wiki pages. A profile declares one under `exports.extra`, with its
columns, and the build keeps it beside the database's own tables for an extension to read.
[Writing an extension](../extending.md#reading-more-of-a-sites-exports) says how an
extension declares and reads one.

A table can also be read from the posts a fetch brings, with a row for each post kept. It
holds what a post has but no column holds, such as a title, an author or the site's own name
for the post. Its `posts` part gives each column's place in a post as the API answers it:

```python
from boorulab.sites.tables import register_extra_table

register_extra_table(
    "mybooru",
    "post_info",
    {
        "columns": {
            "id": {"sources": ["id"], "type": "int"},
            "title": {"sources": ["title"]},
            "author": {"sources": ["author"]},
        },
        "posts": {"id": "id", "title": "title", "author": "user.name"},
    },
)
```

`ws.table("post_info")` reads it back. Bringing the database up to date adds the new
posts' rows, and `--no-extra` leaves the table out. A live search keeps no such table.

## A site that needs code {#site-module}

When a profile can't describe the site, a Python module can:
[Site modules](../reference/site-modules.md) says when one is needed and how to write it.
A module runs code, so use only one you wrote or trust.

## Share a site {#share}

A profile is one JSON file. Send it, and the other person puts it in their sites folder.
It holds no key and no account, so each person gives their own with `boorulab auth set`.
