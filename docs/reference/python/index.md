---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Python library reference

Every name `from boorulab import ...` gives: what it is, how it is called and what it does. These pages are written from the library's own signatures and docstrings. [The Python library](../../python/index.md) shows the library in use, one task at a time. A script that imports BooruLab needs it installed where the script's Python can find it: [Using it from Python](https://github.com/bi-toru-to/boorulab/blob/main/README.md#using-it-from-python).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## What is stable {#stable}

- The names `from boorulab import ...` gives, and the registries they add to, keep their signatures within a minor version: 0.1.1 takes what 0.1.0 took.
- The names on [More names](more.md) may change in any version. They are here because the stable names take and return them.
- A name that starts with `_`, and a module not named on these pages, is private.

## [Workspaces](workspace.md)

A workspace is a folder that holds one built database. `Workspace` opens it, and its methods count, explain, collect and save what a query selects.

| Name | What it is |
|---|---|
| [`Workspace`](workspace.md#Workspace) | A built database, ready to query. |

## [Queries and selections](queries.md)

A query says which posts or pools to select. Collecting one gives a selection: a `PostSet` or a `PoolSet`.

| Name | What it is |
|---|---|
| [`Query`](queries.md#Query) | What a search for posts asks for. It has one field for each post filter, made from the filter registry: `REGISTRY.for_entity("post")` lists them. |
| [`PoolQuery`](queries.md#PoolQuery) | What a search for pools asks for. It has one field for each pool filter, made from the filter registry: `REGISTRY.for_entity("pool")` lists them. |
| [`QueryBase`](queries.md#QueryBase) | What every query class shares. |
| [`ScopedBlock`](queries.md#ScopedBlock) | An override for some rows: `overrides` apply only to the rows that match `condition`. |
| [`build_query_model`](queries.md#build_query_model) | Make a query class from every filter registered for an entity. |
| [`PostSet`](queries.md#PostSet) | A selection of posts read into memory, with how it was made. |
| [`PoolSet`](queries.md#PoolSet) | A selection of pools read into memory, with their statistics. |
| [`Page`](queries.md#Page) | One page of a query's matches, in its order: what a GUI's grid shows at a time. |

## [Saving files](saving.md)

Downloading a selection's files, what a save's options are, the record a folder keeps of what was saved, and a page of thumbnails to look at first.

| Name | What it is |
|---|---|
| [`download`](saving.md#download) | The blocking form of [`download_async`](saving.md#download_async), for scripts and the command line. |
| [`download_async`](saving.md#download_async) | Fetch every post's file into `dest`, and return what happened to each. |
| [`plan_downloads`](saving.md#plan_downloads) | Turn a selection of posts into `(id, url, path, expected_size, expected_md5)`. The expected size and md5 are the original's, so they are null for a variant the site makes smaller. |
| [`DownloadOptions`](saving.md#DownloadOptions) | The downloader's settings: where files come from, their names, and how many are fetched at once. |
| [`CdnLayout`](saving.md#CdnLayout) | Which of the site's files to fetch, and from which host. |
| [`DownloadReport`](saving.md#DownloadReport) | What happened to every post, as data. |
| [`History`](saving.md#History) | A log of post ids and what happened to each. Rows are added as posts are saved, and only `forget` and `clear` remove them. |
| [`TagFileOptions`](saving.md#TagFileOptions) | How a post's tags become its tag file (the `.txt` beside it), as the switches a form shows. |
| [`ImagePolicy`](saving.md#ImagePolicy) | Resizing and converting, done with libvips (`boorulab.images`). |
| [`write_gallery`](saving.md#write_gallery) | Write `posts` as a page of thumbnails at `path`. |
| [`GalleryReport`](saving.md#GalleryReport) | One gallery that was written: where, how many posts it shows, and of how many. |

## [Prompts](prompts.md)

Reading a prompt's terms, checking them against a site's tags, and writing tags as a prompt.

| Name | What it is |
|---|---|
| [`check_prompt`](prompts.md#check_prompt) | Check every term of `text` against `vocab` (a workspace's `vocab`). |
| [`format_prompt`](prompts.md#format_prompt) | Write tag names as prompt text. `["blue_sky", ("3d_(artwork)", 1.2)]` becomes `blue sky, (3d \(artwork\):1.2)` in ComfyUI syntax. |
| [`parse_prompt`](prompts.md#parse_prompt) | The terms of `text`, in order, each with its weight and kind. |

## [Collections and runs](collections.md)

A collection is a whole job as data: several searches, each saved to its own folder. The library calls it a `Profile`, each search in it a `Batch`, and each step of a run a stage.

| Name | What it is |
|---|---|
| [`Profile`](collections.md#Profile) | A whole job as data: what to select, and what to do with it. The app calls it a collection. |
| [`Batch`](collections.md#Batch) | One named selection in a [`Profile`](collections.md#Profile): its own criteria, and its folder. |
| [`HistoryOptions`](collections.md#HistoryOptions) | The ledger a run keeps ([`Workspace.history`](workspace.md#Workspace-history)), and how a run uses it. |
| [`RunPlan`](collections.md#RunPlan) | A dry run: every batch counted and every stage described, with nothing written. |
| [`RunReport`](collections.md#RunReport) | Everything a run did, batch by batch, as data for a UI and as text for a person. |
| [`STAGES`](collections.md#STAGES) | Every step a run can go through, by name. `register_stage` and `stage` add to it. |
| [`StageSpec`](collections.md#StageSpec) | One step a batch can go through. |
| [`StageContext`](collections.md#StageContext) | Everything a stage needs for one batch. |
| [`register_stage`](collections.md#register_stage) | Make a stage available to every profile, by name. |
| [`stage`](collections.md#stage) | The decorator form of [`register_stage`](collections.md#register_stage). |

## [Sites and their APIs](sites.md)

A `Site` tells BooruLab about one booru. `fetch` and `sync` ask a site's API for posts and write them as an export that builds into a database. Where a site lists its export files, `plan_exports` says what a folder lacks of them, `download_database` downloads them and builds, and `update_database` brings a database up to date, using whatever its site offers. All of these bring each post's tags and details, never its image or video.

| Name | What it is |
|---|---|
| [`Site`](sites.md#Site) | One imageboard, as data. `boorulab.sites` says how to add one. |
| [`SITES`](sites.md#SITES) | Every site BooruLab knows, by name. `register_site` adds one, and `get_site` reads one. |
| [`E621`](sites.md#E621) | The built-in profile of e621, a `Site`. |
| [`DANBOORU`](sites.md#DANBOORU) | The built-in profile of Danbooru, a `Site`. |
| [`GELBOORU`](sites.md#GELBOORU) | The built-in profile of Gelbooru, a `Site`. |
| [`get_site`](sites.md#get_site) | A registered site, by name. A Site is returned as given, and None gives the default site. |
| [`register_site`](sites.md#register_site) | Make a site available to `db build --site` and to workspaces, by name. |
| [`Credentials`](sites.md#Credentials) | A login and API key for one site. Neither appears in its `repr`. |
| [`fetch`](sites.md#fetch) | The blocking form of [`fetch_async`](more.md#fetch_async), for scripts and the command line. |
| [`sync`](sites.md#sync) | The blocking form of [`sync_async`](more.md#sync_async), for scripts and the command line. |
| [`FetchReport`](sites.md#FetchReport) | What a fetch did, as data for the command line, a GUI or a log. |
| [`plan_exports`](sites.md#plan_exports) | The blocking form of [`plan_exports_async`](more.md#plan_exports_async), for scripts and the command line. |
| [`ExportPlan`](sites.md#ExportPlan) | Which of a site's export files a workspace lacks, and what getting them takes. |
| [`download_database`](sites.md#download_database) | Download `site`'s export files into the workspace at `root`, then build the database (`build`) and add the tags and details of posts newer than the exports, through the site's API (`topup`). |
| [`update_database`](sites.md#update_database) | Bring the database at `root` up to date, using whatever its site offers. |
| [`UpdateReport`](sites.md#UpdateReport) | What a download or an update did, step by step. |

## [Databases and exports](databases.md)

Building a database from an export, adding to one, writing part of one out as an export, and where a workspace keeps its files.

| Name | What it is |
|---|---|
| [`build_from_export`](databases.md#build_from_export) | Build the database under `root` from the export in `directory`. |
| [`append_export`](databases.md#append_export) | Add the posts in the export at `directory` that the database under `root` does not have yet. Returns a report of what was added. |
| [`write_database_export`](databases.md#write_database_export) | Write what `query` selects from `workspace` as a BooruLab export. |
| [`ExportReport`](databases.md#ExportReport) | What `db export` wrote. |
| [`Manifest`](databases.md#Manifest) | What an export is, as plain data. It is saved as `manifest.json`. |
| [`read_manifest`](databases.md#read_manifest) | The manifest of the export in `directory`. |
| [`DbPaths`](databases.md#DbPaths) | Where a workspace's built Parquet files are. |
| [`ensure_dirs`](databases.md#ensure_dirs) | Create folders, with their parents. It is the only place the library creates one. |
| [`safe_name`](databases.md#safe_name) | Turn any text into one safe part of a path. |
| [`MemoryBudget`](databases.md#MemoryBudget) | How much memory a build may use. |
| [`FilterCache`](databases.md#FilterCache) | Keeps the frame that each run of filter steps gives, by those steps. |
| [`CacheStats`](databases.md#CacheStats) | What the cache did, for reports and for tests that check reuse. |

## [Filters](filters.md)

Every filter a query takes is an entry in a registry. An extension adds one with `register_filter`, and the query classes gain its field.

| Name | What it is |
|---|---|
| [`REGISTRY`](filters.md#REGISTRY) | Every filter, by what it filters. `REGISTRY.for_entity(POST)` lists the post filters, and `register_filter` adds one. |
| [`FilterSpec`](filters.md#FilterSpec) | The base class of a registered filter. |
| [`FieldSpec`](filters.md#FieldSpec) | Everything needed to make a pydantic field and a UI widget, in one place. |
| [`register_filter`](filters.md#register_filter) | A decorator that registers a filter class. A filter needs nothing else to be added. |
| [`POST`](filters.md#POST) | `"post"`: what a post filter and `Query` work on. |
| [`POOL`](filters.md#POOL) | `"pool"`: what a pool filter and `PoolQuery` work on. |

## [Progress and cancelling](progress.md)

Long work reports what it is doing as events, to any `Reporter`, and stops at a safe point when its `Cancellation` is set.

| Name | What it is |
|---|---|
| [`Reporter`](progress.md#Reporter) | Anything that takes events: a progress display, a log, a job's event list. |
| [`BatchReporter`](progress.md#BatchReporter) | Marks every event with the batch it belongs to, then passes it on. |
| [`NullReporter`](progress.md#NullReporter) | Drops every event. It is the default, so no stage needs a reporter. |
| [`CollectingReporter`](progress.md#CollectingReporter) | Keeps every event. Tests use it, and so can a UI that wants a log. |
| [`Cancellation`](progress.md#Cancellation) | A signal to stop, which the work checks for itself. It is safe across threads and asyncio tasks. |
| [`Stage`](progress.md#Stage) | A context manager that reports the start and the finish of a piece of work. |
| [`StageStarted`](progress.md#StageStarted) | A stage began: its name, how many units it expects if known, and its batch. |
| [`Progress`](progress.md#Progress) | A stage's progress: units done of the total, with a word on where it is. |
| [`ItemFailed`](progress.md#ItemFailed) | One item of a stage failed, and why. The stage goes on. |
| [`StageFinished`](progress.md#StageFinished) | A stage ended: how long it took, and how many items it did and failed. |
| [`Note`](progress.md#Note) | A line of information with its data, such as a row of a build report. |

## [Errors](errors.md)

Every error BooruLab raises on purpose is a `BooruLabError`, so one `except` catches them all.

| Name | What it is |
|---|---|
| [`BooruLabError`](errors.md#BooruLabError) | The base class of every error this library raises on purpose. |
| [`ConfigError`](errors.md#ConfigError) | A value the caller gave is not valid. |
| [`UnknownTagError`](errors.md#UnknownTagError) | A tag in a query is not in the vocabulary, or a wildcard matched nothing. |
| [`UnknownFilterError`](errors.md#UnknownFilterError) | A filter name was used that is not registered for what is being queried. |
| [`DbNotFoundError`](errors.md#DbNotFoundError) | A database export or a built Parquet file that is needed is missing. |
| [`PoolsNotBuiltError`](errors.md#PoolsNotBuiltError) | A pool query was run, and the pools tables have not been built. |
| [`MalformedExportError`](errors.md#MalformedExportError) | A CSV export could not be read into the shape expected. |
| [`RunFailed`](errors.md#RunFailed) | A run of a profile stopped on an error after it had started work. |
| [`Cancelled`](errors.md#Cancelled) | Raised at a safe point after a `Cancellation` has been asked to stop. |
| [`ApiError`](errors.md#ApiError) | A site's API refused a request, or failed it. |
| [`AuthError`](errors.md#AuthError) | The site needs credentials it was not given, or refused the ones it was. |
| [`SearchTooLongError`](errors.md#SearchTooLongError) | The site refused a search for using more terms than the account may. |

## [More names](more.md)

What the library's main names take and return, and a few functions beside them. Each is imported from its own module, which its entry names. These may change between versions more freely than the names `from boorulab import ...` gives.

| Name | What it is |
|---|---|
| [`TagVocab`](more.md#TagVocab) | A database's tags: each tag's name, id, category and post count, and the lookups a query makes over them. A workspace's is `ws.vocab`. |
| [`PoolIndex`](more.md#PoolIndex) | Lookups over a database's pool tables, which are read on first use. A workspace's is `ws.pools`. |
| [`ExtraTables`](more.md#ExtraTables) | A database's extra tables. Each is read on first use and kept while its file is unchanged. `get(name)` gives a table, and `names()` lists those built. |
| [`DbStatus`](more.md#DbStatus) | What a workspace has: its exports, the tables built from them, and whether they are current. `boorulab db status` prints it, and a UI can read it. |
| [`BuildReport`](more.md#BuildReport) | What a build saw, as data, so a UI can show it as a table. |
| [`FilterStep`](more.md#FilterStep) | A filter with a value: what the cache keeps results by. |
| [`FilterContext`](more.md#FilterContext) | What a filter needs, beyond its own value, to build its expression. |
| [`TagPipeline`](more.md#TagPipeline) | The steps that turn a post's tags into its line of text, in order. A pipeline is never changed: adding or removing steps gives a new one. |
| [`TagFileReport`](more.md#TagFileReport) | What the tag file writer did for each post, and what the files contain. |
| [`ResizeReport`](more.md#ResizeReport) | What happened to every file, as data. |
| [`PromptSyntax`](more.md#PromptSyntax) | How one tool reads a prompt. |
| [`PromptTerm`](more.md#PromptTerm) | One term of a prompt, as the commas divide it. |
| [`PromptCheck`](more.md#PromptCheck) | A prompt read term by term against a site's tags. It is plain data, for a GUI. |
| [`CheckedTerm`](more.md#CheckedTerm) | One term of a checked prompt: what it is, and what the vocabulary says of it. |
| [`Diagnostic`](more.md#Diagnostic) | One thing noticed about a query, as data. |
| [`BatchPlan`](more.md#BatchPlan) | What one batch would do: how many posts, how many bytes, where they would go. |
| [`BatchResult`](more.md#BatchResult) | What happened to one batch: its selection, and each stage's own report. |
| [`fetch_async`](more.md#fetch_async) | Fetch what `search` and `query` select from `site` into the export folder `into`. `order="oldest"` starts from the site's first posts, so a `limit` keeps the oldest. `newer_than` keeps only the posts above that post id, which is what bringing a database up to date needs: they are read from that id upward, oldest first whatever `order` says, so a fetch that stops at `max_requests` has every post up to where it stopped and the next one carries on from there. A site whose profile gives no way to list upward (`upward`) is read newest first down to that id, and one that lists posts in an order of its own is read whole: stopped at `max_requests`, either may have passed posts over, and its report says so. `site` is a site or its name, such as `"safebooru"`. |
| [`sync_async`](more.md#sync_async) | Add the posts the site has gained since an API export was fetched. It runs the same search, upward from the newest post the export holds, so a sync that stops at `max_requests` has left no gap and the next carries on (where the site can list upward: see [`fetch_async`](more.md#fetch_async)). Tags new to the export are looked up, and the tags already there keep their counts. `site` defaults to the export's site, and a [`Site`](sites.md#Site) of that name may be given instead. |
| [`plan_exports_async`](more.md#plan_exports_async) | Which of `site`'s export files the workspace at `root` lacks, where each would go, and the room they need. It asks the site for its list (one request) unless `listing` is given, and downloads nothing. |
| [`PlannedExport`](more.md#PlannedExport) | One listed file, and what a workspace has of it. |
| [`RemoteExport`](more.md#RemoteExport) | One export file a site lists, for a table BooruLab reads. |
| [`ExportDownload`](more.md#ExportDownload) | What a download of a site's export files did. |
| [`ExportListing`](more.md#ExportListing) | What a site's export list said, read against the site's profile. |
| [`UpdateWay`](more.md#UpdateWay) | How a database can be brought up to date, read from the workspace alone. |
| [`register_extra_table`](more.md#register_extra_table) | Have `site`'s database build the table `name` from its export, as `table` says. It is for a table the site's profile does not declare. A table the profile declares wins. |
| [`Event`](more.md#Event) | Any of the events a `Reporter` takes. |
| [`MissingPolicy`](more.md#MissingPolicy) | What a filter does with a row whose value is unknown: `"keep"` or `"drop"`. |
| [`SortBy`](more.md#SortBy) | The orders a query can sort by. |
| [`TagCounts`](more.md#TagCounts) | Where a fetch takes its tag counts from: the site, or the posts it fetched. |
| [`ExportFormat`](more.md#ExportFormat) | The file formats an export can be written in. |
| [`Thumbnails`](more.md#Thumbnails) | Whether a gallery's thumbnails are files beside the page, or the site's own addresses. |

## Other names

| Name | What it is |
|---|---|
| `__version__` | BooruLab's version, as text. |
