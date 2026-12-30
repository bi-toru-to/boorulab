---
type: reference
version: 0.1.1
owner: bi-toru-to
---

# Site modules

What a site module can do that a [site profile](../sites/add-a-site.md) can't: the four
hooks, what each is given and what it returns. For writing the profile itself, see
[Add a site](../sites/add-a-site.md).

A few things can't be said as data: posts that need changing after they are read, a file
address no template can write, or a site that has to be asked another way. For those a
site is a Python module that registers it, and four hooks take Python functions:
[`transform_posts`](#transform-posts), [`url_expr`](#url-expr),
[`api_request`](#asked-another-way) and [`file_address`](#file-address).
[`recipes/site_variant.py`](https://github.com/bi-toru-to/boorulab/blob/main/recipes/site_variant.py)
registers sites from Python, and
[`boorulab/sites/e621.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/e621.py)
is the built-in e621. Neither needs a hook: each sample below gives one to such a `Site`,
its other fields left out (`...`).

A module goes in the sites folder as a `.py` file, or is named with `--site-module` on a
command, or in `BOORULAB_SITE_MODULES` for every command. Unlike a profile, a module runs
code: use only one you wrote or trust. `boorulab --no-extensions` doesn't stop it. To run
without it, move its file out of the sites folder, or stop naming it. A site with hooks
can't be saved as JSON.

## Posts that need changing after they are read {#transform-posts}

`transform_posts` is a function BooruLab calls on each batch of posts as a database is
built, after the profile's columns are read and before the tags are matched with the
site's tag list. It is given a polars `DataFrame` and returns one:

```python
import polars as pl

from boorulab.sites import Site, register_site


def tidy(posts: pl.DataFrame) -> pl.DataFrame:
    """mybooru writes some md5s and tags in capitals; its tag list has them in lower case."""
    return posts.with_columns(
        pl.col("md5").str.to_lowercase(),
        pl.col("_tag_names").list.eval(pl.element().str.to_lowercase()),
    )


register_site(Site(name="mybooru", transform_posts=tidy, ...))
```

- The frame holds the posts' columns as the database keeps them, already typed (`id`,
  `md5`, `rating`, `score`, `file_ext` and the rest), their `media_type`, and their tags as
  a list of names, `_tag_names`. A name the site's tag list lacks is left out of the post
  and counted, as any is.
- Return the same columns. Change their values, or leave rows out.
- It runs on every build and every addition to a database, from the site's exports or from
  a BooruLab export (`db export`), so it may be given posts it has changed before. Write it
  so that running it twice gives what running it once gives.
- The posts of a live search aren't built into a database, and don't pass through it.

## A file address no template can write {#url-expr}

A profile's `cdn` builds each file's address from a template over the post's columns.
`url_expr` is a function that builds it instead, for a layout a template can't say. It is
given three keywords and returns a polars expression for every post's address at once:

```python
import polars as pl

from boorulab.sites import Site, register_site


def files(*, base_url, variant, has_media):
    """mybooru keeps a thousand posts to a folder: post 1234's original is /original/1/."""
    folder = (pl.col("id") // 1000).cast(pl.String)
    ext = pl.col("file_ext") if variant == "original" else pl.lit("jpg")
    return pl.concat_str(
        pl.lit(f"{base_url}/{variant}/"), folder, pl.lit("/"), pl.col("md5"), pl.lit("."), ext
    )


register_site(Site(name="mybooru", url_expr=files, ...))
```

- `base_url` is the `cdn`'s address, or the host a save was told to use instead
  (`--base-url`). `variant` is `"original"`, or the name of another of the `cdn`'s
  variants, such as its thumbnail.
- The expression can count on `id`, `md5` and `file_ext`, which a save needs anyway. The
  posts' other columns are there when the posts at hand have them. `has_media` says whether
  they have their `media_type` (`image`, `video`, `flash` and so on). When it is `False`,
  go by `file_ext`.
- A null is a post with no such file, and a save says so for that post.
- It asks the site nothing, and is called once for all the posts at hand. For an address
  that has to be asked for, see [`file_address`](#file-address).
- It gives only the address. The variant must still be one the `cdn` names, and the file is
  saved with the extension the `cdn` gives that variant (`ext`).

## A site that is asked another way {#asked-another-way}

`api_request` is a function that makes one request of the site's API in place of
BooruLab's own. It is given the client, the endpoint and the request's parameters. It asks
the site through `client.request` and returns what the API's JSON would have been. The
profile's `items` and `columns` read that answer as they read any other, and paging, the
search's filters and the build go on as for any site.

This one reads a page of a site's list for its posts' numbers, then asks for those posts
with a request body:

```python
import re

from boorulab.sites import Site, register_site

POST_LINK = re.compile(r"/view/(\d+)")


async def ask(client, endpoint, params):
    page = await client.request("/list", params, text=True)
    ids = [int(found) for found in POST_LINK.findall(page)]
    if not ids:
        return {"posts": []}
    return await client.request(endpoint.path, method="POST", body={"ids": ids})


register_site(Site(name="mybooru", api_request=ask, ...))
```

- `params` holds what the profile's paging and search would have sent: the search, the
  page's size and where to continue from, under the names the profile gives them.
- `client.request` asks no faster than the profile's `rate`, waits when the site says it
  is busy, and can be stopped. With `text=True` it returns the answer as text, read in
  the character set the answer or the page names. `method="POST"` with `body` sends JSON.
- Every request counts towards a fetch's limit (`--max-requests`): a page that takes two
  requests reaches it in half as many pages.
- A whole `https://` address asks another host, for a site whose pages and API are apart.
  The login and key go to the API's own host only.
- For an API that takes a token, ask for it with `form={...}`, which sends a form's fields,
  and send it with `headers={"Authorization": ...}`. That header goes in place of the login
  and key. `client.keep_secret(token)` keeps the token out of messages, as the key is.
- A fetch continues from the lowest post number it has seen. A site that pages another
  way, by an offset or by a text of its own, says so in its profile:
  `"paging": {"kind": "cursor", "param": "offset", "next": "next_offset", "more": "has_more"}`.
  `next` is where an answer says the next page starts, `more` its flag for more, and `param`
  the name it is sent back under. The function's answer carries both, as the API's would.
  Such a site is read in the order it lists: it has no oldest first, and bringing a
  database up to date reads the whole search. A live search of it shows its posts in that
  order, so an `order:` needs a database, and a post opens from a search's results, not by
  its number. A lookup's `paging` can be a cursor in the same way.
- The site still has its `api` part: its address, its rate, its paging and where each
  column is.

- `await client.once("token", ask_for_it)` asks for something once however many
  requests wait on it. Several files are saved at a time, and each would otherwise ask
  for a token of its own.

Ask a site only in the ways its rules allow. Some sites forbid a program from reading
their pages.

## A file's address that has to be asked for {#file-address}

A profile builds a file's address from the post's columns (`cdn`). Some sites give the
address only on request, or give one that stops working after a while, so it can't be
kept in the database. `file_address` is a function BooruLab calls for each post as its
file is about to be saved:

```python
async def where(client, ask):
    answer = await client.request(f"/posts/{ask.post['id']}/file")
    return answer["src"]


register_site(Site(name="mybooru", file_address=where, ...))
```

- `ask.post` holds the post's columns. `ask.variant` is `"original"`, or the name of
  another of the site's variants, such as its thumbnail.
- `ask.table("post_info")` reads one of the database's
  [extra tables](../sites/add-a-site.md#extra-tables), for a site that asks for a file by a name no column
  holds. It is `None` for the posts of a live search, which have no database.
- The function asks through the same `client` as `api_request`, at the profile's `rate`,
  so files of such a site are saved about as fast as its API may be asked. A file already
  saved costs no request.
- Returning `None` leaves the address the profile's `cdn` builds, or `url_expr` if the
  site has one. An error is that post's failure, and the save goes on.
- The address must be a web address. The profile's `cdn.headers` go only to the `cdn`'s
  own host.
- The app shows a picture straight from a site's address unless the profile says
  `"embedding": "never"` under `cdn`. Say so for such a site: the app then saves each
  thumbnail first, through this function.

## A site with no hash {#no-hash}

BooruLab names a post's saved thumbnail by its `md5`, checks a saved file against it, and
matches the same picture across sites by it. A profile must map `id`, `md5` and `score`.
For a site that lacks one, the `api_request` function makes it up in its answer:

- no hash: any 32 hexadecimal digits that differ for each post, such as the md5 of the
  site's own name for the post. Set `"verify_size": false` on the `cdn`'s variants, and no
  saved file is checked against it or against the size. The post never matches the same
  picture on another site.
- no number for an id: a number the site shows elsewhere, such as the one in the post's
  page address. Keep the site's own id in an [extra table](../sites/add-a-site.md#extra-tables).
- no score: a count the site has, such as favourites.
