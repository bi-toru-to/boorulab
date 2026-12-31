---
type: reference
version: 0.1.2
owner: bi-toru-to
---

# Command line

Every `boorulab` command and its options. `boorulab COMMAND --help` says the same in the terminal. `-v`, `--debug` and `--log FILE` go anywhere in a command.

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## `boorulab`

What every command takes.

| Option | What it does |
|---|---|
| `-v`, `--verbose` | also say what BooruLab is doing |
| `--debug` | say everything, with the traceback of any error |
| `--log` `FILE` | keep the whole log in FILE |
| `--no-extensions` | run without loading any extension (those in the config folder's extensions, and installed ones); a site module still runs |

## `boorulab filters`

List the registered filters.

| Option | What it does |
|---|---|
| `--entity` `ENTITY` | post, pool, ... Default: `post`. |
| `--json` | machine-readable output |

## `boorulab attributes`

List what a post has, for filename and tag templates.

| Option | What it does |
|---|---|
| `--entity` `ENTITY` | the kind of row: post, pool, ... Default: `post`. |
| `--site` `NAME` | a registered site (default: the workspace's) |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |

## `boorulab schema`

Print the JSON Schema of a query, a collection's file or a site profile.

| Option | What it does |
|---|---|
| `--of` `OF` | what the schema is of (default: a query, of the --entity) |
| `--entity` `ENTITY` | the kind of row: post, pool, ... Default: `post`. |

## `boorulab app`

Open the local web app in your browser.

Starts BooruLab's web app on this computer only (127.0.0.1) and opens it in the browser. Ctrl+C stops it.

| Option | What it does |
|---|---|
| `--root` `ROOT` | a workspace directory to open (and remember) |
| `--db` `NAME=PATH` | a database to open, by name; repeat for several (the first is shown first). Databases opened before are remembered, and the Sources screen adds more |
| `--port` `PORT` | port (default 8621) |
| `--no-browser` | do not open the browser |
| `--no-extensions` | start without loading any extension (as boorulab --no-extensions) |
| `--allow-origin` `URL` | another page allowed to call the app, such as a ComfyUI server's http://127.0.0.1:8188 |
| `--idle-stop` `MINUTES` | stop after this many minutes with no call, no page open and no job running: for a server another program started |
| `--stop-with` `PID` | stop when that process ends: the program that started this server, such as ComfyUI |
| `--threads` `N` | cap the polars thread pool, which bounds the memory of each search (default 4 for the app; more threads are faster and use more memory) |

## `boorulab mcp`

Serve BooruLab's tools to a chat app over MCP (stdio).

Started by a chat app (Claude Desktop, an editor) as an MCP server: searches, counts, tags and posts from your databases and the sites. Read-only unless --allow-save; a save always needs its plan first.

| Option | What it does |
|---|---|
| `--root` `ROOT` | a workspace directory to open (and remember) |
| `--db` `NAME=PATH` | open a database by name, as the app does; the databases the app remembers are open anyway |
| `--no-extensions` | load no extensions (as boorulab --no-extensions) |
| `--allow-save` | let the tools save files: save_posts, run_collection, cancel_job (each save still needs its plan's confirmation) |
| `--save-root` `DIR` | a folder saves may go into besides the database's own (repeatable) |
| `--threads` `N` | cap the polars thread pool, which bounds the memory of each search (default 4, as for the app; more threads are faster and use more memory) |

## `boorulab tools`

List the tools for language models.

| Option | What it does |
|---|---|
| `--json` | with their JSON Schemas |

## `boorulab tool`

Run one tool for language models and print its JSON answer.

For agents with a shell: boorulab tool count_posts "search=forest rating:safe". Arguments are key=value pairs, or one JSON object. Saving needs --allow-save; a save runs until it is done.

| Option | What it does |
|---|---|
| `name` | the tool; 'boorulab tools' lists them |
| `arguments` | key=value pairs, or one JSON object |
| `--root` `ROOT` | a workspace directory to open (and remember) |
| `--db` `NAME=PATH` | open a database by name, as the app does; the databases the app remembers are open anyway |
| `--no-extensions` | load no extensions (as boorulab --no-extensions) |
| `--allow-save` | let the tools save files: save_posts, run_collection, cancel_job (each save still needs its plan's confirmation) |
| `--save-root` `DIR` | a folder saves may go into besides the database's own (repeatable) |

## `boorulab skill`

Print the skill that teaches agents BooruLab, or write it to a skills folder.

| Option | What it does |
|---|---|
| `--into` `DIR` | write <DIR>/boorulab/SKILL.md: ~/.claude/skills for Claude Code |

## `boorulab call`

Run any operation of the app's by name: JSON in, JSON out.

Runs one of the service's operations (the app's, and any an extension adds) and prints its JSON answer. Without a name, lists them. A job (a save, a build) is followed until it ends; Ctrl+C stops it. Every operation is open, writing ones included.

| Option | What it does |
|---|---|
| `operation` | the operation; leave it out to list them |
| `input` | its input, as one JSON object; '-' reads it from stdin |
| `--schema` | print the operation's input JSON Schema instead of running it |
| `--root` `ROOT` | a workspace directory to open (and remember) |
| `--db` `NAME=PATH` | open a database by name, as the app does; the databases the app remembers are open anyway |
| `--no-extensions` | load no extensions (as boorulab --no-extensions) |

## `boorulab sites`

List the imageboards the library knows.

| Option | What it does |
|---|---|
| `--json` | machine-readable output |
| `--site-module` `MODULE` | import a module (or .py file) that registers a site, before anything else; repeatable. BOORULAB_SITE_MODULES does the same for every command. Default: `[]`. |

## `boorulab site`

Show a site: its ratings, categories, attributes and columns.

Without a name, the site the workspace's database was built from, with the columns this database holds no values for.

| Option | What it does |
|---|---|
| `name` | a registered site (default: the workspace's) |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |
| `--save` | write the site's profile into the sites folder, as NAME.json, to change it there; a file already there is kept |
| `--site-module` `MODULE` | import a module (or .py file) that registers a site, before anything else; repeatable. BOORULAB_SITE_MODULES does the same for every command. Default: `[]`. |

## `boorulab auth`

Store, show and remove API keys.

API keys are kept in the system keychain when the keyring package is installed, else in a plain-text file in your configuration folder, never in a workspace, a profile or a command line. BOORULAB_<SITE>_LOGIN and BOORULAB_<SITE>_API_KEY in the environment take precedence over both.

## `boorulab auth set`

Store a login and key (the key at a hidden prompt).

| Option | What it does |
|---|---|
| `site` | the site: safebooru, danbooru, e621, gelbooru |
| `--login` `LOGIN` | the login (user name; Gelbooru: user id); asked for if left out |
| `--store` `STORE` | where: the keychain if available (auto), or the file; this site's key in the other one is removed. Default: `auto`. |

## `boorulab auth show`

Where each site's credentials are found (never the key itself).

| Option | What it does |
|---|---|
| `site` | one site; every site when not given |
| `--json` | machine-readable output |

## `boorulab auth clear`

Remove a site's stored credentials.

| Option | What it does |
|---|---|
| `site` | the site whose key to remove |

## `boorulab auth test`

Make one request to check the key works.

| Option | What it does |
|---|---|
| `site` | the site whose key to try |

## `boorulab api`

Fetch posts' tags and details through a site's API.

For a site with no bulk exports, or for posts newer than the last export. What is fetched is each post's tags and details as the site gives them now, never its image or video. Requests go one at a time, no faster than the site asks.

## `boorulab api fetch`

Run a search into a BooruLab export, and build a database from it.

The query flags are sent as the site's own search terms where it can take them, within its term limit, and checked on each page otherwise. Posts come newest first.

| Option | What it does |
|---|---|
| `--site` `SITE` | the site: safebooru, danbooru, e621, gelbooru |
| `--search` `TERMS` | search terms in the site's own syntax, sent as written |
| `--limit` `N` | stop after N posts |
| `--oldest` | start from the site's oldest posts rather than its newest, so --limit keeps the oldest |
| `--into` `DIR` | the export directory (default <root>/exports/<site>-api) |
| `--tag-counts` `TAG_COUNTS` | the site's own tag counts (a few extra requests), or counts within the fetched posts. Default: `site`. |
| `--aliases` | also fetch the tag aliases pointing at the posts' tags |
| `--no-pools` | do not look up the pools the posts belong to |
| `--no-extra` | do not look up the site's extra tables (tag implications, say) that its profile or an extension fetches with the posts |
| `--format` `FORMAT` | how the tables are written: parquet, or csv to open elsewhere. Default: `parquet`. |
| `--replace` | overwrite an earlier export in the same directory |
| `--no-build` | write the export only; build later with 'db build --from' |
| `--json` | machine-readable output |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--rate` `PER_SECOND` | requests a second; at most the site's own limit |
| `--max-requests` `N` | read at most this many pages of posts; a retry, or a request made to prepare the search, counts as a page (default: the site profile's number, 200 for the built-in sites) |
| `--anonymous` | send no credentials even if some are stored |
| `--plain` | line-per-event output instead of progress bars |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab api sync`

Run an API export's search again, add the tags and details of newer posts, and rebuild.

| Option | What it does |
|---|---|
| `--export` `DIR` | the export (default: the one the database was built from) |
| `--no-build` | fetch only; build the database later |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--rate` `PER_SECOND` | requests a second; at most the site's own limit |
| `--max-requests` `N` | read at most this many pages of posts; a retry, or a request made to prepare the search, counts as a page (default: the site profile's number, 200 for the built-in sites) |
| `--anonymous` | send no credentials even if some are stored |
| `--plain` | line-per-event output instead of progress bars |

## `boorulab api topup`

Add the tags and details of posts newer than a database built from the site's exports.

Fetches the tags and details of the posts newer than the newest one in the database (all of them, or what the query flags select) and adds them without a rebuild.

| Option | What it does |
|---|---|
| `--search` `TERMS` | only posts this booru search finds |
| `--into` `DIR` | where the fetched export is kept (default <root>/exports/) |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--rate` `PER_SECOND` | requests a second; at most the site's own limit |
| `--max-requests` `N` | read at most this many pages of posts; a retry, or a request made to prepare the search, counts as a page (default: the site profile's number, 200 for the built-in sites) |
| `--anonymous` | send no credentials even if some are stored |
| `--plain` | line-per-event output instead of progress bars |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab query`

Count, preview and explain a query without downloading anything.

Read-only: no image or video is downloaded, and nothing is written but the page --gallery asks for. This exists to try a query out before committing it to a recipe.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--count` | how many posts match (the default if nothing else is asked) |
| `--preview` `N` | show the first N matches |
| `--explain` | show what each filter step actually removes |
| `--sort-by` `SORT_BY` | score_desc, date_asc, random, ... |
| `--top-n` `TOP_N` | keep the first N after sorting |
| `--seed` `SEED` | makes --sort-by random repeatable |
| `--on-missing` `ON_MISSING` | what to do with posts whose value is unknown (default keep) |
| `--threads` `N` | cap the polars thread pool; the first scan of a session holds about 75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB, 60% slower) |
| `--json` | machine-readable output |
| `--gallery` `PATH` | write the first matches as an HTML page of thumbnails, each linked to its post's page |
| `--gallery-limit` `N` | posts per gallery, the first in order (default 200) |
| `--thumbnails` `THUMBNAILS` | 'local' (the default) fetches the thumbnails and stores them beside the gallery, so it opens from disk with no network; 'remote' links them to the site's CDN, for a page served over the web. Default: `local`. |
| `--prompts` `FILE` | write the first matches' tags as prompts, one per line: for batch generation from a file, or held-out test prompts |
| `--prompts-limit` `N` | prompts written at most (default 1000) |
| `--prompt-syntax` `PROMPT_SYNTAX` | the prompt syntax to escape for (default comfyui) |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab tags`

Search the tags, find related ones, export autocomplete and wildcard files.

## `boorulab tags search`

Tags containing some text, most used first.

| Option | What it does |
|---|---|
| `needle` | part of a tag's name |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--limit` `LIMIT` | how many tags to list. Default: `25`. |
| `--json` | machine-readable output |

## `boorulab tags related`

Tags that typically go with a selection.

The tags most characteristic of what the criteria select: common there, and much more common than across the site. 'boorulab tags related some_character' answers 'what goes with this character?'.

| Option | What it does |
|---|---|
| `tags` | required tags, added to any --require |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `-n` `N` | how many to list (default 30) |
| `--category` `NAME` | only these tag categories, by the site's names |
| `--min-posts` `MIN_POSTS` | leave out tags on fewer of the posts. Default: `3`. |
| `--min-share` `MIN_SHARE` | leave out tags on fewer than this share of the selection. Default: `0.02`. |
| `--sample` `SAMPLE` | posts counted at most (default 20,000) |
| `--json` | machine-readable output |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab tags export`

Files other tools read.

## `boorulab tags export autocomplete`

The tags as a name,category,count,aliases CSV.

For the ComfyUI custom-scripts autocompleter (save as custom_nodes/comfyui-custom-scripts/user/autocomplete.txt) and the A1111/Forge tag-autocomplete extension.

| Option | What it does |
|---|---|
| `target` | the file to write |
| `--min-count` `MIN_COUNT` | leave out tags on fewer posts (default 20) |
| `--category` `NAME` | only tags of these categories |
| `--spaces` | write 'blue sky' rather than 'blue_sky' |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |

## `boorulab tags export wildcards`

One <category>.txt per category, one tag per line.

From the whole vocabulary or, given any filter flags, from the posts those select (counted on a sample).

| Option | What it does |
|---|---|
| `target` | the folder to write a file per category into |
| `--category` `NAME` | the categories to write a file for |
| `--min-count` `MIN_COUNT` | leave out tags on fewer posts. Default: `1`. |
| `--limit` `LIMIT` | tags per file at most |
| `--sample` `SAMPLE` | posts read to rank the tags. Default: `20000`. |
| `--syntax` `SYNTAX` | the prompt syntax to escape for (default comfyui) |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |

## `boorulab prompt`

Check a prompt against the site's tags; a post as a prompt.

## `boorulab prompt check`

Each term: known or not, how common, the closest real tags.

Reads the prompt as its tool does, with its (tag:1.2) weights and \( escapes, and checks every term against the site's tags. Exits 1 when a tag is unknown, rare or repeated. TEXT '-' reads standard input.

| Option | What it does |
|---|---|
| `text` | the prompt, as written |
| `--rare-below` `RARE_BELOW` | flag tags on fewer posts than this (default 100) |
| `--fix` | in the cleaned prompt, replace unknown tags with the closest |
| `--syntax` `SYNTAX` | the prompt syntax to escape for (default comfyui) |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |

## `boorulab prompt post`

Posts' tags as prompts, by id.

| Option | What it does |
|---|---|
| `ids` | post ids |
| `--syntax` `SYNTAX` | the prompt syntax to escape for (default comfyui) |
| `--root` `ROOT` | workspace directory. Default: `.`. |

## `boorulab prompt syntaxes`

The prompt syntaxes known.

| Option | What it does |
|---|---|
| `--json` | machine-readable output |

## `boorulab get`

Query and download matching posts.

Downloads post files from the static CDN. Use 'query' first to check a selection, or --dry-run here to see exactly what would be fetched.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--out`, `-o` `DIR` | where the files go |
| `--dry-run` | print the URLs and destinations, download nothing |
| `--show` `N` | how many rows --dry-run prints. Default: `10`. |
| `--report` `FILE` | write the per-post outcome to a parquet file |
| `--sort-by` `SORT_BY` | score_desc, date_asc, random, ... |
| `--top-n` `TOP_N` | download only the first N after sorting |
| `--seed` `SEED` | makes --sort-by random repeatable |
| `--on-missing` `ON_MISSING` | what to do with posts whose value is unknown (default keep) |
| `--concurrency` `N` | ceiling on simultaneous transfers (default 32); reduced automatically while the server pushes back |
| `--splits` `N` | range connections to open within one large file, aria2's -x (default 8; 1 disables) |
| `--fixed-concurrency` | never reduce concurrency in response to 429/503 |
| `--retries` `N` | tries per file after the first. Default: `4`. |
| `--base-url` `BASE_URL` | static file host, without a trailing slash (default: the site's own; e621's is https://static1.e621.net/data) |
| `--variant` `VARIANT` | which of the site's files: 'original', or on e621 'sample', the CDN's smaller preview, where one exists. Default: `original`. |
| `--filename` `TEMPLATE` | e.g. '{artist\|slug}/{id:07d}_{score}' (default '{id}'); the extension is appended automatically |
| `--subdir` `TEMPLATE` | a subdirectory template, e.g. '{ext}' or '{rating}/{year}' |
| `--on-collision` `ON_COLLISION` | when two posts render to the same name (default suffix) |
| `--filename-from` `FILENAME_FROM` | shorthand for --filename '{id}'/'{md5}' |
| `--subdir-by` `SUBDIR_BY` | shorthand for --subdir '{file_ext}' / '{media}' |
| `--overwrite` | re-download files already present |
| `--no-verify-size` | accept a file whose length differs from the database |
| `--no-verify-md5` | keep an original whose md5 differs from the site's |
| `--no-space-check` | start even when the folder's disk looks too full |
| `--max-speed` `BYTES` | bytes per second at most, across every transfer (default: no limit) |
| `--no-alt-sources` | do not fall back to the links in a post's source column |
| `--plain` | line-per-event output instead of progress bars |
| `--tag-files` | write a tag sidecar beside each file after downloading; a profile's tag_files options say more |
| `--tag-counts` `DIR` | write tags.csv and per-category counts here (implies --tag-files) |
| `--threads` `N` | cap the polars thread pool; the first scan of a session holds about 75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB, 60% slower) |
| `--json` | machine-readable output |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab resize`

Resize and convert downloaded images, keeping alpha, depth and profiles.

Downscales images whose shorter side exceeds --max-short-side and/or converts them with --ext. Files that need neither are copied byte for byte (or left alone in place). Video and flash are passed over. Tag sidecars (.txt) follow their images.

| Option | What it does |
|---|---|
| `source` | directory of downloaded files (walked recursively) |
| `--out` `DIR` | where outputs go, mirroring the source layout (default: in place) |
| `--max-short-side` `N` | downscale so the shorter side is at most N pixels |
| `--ext` `EXT` | output format (default: keep each file's own) |
| `--quality` `Q` | for jpg and lossy webp (default 90) |
| `--webp-lossless` | encode webp losslessly |
| `--no-linear-light` | resample gamma-encoded values: faster, darkens fine detail |
| `--on-no-work` `ON_NO_WORK` | what to do with a file needing neither resize nor conversion. Default: `passthrough`. |
| `--delete-original` | remove each source once its output is written |
| `--sidecars` `SIDECARS` | what happens to each image's .txt tag file (default copy) |
| `--overwrite` | redo outputs that already exist |
| `--workers` `N` | files processed at once (default 4) |
| `--dry-run` | list where each output would go, write nothing |
| `--show` `N` | list this many of the files in the plan. Default: `10`. |
| `--report` `FILE` | write the per-file outcome to a parquet file |
| `--plain` | line-per-event output instead of progress bars |
| `--json` | machine-readable output |

## `boorulab pools`

Find pools by name, by what they are about, or by a post they contain.

Read-only. --name matches words in any order ('fun circle' finds My_Pool_by_Tom/Fun_Circle); --any-top-tag finds pools *about* a tag; --for-post lists the pools a post is in. Download one with 'boorulab get --pools NAME --sort-by pool_order'.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--count` | only count the pools |
| `--preview` `N` | show the first N matches |
| `--explain` | show what each filter step removes |
| `--for-post` `ID` | list the pools this post belongs to, and its page in each |
| `--sort-by` `SORT_BY` | the order pools are listed in |
| `--top-n` `TOP_N` | keep the first N after sorting |
| `--seed` `SEED` | makes --sort-by random repeatable |
| `--on-missing` `ON_MISSING` | what to do with pools whose value is unknown (default keep) |
| `--json` | machine-readable output |
| `--threads` `N` | cap the polars thread pool, as on query and get |
| `--categories` `A,B,C` | What kind of pool: a series is ordered, like a comic, and a collection is not. |
| `--is-active` `yes\|no` | Whether the site still marks the pool active. A finished pool is not. |
| `--creator-ids` `A,B,C` | Pools made by these site users, by their numeric ids. |
| `--min-post-count` `N` | Counts the member posts that exist in the database. Deleted pages are not counted. |
| `--max-post-count` `N` | Counts the member posts that exist in the database. Deleted pages are not counted. |
| `--max-median-score` `X` | The other end of a range: with min_median_score, a band. |
| `--min-median-score` `X` | The middle score of the pool's posts: one popular page does not lift a pool, as it would a mean. |
| `--created-after` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--created-before` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--dominant-rating` `A,B,C` | The commonest rating among the pool's posts, by the site's names or codes. |
| `--dominant-media` `A,B,C` | The commonest kind of media among the pool's posts. |
| `--name` `TEXT` | Words from the pool's name, in any order. |
| `--name-matches` `TEXT` | A glob over the exact name, ignoring case, e.g. '*_by_tom*'. |
| `--any-top-tag` `TEXT` | Tags, comma-separated. Matches pools where one of them is among their 20 commonest, which is what a pool is about, not a tag that appears on one page. |
| `--all-top-tags` `TEXT` | Tags, comma-separated. Every one must be among the pool's 20 commonest. |
| `--description-contains` `TEXT` | Text in the pool's description, ignoring case. |
| `--any-post` `TEXT` | Pools with at least one post matching this post query, e.g. 'require=domestic_cat; min_score=100'. |
| `--all-posts` `TEXT` | Pools whose every existing post matches this post query, e.g. 'ratings=safe'. A pool with no existing posts does not match. |
| `--frac-posts` `TEXT` | Pools where at least a fraction of the existing posts match, e.g. 'at_least=0.9; ratings=safe'. |

## `boorulab lists`

Post lists: named files of ids or md5s that a search can name.

## `boorulab lists from-files`

Make a list of the posts a folder's files are.

Reads every file under FOLDER and keeps its md5, which is the same on every site, in the list NAME, replacing what it held. 'list:NAME' then searches those posts, and '-list:NAME' leaves out what is already on disk. Tag files, reports, unfinished transfers and hidden files are skipped.

| Option | What it does |
|---|---|
| `folder` | the folder of files |
| `--name` `NAME` | the list's name |
| `--flat` | only the folder's own files, not its folders' |
| `--root` `ROOT` | workspace directory, to count the posts. Default: `.`. |

## `boorulab locale`

The languages of the app, and adding one.

## `boorulab locale list`

The languages there are files of, and how much each translates.

| Option | What it does |
|---|---|
| `--json` | machine-readable output |

## `boorulab locale new`

Start a language file to fill in, in the config folder's locales.

| Option | What it does |
|---|---|
| `code` | the language's code: ko, pt-BR, zh-Hant, ... |
| `--name` `NAME` | the language's name in itself, e.g. 한국어. Default: ``. |
| `--english` `ENGLISH` | its name in English, e.g. Korean. Default: ``. |
| `--out` `DIR` | write it here instead |
| `--force` | replace a file already there |
| `--extension` `DIR` | start it in this extension's locales, with its texts |

## `boorulab locale check`

What a language file lacks or gets wrong.

| Option | What it does |
|---|---|
| `targets` | language codes (their files merged) or .json files; every language by default |
| `--allow-missing` | succeed while texts are still untranslated |
| `--show` `N` | how many problems to list for each (default 20) |
| `--extension` `DIR` | check this extension's language files against its texts |

## `boorulab locale kit`

Write a translation kit: the brief, the glossary, every text in parts with its context, a checker and an empty out/ folder.

| Option | What it does |
|---|---|
| `dir` | the kit's folder (kept translations in its out/ stay) |
| `--force` | write into a folder holding other files |

## `boorulab locale import`

Read a kit's finished translations and write each language's file.

| Option | What it does |
|---|---|
| `dir` | the kit's folder, or its out/ folder |
| `codes` | only these languages (default every one) |
| `--into` `DIR` | write the files here (default the config folder's locales) |
| `--built-in` | write them into BooruLab's own locales (for its development) |
| `--allow-missing` | import a language some of whose texts are still untranslated |
| `--reviewed` | a person has read the translation: do not mark it as translated by a program |

## `boorulab locale update`

Write the template of every text BooruLab shows (for its development), or an extension's.

| Option | What it does |
|---|---|
| `--extension` `DIR` | the extension's folder: write its locales/template.json |

## `boorulab run`

Run a saved profile: every batch through its stages.

Runs a profile saved as JSON (by a recipe's profile.save(), a GUI, or 'boorulab profile init'). Every batch is checked before any starts; each then goes through the profile's stages in turn.

| Option | What it does |
|---|---|
| `profile` | the profile's JSON file |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--only` `BATCH` | run only these batches |
| `--db` `NAME=PATH` | another database a batch searches, by the name its 'sites' uses; repeatable. Without it, the app's list of databases is used |
| `--home` `NAME` | this database's name among a batch's sites; by default its name in the app's list of databases, else its site's name |
| `--dry-run` | count posts and bytes per batch and describe each stage; write nothing but --gallery's pages |
| `--plain` | line-per-event output instead of progress bars |
| `--json` | machine-readable output |
| `--threads` `N` | cap the polars thread pool; the first scan of a session holds about 75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB) |
| `--gallery` `PATH` | with --dry-run: write each batch's first posts as an HTML page of thumbnails into this folder, with an index.html linking them |
| `--gallery-limit` `N` | posts per gallery, the first in order (default 200) |
| `--thumbnails` `THUMBNAILS` | 'local' (the default) fetches the thumbnails and stores them beside the gallery, so it opens from disk with no network; 'remote' links them to the site's CDN, for a page served over the web. Default: `local`. |

## `boorulab profile`

Create profiles.

## `boorulab profile init`

Write a starting profile, every field shown with its default.

| Option | What it does |
|---|---|
| `path` | where to write the JSON |
| `--name` `NAME` | the profile's name (default: the file's name) |
| `--template` `NAME` | what to start from (default: starter); listed below |
| `--force` | replace an existing file |

## `boorulab update`

See whether a newer BooruLab is out, and update the portable zip.

Asks GitHub for the latest release and says how this BooruLab updates. In the portable zip, double-click update.bat instead: it runs this with --stage, then puts the new version in place once BooruLab is closed.

| Option | What it does |
|---|---|
| `--stage` | portable zip: download the latest release, check it against its SHA256SUMS and unpack it beside this one, for update.bat to put in place |
| `--extensions` | instead: see whether newer versions of the installed extensions are out, each asked of the GitHub repository it says it is published in; nothing is downloaded or installed |

## `boorulab db`

Build and inspect the local database.

## `boorulab db status`

Which export files are there, and what is built from them.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--json` | machine-readable output |

## `boorulab db build`

Build the database from the export files in the workspace.

Builds from the posts-*.csv.gz and tags-*.csv.gz under the workspace (or ./samples): put there by 'boorulab db download' where the site lists its exports, or by you. Nothing is asked of a site. The site is recognised from the posts header; --site names it instead.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--site` `NAME` | read the exports as this site ('boorulab sites' lists them) |
| `--site-module` `MODULE` | import a module (or .py file) that registers a site, before anything else; repeatable. BOORULAB_SITE_MODULES does the same for every command. Default: `[]`. |
| `--posts` `POSTS` | explicit path to the posts export |
| `--tags` `TAGS` | explicit path to the tags export |
| `--pools` `POOLS` | explicit path to the pools export (optional) |
| `--force` `TABLE` | rebuild even if current: alone, every table; or name tables (tags, posts, pools); the tables that depend on them are rebuilt with them |
| `--keep-csv` | keep the decompressed CSV instead of deleting it |
| `--keep-intermediate` | keep the stage-1 parquet, for debugging |
| `--no-line-count` | skip counting physical lines (one extra pass over the CSV) |
| `--memory` `SPEC` | how much memory the ingest may use: a percentage of what is currently free (default 50%) or an absolute size such as 4GB. Bigger means fewer, larger batches and a faster build; memory is measured during every batch, so the next one shrinks rather than swapping if the budget is optimistic. |
| `--threads` `N` | cap the polars thread pool (each worker holds buffers) |
| `--plain` | line-per-event output instead of progress bars |
| `--from` `DIR` | build from a BooruLab export (an API fetch, or 'db export') instead of the site's exports |

## `boorulab db export`

Write part of the database as a BooruLab export.

What the query flags select (everything without them), with the tags, pools and aliases the posts use. 'db build --from DIR' turns it back into a database; parquet keeps types, csv opens anywhere.

| Option | What it does |
|---|---|
| `directory` | the folder to write the export into |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--columns` `A,B,C` | optional post columns to keep (id, md5, rating, tags, file_ext and score are always written) |
| `--format` `FORMAT` | parquet, or csv to open elsewhere. Default: `parquet`. |
| `--tags` `TAGS` | the tags the posts use, or the whole vocabulary. Default: `used`. |
| `--no-pools` | leave out the pools |
| `--no-aliases` | leave out the tag aliases |
| `--replace` | overwrite an earlier export in the same directory |
| `--plain` | plain progress lines instead of bars |
| `--json` | machine-readable output |
| `--min-score` `N` | Skip posts scoring below this. Scores can be negative. |
| `--max-score` `N` | Skip posts scoring above this. With a minimum, this makes a band. |
| `--pools` `A,B,C` | Only posts in these pools, by name or id: a post in any of them. Names ignore case, and a space may stand for an underscore. |
| `--in-pool` `TEXT` | Posts in any pool matching this pool query, e.g. 'categories=series; min_post_count=10'. |
| `--not-in-pools` `A,B,C` | Posts in any of these pools, by name or id, are left out. |
| `--ratings` `A,B,C` | Which content ratings to keep, by the site's names or codes: on e621 'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'. |
| `--exclude-extensions` `A,B,C` | Extensions to drop, e.g. {'swf'}. Anything not named is kept, including formats the export gains later. |
| `--extensions` `A,B,C` | File extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions your export actually contains. |
| `--media` `A,B,C` | image, animation, video, flash, or other. |
| `--exclude-pending` `yes\|no` | Drop posts still awaiting approval. |
| `--exclude-flagged` `yes\|no` | Drop posts flagged for moderation. |
| `--min-fav-count` `N` | Skip posts favourited by fewer people than this. |
| `--max-fav-count` `N` | Skip posts favourited more than this. |
| `--min-up-ratio` `X` | up / (up + \|down\|). 0.9 keeps posts where 90% of votes were positive. Posts with no recorded votes have no ratio and are governed by on_missing. |
| `--has-parent` `yes\|no` | True keeps only child posts, and False keeps only posts with no parent. |
| `--has-source` `yes\|no` | True keeps only posts that record an origin URL, and False keeps only those that do not. |
| `--max-up-ratio` `X` | up / (up + \|down\|). 0.7 keeps only posts a third of voters disliked. |
| `--min-file-size` `N` | Skip files smaller than this, as the site reports their size. (bytes) |
| `--max-file-size` `N` | Skip files larger than this, as the site reports their size. (bytes) |
| `--min-duration` `X` | Skip clips shorter than this. Only applies to video posts. (s) [applies to video only] |
| `--max-duration` `X` | Skip clips longer than this. Only applies to video posts. (s) [applies to video only] |
| `--min-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD. |
| `--max-date` `TEXT` | YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period. |
| `--allow-estimated-dates` `yes\|no` | Posts with a blank date get one interpolated from neighbouring ids. Set False to exclude them. |
| `--min-area` `N` | width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel. (px) |
| `--max-area` `N` | width * height at most this. 2073600 is 1920x1080. (px) |
| `--min-aspect-ratio` `X` | width / height. 1.0 keeps landscape and square only. |
| `--max-aspect-ratio` `X` | width / height at most this. 1.0 keeps portrait and square only. |
| `--min-width` `N` | Skip anything narrower than this, whatever its height. (px) |
| `--max-width` `N` | Skip anything wider than this, whatever its height. (px) |
| `--min-height` `N` | Skip anything shorter than this, whatever its width. (px) |
| `--max-height` `N` | Skip anything taller than this, whatever its width. (px) |
| `--only-ids` `A,B,C` | Post ids or md5 hashes to restrict the result to. |
| `--skip-ids` `A,B,C` | Post ids or md5 hashes to exclude, e.g. things already downloaded. |
| `--in-lists` `A,B,C` | Post lists by name (files of ids or md5s kept in the config folder's lists) or a text file's path. A post in any of them is kept. Edit the file, and the next search follows. |
| `--not-in-lists` `A,B,C` | Post lists by name, or a text file's path. Posts in any of them are left out, as with a list of posts already saved or rejected. |
| `--min-tags` `N` | Skip thinly-tagged posts. The export averages about 40 tags per post. |
| `--max-tags` `N` | Skip tag-spammed posts, where the tag list has stopped being descriptive. |
| `--require` `TEXT` | Comma-separated tags are ANDed, '\|' separates alternatives, '*' is a wildcard. Example: 'cat, solo \| dog, solo'. |
| `--exclude` `TEXT` | Same syntax as required tags. A post matching any group is dropped, unless that would empty a required branch. Then the requirement wins for that branch, and a warning is raised. |

## `boorulab db append`

Add a BooruLab export's new posts to the database, no rebuild.

| Option | What it does |
|---|---|
| `directory` | the export folder to add to this database |
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--plain` | plain progress lines instead of bars |

## `boorulab db download`

Download the export files a site lists.

Asks the site for the list of its export files and downloads those this workspace lacks, one at a time. Each is checked against the size and checksum the list gives. If a download is stopped, the same command carries it on. An export holds each post's tags and details as they were on its date. It holds no images or videos: those are downloaded only when you save posts. Only the files BooruLab reads are taken, and this command contacts the site only when you run it. With --build it then builds the database, and with --topup adds the tags and details of posts newer than the exports, through the site's API.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--site` `NAME` | the site whose exports to get: by default the one this workspace's database was built from, else the default site ('boorulab sites' lists them) |
| `--site-module` `MODULE` | import a module (or .py file) that registers a site, before anything else; repeatable. BOORULAB_SITE_MODULES does the same for every command. Default: `[]`. |
| `--tables` `A,B` | only these tables, such as posts,tags: by default every table the site's profile and the enabled extensions read |
| `--build` | build the database afterwards: only the tables whose export changed |
| `--topup` | after the build, add the tags and details of posts newer than the exports, through the site's API |
| `--remove-older` | delete the tables' other export files once the new ones are checked |
| `--memory` `SPEC` | how much memory the build may use, as 'boorulab db build' takes it. Default: `50%`. |
| `--rate` `PER_SECOND` | requests a second; at most the site's own limit |
| `--max-requests` `N` | read at most this many pages of posts; a retry, or a request made to prepare the search, counts as a page (default: the site profile's number, 200 for the built-in sites) |
| `--anonymous` | send the API no credentials even if some are stored |
| `--dry-run` | say what would be done, with each file's address, and do nothing |
| `--plain` | line-per-event output instead of progress bars |
| `--json` | machine-readable output |

## `boorulab db update`

Bring a database up to date, using whatever its site offers.

For a database built from a site's exports: downloads the site's current export files for the database's tables, where the site lists them and this workspace lacks them, rebuilds what changed, then adds the tags and details of newer posts through its API where it has one. For a database fetched through an API: runs the same search again, adds the tags and details of the newer posts it finds, and rebuilds. It updates tags and details only. Images and videos you saved are not touched, and none is downloaded.

| Option | What it does |
|---|---|
| `--root` `ROOT` | workspace directory. Default: `.`. |
| `--site-module` `MODULE` | import a module (or .py file) that registers a site, before anything else; repeatable. BOORULAB_SITE_MODULES does the same for every command. Default: `[]`. |
| `--exports-only` | only the export files and the rebuild, nothing through the API: posts added through it earlier that the new files lack are removed from the database |
| `--posts-only` | leave the export files as they are, and only add the tags and details of newer posts, through the API |
| `--remove-older` | delete the tables' other export files once the new ones are checked |
| `--memory` `SPEC` | how much memory the build may use, as 'boorulab db build' takes it. Default: `50%`. |
| `--rate` `PER_SECOND` | requests a second; at most the site's own limit |
| `--max-requests` `N` | read at most this many pages of posts; a retry, or a request made to prepare the search, counts as a page (default: the site profile's number, 200 for the built-in sites) |
| `--anonymous` | send the API no credentials even if some are stored |
| `--dry-run` | say what would be done, with each file's address, and do nothing |
| `--plain` | line-per-event output instead of progress bars |
| `--json` | machine-readable output |
