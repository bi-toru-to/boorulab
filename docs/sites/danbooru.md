---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Danbooru

[danbooru.donmai.us](https://danbooru.donmai.us). It publishes no exports, so BooruLab
reaches it through its API, either as a live search in the app or by fetching posts' tags
and details into a database. Its name in BooruLab is `danbooru`.

## Account {#account}

An account is optional. Without one, Danbooru takes two tags in one search and refuses a
third, and a rating doesn't count as a tag. With one, your account's own limit applies, which BooruLab
reads from your profile.

A search with more tags than that still works: BooruLab asks the site for what fits and
checks the rest of the search on each page it gets back, so it may need more pages for the
same posts.

To use an account, make a key under My Account > API Key > Add, then give BooruLab your user
name and the key ([Accounts and API keys](index.md#accounts)). Requests then name your user
id, as Danbooru asks of programs.

## Its API {#api}

- 200 posts a page, newest first, or oldest first with `--oldest`.
- Pages continue from the last post's id, so posts added during a fetch don't shift them.
- One request a second. Danbooru allows short bursts, but asks for about one a second over
  time.
- A post's tags come grouped by category. Tag counts, and with `--aliases` the tag aliases
  pointing at the posts' tags, are looked up after the posts.
- A search's total comes from the site's own count.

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

A tag file lists them in the order artist, copyright, character, general, meta. File names
and tag files can use `{artist}`, `{character}` and `{copyright}` (the one used on the fewest
posts site-wide) and `{artists}`, `{characters}` and `{copyrights}` (all of them).
`{artist}` and `{artists}` skip `unknown_artist`.

## Files {#files}

- Originals come from `cdn.donmai.us`, each checked against its md5.
- Large images also have a sample, a smaller `.jpg`. A smaller image has none, so saving
  its sample reports it missing.
- Every post has a 360-pixel `.jpg` thumbnail, except Flash.
- An animated post made of frames comes as a `.zip` of media type "other", which can be
  saved but not shown.
- Each post links to its page, `https://danbooru.donmai.us/posts/<id>`.

Danbooru gives no pools to BooruLab.

## Build a database of it {#database}

In the app, open **Sources** and **Fetch from a site**. In a terminal:

```bash
boorulab api fetch --site danbooru --require "forest, river" --limit 2000 --root danbooru_forest
```

Later, **Update…** on the database's card in **Sources**, or
`boorulab db update --root danbooru_forest`, runs the same search again and adds the tags
and details of the newer posts it finds.
[Build a database](build-a-database.md#from-an-api) says more.
