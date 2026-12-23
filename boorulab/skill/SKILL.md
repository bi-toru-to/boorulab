---
name: boorulab
description: Search, count, describe and save imageboard (booru) posts (Danbooru, Safebooru, e621, Gelbooru and any board the user added) with the boorulab command, from local databases holding a site's whole catalogue or from a site's API. Use when asked how many posts match some tags, which tags go together, what a tag is called, to find or describe posts, check a prompt's tags against a site, compare sites, or save posts into a folder.
---

# BooruLab from a shell

`boorulab tool <name> key=value ...` answers in JSON, and `boorulab tools` lists every tool
with its arguments. Quote a pair that holds spaces, whole:
`boorulab tool count_posts "search=forest -night rating:safe"`. A list is
comma-separated (`dbs=danbooru,e621`); one JSON object also works as the arguments.

## Answering

1. `boorulab tool sources`: the databases (name, site, posts) and the live sources
   (`live:<site>`, the site's API). Without `db=`, the first database is used.
2. `boorulab tool search_syntax db=<name>` before searching a site you have not yet:
   its rating words, tag categories, metatags, `order:` values and aliases. Ratings are
   each site's own: Danbooru says `general`, e621 `safe`.
3. Then the tool for the question:

| Question | Tool |
|---|---|
| How many? What did each filter remove? | `count_posts` (`explain=true`) |
| Show me posts | `find_posts` (`limit=`, `offset=`, `tags=true`), `get_post id=` |
| Most common tags in a search | `top_tags` (`category=artist`) |
| Tags that go with something | `related_tags` |
| Ratings, media, years, size of a search | `describe_posts` |
| Is this a tag? Its old names | `find_tags text=` |
| Check a prompt's tags | `check_prompt "text=..."` |
| One search on several sites | `compare_databases dbs=danbooru,e621` |
| The user's collections | `collections`, `plan_collection name=` |

A search term that cannot be read is refused with suggestions: correct it, never drop
it, which would widen the search. An answer's `notes` say how terms were read.

Databases answer from the whole catalogue, offline and at once, so prefer them. A live
source asks the site a page at a time: for a site without a database, or the newest posts.

## Saving: only when the user asks

1. `plan_save` with the search and `folder=` (also `names=`, `subfolders=`,
   `tag_files=true`, `resize_to=`, `image_format=`). Nothing is downloaded: it answers with
   the posts, their size, the folder and a `confirmation`. The folder is relative to the
   database's, or one the user names with `--save-root DIR`. To save only some, end the
   search with `limit:N`: the N newest, as `find_posts` lists them, or the first N of its
   order (`order:score limit:10`, the ten best).
2. Show the user the plan (posts, size, folder) and wait for their go-ahead: a yes to
   this plan. If they change the search or the folder, plan again.
3. `boorulab tool save_posts --allow-save` with the same arguments and
   `confirmation=<the plan's>`. It runs until done and prints what it saved. If it is stopped
   part way, the same command goes on from there. A changed search or folder needs a new plan.

A collection: `plan_collection`, the user's go-ahead, then `run_collection` with its
confirmation.

## Never

- Save or run a collection without the user's agreement to its plan.
- Print, pass or ask for API keys: the user sets them with `boorulab auth set` or in the app.
- Start `boorulab app` (the web app) unasked.

For more, see `boorulab --help`, and `boorulab query --help` for the command line's own
queries, explanations and exports.

Checked against BooruLab 0.1.0 by bi-toru-to.
