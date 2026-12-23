---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Safebooru

[safebooru.org](https://safebooru.org) is a safe-for-work booru. It publishes no exports, so
BooruLab reaches it through its API, either as a live search in the app or by fetching
posts' tags and details into a database. Its name in BooruLab is `safebooru`.

It answers anyone, with no account and no key, so it's the quickest site to try BooruLab
with. In the app, **Search Safebooru now** on the Sources screen searches it at once.

## Its API {#api}

- Up to 1,000 posts a page, newest first, or oldest first with `--oldest`.
- Pages continue with a post id in the search, so posts added during a fetch don't shift
  them.
- One request a second.
- A search's total comes from the site's own count.
- No account, so nothing to give in **Sources** or `boorulab auth`.

Safebooru runs the same software as Gelbooru, and its search takes the same words.

## What its posts lack {#lacks}

Safebooru gives less about each post than the other built-in sites:

- **No tag categories.** Its tag lookup answers one name per request, which at one request
  a second is too slow to look up a page's tags, so every tag is general. A tag file lists them all, and
  file names have no `{artist}` or `{character}` to use.
- **No upload time.** Searches by date find nothing to compare.
- **No score**, so steps that sort or cut by score have nothing to go on.
- **No pools and no tag aliases.**

Its posts have their tags, rating, width and height, md5, source, parent and status.

## Ratings {#ratings}

| Code | Name |
|---|---|
| `g` | general |
| `s` | safe |
| `q` | questionable |

Here `safe` is a rating of its own, beside general, so `rating:safe` isn't read as general
as it is on Danbooru and Gelbooru.

## Files {#files}

- A file's name on Safebooru is not its md5, so BooruLab keeps its path with the post.
  Saved originals are still checked against the md5 the site gives.
- Every post has a `.jpg` thumbnail. Files are shown in the app from the site itself.
- Each post links to its page, `https://safebooru.org/index.php?page=post&s=view&id=<id>`.

## Build a database of it {#database}

In the app, open **Sources** and **Fetch from a site**. In a terminal:

```bash
boorulab api fetch --site safebooru --require "forest, river" --limit 500 --root safebooru_workspace
```

Later, **Update…** on the database's card in **Sources**, or
`boorulab db update --root safebooru_workspace`, runs the same search again and adds the
tags and details of the newer posts it finds.
[Build a database](build-a-database.md#from-an-api) says more.
