---
type: explanation
version: 0.1.1
owner: bi-toru-to
---

# The built-in sites

Four boorus are built in: Danbooru, Safebooru, e621 and Gelbooru. This part of the docs
says what each one offers, how BooruLab reaches it, how to build a database of it, and how
to add a booru that isn't built in. For the features that work with sites, such as searching
several at once, see [Sites and databases](../features/sites.md).

- [Danbooru](danbooru.md), [Safebooru](safebooru.md), [e621](e621.md) and
  [Gelbooru](gelbooru.md): one page each.
- [Build a database](build-a-database.md): from a site's exports, through its API, or from
  another BooruLab export.
- [Add a site](add-a-site.md): a booru that isn't built in, or a built-in one changed.
- [Reading a database with other tools](database-files.md): its files and columns.

## Three ways to reach a site {#routes}

- **A database built from the site's exports.** Some sites publish their whole catalogue's
  data as files: every post's tags and details, and no images or videos. BooruLab
  downloads them when you ask, where the site lists them, and builds them into a database
  on your disk, which answers any search in seconds, offline, with no limit on tags or
  pages. Of the built-in sites, only e621 publishes exports.
- **A database fetched through the site's API.** For a site without exports, BooruLab asks
  the site's API for a search's posts, page by page, and keeps them as a database. It is
  searched offline like one built from exports, but it holds only the posts fetched.
- **A live search.** In the app, a site marked "live" in the database picker is searched
  through its API as you browse, a page at a time, and nothing is kept. It is the quickest
  way to try a site, but the site's own limits apply. **Keep these…** keeps what it found
  as a database.

A database, however it is made, holds each post's tags and details, not its image or
video, which are downloaded only when you save posts. [Build a database](build-a-database.md)
gives the steps for each, and says [what a database holds](build-a-database.md#what-it-holds).

## The sites side by side {#compare}

| | Danbooru | Safebooru | e621 | Gelbooru |
|---|---|---|---|---|
| Its name in BooruLab | `danbooru` | `safebooru` | `e621` | `gelbooru` |
| Exports | none | none | yes: listed, so BooruLab can download them | none |
| Account | optional | none: no key is taken | optional | required |
| Posts per API page | 200 | 1,000 | 320 | 100 |
| Tags in one API search | 2, or your account's limit | no limit known | 40 | no limit known |
| Ratings | general, sensitive, questionable, explicit | general, safe, questionable | safe, questionable, explicit | general, sensitive, questionable, explicit |
| Tag categories | 5 | none: every tag is general | 9 | 6 |
| Pools | no | no | yes | no |
| Tag aliases | yes | no | yes | no |
| An enlarged post in the app | the full picture | the full picture | the full picture | its thumbnail only |

A database holds what its site gives: a site with no pools gives none to search, and a
search step that needs a column the site lacks, such as a score, finds no value there.
`boorulab sites` lists the sites BooruLab knows, and `boorulab site NAME` shows one's
ratings, tag categories, the names it offers for file names and tag files, and the columns
of its exports.

## Accounts and API keys {#accounts}

An account's API key lets BooruLab ask a site as you. Make one on the site:

| Site | Where to make a key | The login BooruLab asks for |
|---|---|---|
| Danbooru | My Account > API Key > Add | your user name |
| Safebooru | no key: it answers anyone | |
| e621 | Account > My profile > Manage API Access, then generate a key | your user name |
| Gelbooru | My Account > Options > API Access Credentials | your user id, shown on the same page |

--8<-- "README.md:key-warning"

Then give it to BooruLab once, in the app under **Sources > Sites and accounts** or by
running `boorulab auth set danbooru` (or the site's name). The command asks for the login
and then the key at a hidden prompt. `boorulab auth test danbooru` makes one request to check it works, and
says "the site accepted" the key when it does. If it didn't work:

- **"Danbooru refused the login and API key (401)"**: the login or the key was mistyped,
  or the key was deleted on the site. Copy both again from the page in the table above and
  run `boorulab auth set danbooru` again.
- **"no credentials for Danbooru are stored"**: `auth set` wasn't run for this site, or
  ran under another name. `boorulab auth show danbooru` says what is stored.
- **"the key for danbooru was stored for … it is not sent there"**: a site file in the
  sites folder moved Danbooru's API to another address. Remove that file, or, if the new
  address is meant, run `boorulab auth set danbooru` again. `auth show` and the app's
  **Sources** say this too, beside the key.

The key is kept in your system keychain or, where there is none, in `credentials.toml` in
the config folder. `BOORULAB_DANBOORU_LOGIN` and `BOORULAB_DANBOORU_API_KEY` in the
environment (with the site's name in capitals) are read before either. A key is never kept in a workspace,
a collection, a log or a command line, and never printed. It's sent only to the API address
it was stored for, so a site file that moves Danbooru's API elsewhere isn't sent your key:
`auth set` names the address before it asks for the key. With a key, BooruLab's requests
name your account where the site asks programs to: your user id on Danbooru, your user name
on e621.

## How BooruLab asks a site {#politeness}

- One request at a time, at most one a second, as each built-in site asks of programs.
  `--rate` can make it slower, never faster.
- When a site answers "too many requests" or "busy" and says how long to wait, BooruLab
  sends it nothing until then (a day at most). It waits up to 2 minutes in a save, 5 minutes
  in a fetch of posts or export files, and 30 seconds in the app's live search. If the site
  wants longer, it stops at once and says when to try again.
- When a site calls a single file of a save busy for more than those 2 minutes, only that
  file is left out. The save stops when this happens to several files in a row.
- When a site's file server answers a save with "too many requests", every transfer rests,
  for longer each time, then fewer run at once. A save that has been refused for 2 minutes
  stops asking.
- After a save that stopped, the next save into the folder fetches the rest. A collection's
  file can change the 2 minutes ([`max_retry_after`](../reference/settings.md#downloading)).
- Every request names BooruLab, in the way each site asks.
- One fetch stops after 200 pages unless `--max-requests` allows more, so a broad search
  can't run on for hours by accident.
- Every file saved is checked against the md5 the site publishes for it.
- BooruLab only reads, and only what your account may see. It never uploads, votes or gets
  around a login or a limit ([What BooruLab doesn't do](../features/not-included.md#no-site-limits)).

## One search on any site {#same-words}

Every database has the same columns, whichever site it came from, so a search, a saved
search or a collection written for one site runs on another. What differs is the site's own
words:

- **Ratings** are matched by meaning. e621's safe is what Danbooru and Gelbooru call
  general, so `rating:general` finds e621's safe posts, and `rating:safe` finds Danbooru's
  and Gelbooru's general ones. Each site's page lists its ratings.
- **Tags** are the site's own: the same subject can have a different name on each site. A
  site's tag aliases apply to its own searches, where it has them.
- **Tag categories** differ: e621 has species and lore, Danbooru and Gelbooru have
  neither, and Safebooru gives none at all. A file name or tag file that uses one, such as
  `{species}`, is empty on a site without it.

[Search several sites at once](../how-to/search-several-sites.md) shows how a search is
asked of each site in its own words.
