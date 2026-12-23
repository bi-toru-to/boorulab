---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Gelbooru

[gelbooru.com](https://gelbooru.com). It publishes no exports, so BooruLab reaches it
through its API, either as a live search in the app or by fetching posts' tags and details
into a database. Its name in BooruLab is `gelbooru`.

## Account {#account}

Gelbooru's API answers only requests made with an account, so BooruLab needs your user id
and an API key before it can search it. Both are under My Account > Options > API Access
Credentials. Give them to BooruLab in **Sources > Sites and accounts**, or with
`boorulab auth set gelbooru`, which asks for the user id first
([Accounts and API keys](index.md#accounts)).

Gelbooru takes the key only in the address of each request. BooruLab sends it only over
HTTPS, only to gelbooru.com, and takes it out of every message and log it writes.

## Its API {#api}

- At most 100 posts a page, whatever is asked for, newest first, or oldest first with
  `--oldest`.
- Gelbooru stops numbered pages at 20,000 posts, so BooruLab continues each page from the
  last post's id instead, and has no such limit.
- One request a second.
- A post's tags come without categories. BooruLab looks them up by name after the posts.
- A search's total comes from the site's own count.
- Its search takes no dates, so BooruLab checks a date in a search on each page it gets
  back.

## What its posts lack {#lacks}

- **No file size**, so a search by file size finds nothing to compare.
- **No pools and no tag aliases.**

## Ratings {#ratings}

| Code | Name |
|---|---|
| `g` | general |
| `s` | sensitive |
| `q` | questionable |
| `e` | explicit |

`rating:safe`, e621's word for general, reads as `rating:general` here.

## Tag categories {#categories}

| Number | Category |
|---|---|
| 0 | general |
| 1 | artist |
| 3 | copyright |
| 4 | character |
| 5 | meta |
| 6 | deprecated |

Deprecated holds retired tag names, kept with their counts. A tag file lists the categories
in the order artist, copyright, character, general, meta. File names and tag files can use
`{artist}`, `{character}` and `{copyright}` (the one used on the fewest posts site-wide)
and `{artists}`, `{characters}` and `{copyrights}` (all of them).

## Files {#files}

Gelbooru's file server answers only requests that come from gelbooru.com, and a picture
shown on any other page gets a web page in its place. So:

- Saving works as for any site: BooruLab's downloads say they come from gelbooru.com, and
  each original is checked against its md5.
- The app fetches the thumbnails itself and shows them from your computer.
- An enlarged post shows its thumbnail, not the full picture. To see the full picture, open
  the post on the site.
- Each post links to its page, `https://gelbooru.com/index.php?page=post&s=view&id=<id>`.

## Build a database of it {#database}

Give BooruLab your account first, then in the app open **Sources** and **Fetch from a
site**. In a terminal:

```bash
boorulab auth set gelbooru
boorulab api fetch --site gelbooru --require "forest, river" --limit 2000 --root gelbooru_forest
```

Later, **Update…** on the database's card in **Sources**, or
`boorulab db update --root gelbooru_forest`, runs the same search again and adds the tags
and details of the newer posts it finds.
[Build a database](build-a-database.md#from-an-api) says more.
