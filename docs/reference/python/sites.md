---
type: reference
version: 0.1.2
owner: bi-toru-to
---

# Sites and their APIs

A `Site` tells BooruLab about one booru. `fetch` and `sync` ask a site's API for posts and write them as an export that builds into a database. Where a site lists its export files, `plan_exports` says what a folder lacks of them, `download_database` downloads them and builds, and `update_database` brings a database up to date, using whatever its site offers. All of these bring each post's tags and details, never its image or video. Import each name from `boorulab`, as in `from boorulab import Site`. [Databases and sites](../../python/sites-and-data.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## Site {#Site}

One imageboard, as data. `boorulab.sites` says how to add one.

Every field is a keyword argument. They are listed in [Site profiles](../site-profiles.md).

### Site.api_spec {#Site-api_spec}

```python
Site.api_spec() -> ApiSpec
```

The site's API. A ConfigError says so when the site declares none.

### Site.media_expr {#Site-media_expr}

```python
Site.media_expr() -> pl.Expr
```

A polars expression that gives each post's media type from its file
extension, as a column named `media_type`.

### Site.export_spec {#Site-export_spec}

```python
Site.export_spec() -> Exports
```

How the site's exports are written. When the site publishes none, a
ConfigError says what to do instead.

### Site.table_spec {#Site-table_spec}

```python
Site.table_spec(table: str) -> TableSpec | None
```

How the site's export of `table` is written, or None if it has no such
export.

### Site.extra_tables {#Site-extra_tables}

```python
Site.extra_tables() -> dict[str, ExtraTable]
```

The further exports a database of this site builds, by table name: those its
profile declares, then those extensions add ([`register_extra_table`](more.md#register_extra_table)).

### Site.has_table {#Site-has_table}

```python
Site.has_table(table: str) -> bool
```

Whether the site supplies `table` at all, by export or through its API.

### Site.absent {#Site-absent}

```python
Site.absent(table: str = "posts") -> tuple[str, ...]
```

The optional columns this site does not provide at all. Its export does not
declare them or, for a site with no export, its API does not supply them.

`table` names the table, and is the posts table by default.

### Site.url_rule {#Site-url_rule}

```python
Site.url_rule(variant: str, *, field_path: tuple = ("cdn", "variant")) -> UrlRule
```

How the site's CDN addresses one variant of a file, such as `"original"`.
A ConfigError names the variants the site has when `variant` is not one.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

### Site.fingerprint {#Site-fingerprint}

```python
Site.fingerprint() -> str
```

A short hash of what the build reads, recorded with a database built from it.

Only the declarations that shape the tables count (`BUILD_FIELDS`). A
CDN rule, a tag attribute or the post page is read when a query runs, so
editing one does not make a database look out of date. Nor does the `kept` of a
row rule count: it can refuse an export, and changes no table built from one.
Values left at their defaults are left out, so a new optional setting in the
library does not change every site's hash.

### Site.hooks {#Site-hooks}

```python
Site.hooks() -> list[str]
```

The names of the Python hooks this site sets, which a JSON profile cannot
hold.

### Site.describe {#Site-describe}

```python
Site.describe() -> dict[str, Any]
```

The site as plain data, for `boorulab site` and a GUI's site panel.

### Site.replace {#Site-replace}

```python
Site.replace(**changes: Any) -> Site
```

A checked copy with some fields changed. The hooks carry over.

`changes` are the fields, as keyword arguments.

### Site.with_columns {#Site-with_columns}

```python
Site.with_columns(table: str = "posts", /, **sources: str | Iterable[str]) -> Site
```

The same site, reading some columns from other headers.

`E621.with_columns(tags=("tag_string", "tags"))` reads the tag list from
whichever of the two headers the export has. Each key is a column as BooruLab
names it. Each value is a header, or the headers that may hold it, the
preferred one first. A column the site did not declare needs a parser, so
give it with [`replace`](#Site-replace) instead.

`table` names the export table whose columns these are, and `sources` are
the keyword arguments.

A table the site has no export of, or a column the export does not declare,
raises a ConfigError.

### Site.to_json {#Site-to_json}

```python
Site.to_json(*, indent: int = 2) -> str
```

The site as the JSON text of a site profile. A site that sets Python hooks
cannot be saved, and a ConfigError says which hooks.

`indent` is how many spaces the JSON is indented by.

### Site.from_json {#Site-from_json}

```python
Site.from_json(text: str) -> Site
```

Called on the class itself.

The site that `text`, a site profile's JSON, describes.

### Site.rating_codes {#Site-rating_codes}

```python
Site.rating_codes() -> tuple[str, ...]
```

The site's rating codes, in its order.

### Site.rating_names {#Site-rating_names}

```python
Site.rating_names() -> dict[str, str]
```

Each rating's code and name, in the site's order.

### Site.rating_code {#Site-rating_code}

```python
Site.rating_code(value: str, *, field_path: tuple = ("ratings",)) -> str
```

The code for a rating given by code or by name, in any case for a name. Only
the site's own words are read. Other sites' words reach it through search
text, where the site's [`aliases`](#Site-aliases) stand in for them.

An unknown rating raises a ConfigError that lists the site's ratings.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

### Site.aliases {#Site-aliases}

```python
Site.aliases(*, sources: bool = False) -> dict[str, Any]
```

The search aliases this site's searches read, before the user's own. First
come those its ratings give, unless `rating_aliases` is off, then its
`search_aliases`. With `sources`, each is `(text, "ratings" | "site")`,
which says where it came from.

### Site.rating_name {#Site-rating_name}

```python
Site.rating_name(code: str) -> str
```

The site's name for a rating code. An unknown code is returned as it is.

### Site.rating_level {#Site-rating_level}

```python
Site.rating_level(value: str) -> str | None
```

Where a rating, by code or name, sits on the shared scale: general,
sensitive, questionable, explicit. None if it has no place.

### Site.category_names {#Site-category_names}

```python
Site.category_names() -> dict[int, str]
```

Each tag category's code and name, including `rating`, a category the
library adds.

### Site.category_codes {#Site-category_codes}

```python
Site.category_codes() -> dict[str, int]
```

Each tag category's name and its code.

### Site.category_code {#Site-category_code}

```python
Site.category_code(name: str, *, field_path: tuple = ("category",)) -> int
```

The code of a tag category. An unknown name raises a ConfigError that names
the closest.

`field_path` says where the checked value sits in a larger one, so that an error names the right field.

### Site.category_name {#Site-category_name}

```python
Site.category_name(code: int) -> str
```

The name of a tag category code. An unknown code is returned as text.

### Site.default_tag_order {#Site-default_tag_order}

```python
Site.default_tag_order() -> tuple[str, ...]
```

The order tags are written in: the site's own, or else the order of its
categories.

### Site.tag_attribute {#Site-tag_attribute}

```python
Site.tag_attribute(name: str) -> TagAttribute | None
```

The tag attribute named `name`, if the site has one.

Source: [`boorulab/sites/base.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/base.py)

## SITES {#SITES}

Every site BooruLab knows, by name. `register_site` adds one, and `get_site` reads one.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## E621 {#E621}

The built-in profile of e621, a `Site`.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## DANBOORU {#DANBOORU}

The built-in profile of Danbooru, a `Site`.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## GELBOORU {#GELBOORU}

The built-in profile of Gelbooru, a `Site`.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## get_site {#get_site}

```python
get_site(site: str | Site | None = None) -> Site
```

A registered site, by name. A Site is returned as given, and None gives the
default site.

`site` is a name, a Site, or None.

An unknown name raises a ConfigError that lists the registered sites.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## register_site {#register_site}

```python
register_site(site: Site, *, replace: bool = False) -> Site
```

Make a site available to `db build --site` and to workspaces, by name.

For example:

```python
register_site(E621.replace(name="e621_mirror", title="My mirror"))
print(get_site("e621_mirror").title)  # My mirror
```

`replace=True` replaces a site of the same name, for a profile edited while
BooruLab runs, or for a test.

Anything that is not a Site raises a UsageError.

Source: [`boorulab/sites/__init__.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/sites/__init__.py)

## Credentials {#Credentials}

```python
Credentials(
    login: str,
    api_key: str,
    source: str = "given",
    user_id: str | None = None,
    host: str | None = None,
)
```

A login and API key for one site. Neither appears in its `repr`.

`login` is what the site calls the account: a user name on e621 and Danbooru,
and the numeric user id on Gelbooru. `source` says where the credentials were
found, for `boorulab auth show`. `user_id` is filled in by looking up the
account, for a site whose user agent names it (Danbooru). `host` is the API
address the key was stored for, as `api_host` writes it: a client refuses to
send the key anywhere else. None when none was recorded: the client then holds a
stored key for a built-in site to that site's own address, and sends credentials
given in code (`source="given"`) to the site's API, whatever its address.

### Credentials.with_user_id {#Credentials-with_user_id}

```python
Credentials.with_user_id(user_id: Any) -> Credentials
```

The same credentials, with the account's numeric user id.

### Credentials.secrets {#Credentials-secrets}

```python
Credentials.secrets() -> tuple[str, ...]
```

What must never be written down: the key, and the login with it.

Source: [`boorulab/credentials.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/credentials.py)

## fetch {#fetch}

```python
fetch(
    site: Site | str,
    into: str | Path,
    *,
    search: str = "",
    query: QueryBase | None = None,
    limit: int | None = None,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    tag_counts: TagCounts = "site",
    aliases: bool = False,
    pools: bool = True,
    extra: bool = True,
    format: Literal["parquet", "csv"] = "parquet",
    replace: bool = False,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    newer_than: int | None = None,
    order: Literal["newest", "oldest"] = "newest",
    client_options: dict[str, Any] | None = None,
) -> FetchReport
```

The blocking form of [`fetch_async`](more.md#fetch_async), for scripts and the command line.

Fetch what `search` and `query` select from `site` into the export folder
`into`. `order="oldest"` starts from the site's first posts, so a `limit`
keeps the oldest. `newer_than` keeps only the posts above that post id, which is
what bringing a database up to date needs: they are read from that id upward,
oldest first whatever `order` says, so a fetch that stops at `max_requests`
has every post up to where it stopped and the next one carries on from there.
A site whose profile gives no way to list upward
(`upward`) is read newest first down to that id,
and one that lists posts in an order of its own is read whole: stopped at
`max_requests`, either may have passed posts over, and its report says so.
`site` is a site or its name, such as `"safebooru"`.

For example:

```python
report = fetch("safebooru", "exports/sky", search="sky", limit=200)
build_from_export("sky_workspace", "exports/sky")
```

A site that takes a key is sent `credentials`, if given, or else the key stored
for it in the environment, the keyring or the credentials file.
`anonymous=True` sends none. A site that answers only an account's requests
raises an [`AuthError`](errors.md#AuthError) when there is no key.

The fetch stops after `limit` posts, or once `max_requests` requests have been
made, whichever comes first, and the report says which. Retries, and requests that
prepare the search, count. By default, `max_requests` is the number in the site's
profile.
`rate` is the most requests a second, at most the site's own rate, which is
used without it. `client_options` are further settings for the HTTP client,
such as `timeout` and `max_retries`.

`tag_counts="site"` looks up the site's own counts and categories for every tag
on the posts. `"local"` counts within the posts, and costs no requests.
`aliases=True` also fetches the tag aliases that point at those tags.
`pools=False` leaves out the pools the posts belong to, and `extra=False`
leaves out the site's extra tables. `format` is the export's file format, and
`replace=True` writes over an export already in `into`.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## sync {#sync}

```python
sync(
    directory: str | Path,
    *,
    credentials: Credentials | None = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
    site: Site | str | None = None,
    client_options: dict[str, Any] | None = None,
) -> FetchReport
```

The blocking form of [`sync_async`](more.md#sync_async), for scripts and the command line.

Add the posts the site has gained since an API export was fetched. It runs the
same search, upward from the newest post the export holds, so a sync that stops at
`max_requests` has left no gap and the next carries on (where the site can list
upward: see [`fetch_async`](more.md#fetch_async)). Tags new to the export are
looked up, and the tags already there keep their counts. `site` defaults to the
export's site, and a [`Site`](#Site) of that name may be given
instead.

`directory` is the export's folder. `credentials`, `anonymous`, `rate`,
`max_requests` and `client_options` are as [`fetch_async`](more.md#fetch_async) takes them.

An export that was not fetched through an API raises a ConfigError, because it
has no search to continue.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## FetchReport {#FetchReport}

```python
FetchReport(
    site: str,
    directory: str,
    search: str,
    posts: int = 0,
    pages: int = 0,
    requests: int = 0,
    stopped: str = "",
    checked_here: list[str] = [],
    later: list[str] = [],
    order: str = "newest",
    hidden: int = 0,
    filtered: int = 0,
    tags: int = 0,
    tag_counts: str = "site",
    tags_counted_locally: int = 0,
    aliases: int = 0,
    pools: int = 0,
    extra: dict[str, int] = {},
    site_posts: int | None = None,
    min_id: int | None = None,
    max_id: int | None = None,
    account: bool = False,
    elapsed: float = 0.0,
    notes: list[str] = [],
)
```

What a fetch did, as data for the command line, a GUI or a log.

More about some of its fields:

- `stopped`: Why it stopped: "end" (no more posts), "limit", "max requests", "cancelled".
- `order`: "newest" first, or "oldest": the way the pages were walked.
- `hidden`: Posts the site listed without a file (hidden from this account).
- `filtered`: Posts a page returned that the query's other filters left out.
- `extra`: Rows of each extra table fetched, by name.

### FetchReport.as_dict {#FetchReport-as_dict}

```python
FetchReport.as_dict() -> dict[str, Any]
```

The report as plain data.

### FetchReport.describe {#FetchReport-describe}

```python
FetchReport.describe() -> str
```

The fetch as text for a person: its posts, pages and requests, the search,
why it stopped, and what else it wrote.

Source: [`boorulab/api/fetch.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/fetch.py)

## plan_exports {#plan_exports}

```python
plan_exports(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = False,
    listing: ExportListing | None = None,
    rate: float | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> ExportPlan
```

The blocking form of [`plan_exports_async`](more.md#plan_exports_async), for scripts and the command line.

Which of `site`'s export files the workspace at `root` lacks, where each
would go, and the room they need. It asks the site for its list (one request)
unless `listing` is given, and downloads nothing.

`site` is a name or a Site; None is the site the workspace's database was built
from, else the default site. `tables` narrows the plan to those tables: by
default, every table the site's profile and the enabled extensions read. `build`
adds the room a build of the posts needs. `rate` is how many requests a second
the list may be asked at, at most the site's own limit.

A file counts as here when one of its name, and of its size where the list gives
it, is in the folder the build reads that table from. Naming a table the site has
no export of raises a ConfigError.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## ExportPlan {#ExportPlan}

```python
ExportPlan(
    root: Path,
    site: str,
    title: str,
    address: str,
    files: tuple[PlannedExport, ...],
    missing: tuple[str, ...] = (),
    refused: Mapping[str, str] = {},
    unread: tuple[str, ...] = (),
    build: bool = False,
    free: int = 0,
    hosts: tuple[str, ...] = (),
)
```

Which of a site's export files a workspace lacks, and what getting them takes.

More about some of its fields:

- `address`: The list's own address.
- `missing`: Tables asked for that the list does not have.
- `refused`: Tables asked for whose entry was refused, and why.
- `unread`: Names the list has that nothing here reads.
- `build`: Whether a build follows, which needs room of its own.
- `free`: Bytes free where the workspace is.
- `hosts`: The hosts a file may be on, and so the only ones a redirect may lead to.

### ExportPlan.to_fetch {#ExportPlan-to_fetch}

```python
ExportPlan.to_fetch: tuple[PlannedExport, ...]
```

The files the workspace lacks.

### ExportPlan.download_bytes {#ExportPlan-download_bytes}

```python
ExportPlan.download_bytes: int
```

The bytes still to download, as far as the list gives sizes.

### ExportPlan.saved_bytes {#ExportPlan-saved_bytes}

```python
ExportPlan.saved_bytes: int
```

The bytes of those files an earlier try saved. They have their room already:
a part carried on keeps it, and one that is dropped gives it back first.

### ExportPlan.unsized {#ExportPlan-unsized}

```python
ExportPlan.unsized: tuple[str, ...]
```

The tables to download whose size the list does not give.

### ExportPlan.build_bytes {#ExportPlan-build_bytes}

```python
ExportPlan.build_bytes: int
```

The room the build needs beside the files: what reading the posts takes,
when the posts are among the files to download. Posts already here are the
build's own to ask room for, if it has to read them again.

### ExportPlan.needed {#ExportPlan-needed}

```python
ExportPlan.needed: int
```

Bytes of room the downloads and the build need together, beyond what an
earlier try's parts hold already.

### ExportPlan.date {#ExportPlan-date}

```python
ExportPlan.date: str | None
```

The exports' date: the posts file's, else the newest among the files.

### ExportPlan.mixed_dates {#ExportPlan-mixed_dates}

```python
ExportPlan.mixed_dates: bool
```

Whether the posts and the tags are of different days: the list was read
while the site was writing the day's files.

### ExportPlan.require_space {#ExportPlan-require_space}

```python
ExportPlan.require_space() -> None
```

Raise a NotEnoughSpaceError when the disk cannot hold the files and the build.

### ExportPlan.as_dict {#ExportPlan-as_dict}

```python
ExportPlan.as_dict() -> dict[str, Any]
```

The plan as plain values, for JSON.

### ExportPlan.lines {#ExportPlan-lines}

```python
ExportPlan.lines() -> list[str]
```

The plan as the lines `boorulab db download --dry-run` prints.

Source: [`boorulab/api/site_exports.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/site_exports.py)

## download_database {#download_database}

```python
download_database(
    root: str | Path,
    site: Site | str | None = None,
    *,
    tables: Iterable[str] | None = None,
    build: bool = True,
    topup: bool = False,
    remove_older: bool = False,
    plan: ExportPlan | None = None,
    memory: Any = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> UpdateReport
```

Download `site`'s export files into the workspace at `root`, then build the
database (`build`) and add the tags and details of posts newer than the
exports, through the site's API (`topup`).

No image or video is downloaded: a database holds each post's tags and details.
`site`, `tables` and `plan` are as [`plan_exports`](#plan_exports)
takes them; `remove_older` deletes the tables' other export files afterwards;
`memory` is the build's (see `build_database`); `anonymous`,
`rate` and `max_requests` are the API's. A top-up that fails leaves the built
database as it is and is said in the report.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/update.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/update.py)

## update_database {#update_database}

```python
update_database(
    root: str | Path,
    *,
    exports: bool = True,
    posts: bool = True,
    remove_older: bool = False,
    memory: Any = None,
    anonymous: bool = False,
    rate: float | None = None,
    max_requests: int | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> UpdateReport
```

Bring the database at `root` up to date, using whatever its site offers.

Where the site lists its export files: its current ones for the database's tables are
downloaded if the workspace lacks them, what changed is rebuilt, then the tags and
details of newer posts are added through its API. Where it has an API only: the tags and details of newer posts. For a
database fetched through the API: the same search is run again, the tags and details
of the newer posts it finds are added, and the database is rebuilt.

`exports=False` leaves the export files out and `posts=False` the API.
`remove_older` deletes the older export files once the new ones are checked;
`memory` is the rebuild's; `anonymous` sends no API key, `rate` is requests a
second and `max_requests` the most pages asked of the API: all as
[`download_database`](#download_database) takes them. Only tags and details are updated: no image
or video is downloaded, and saved ones are not touched. When the site offers no
way that is left, a ConfigError says why.

`reporter` is a [`Reporter`](progress.md#Reporter) that is told how the work is going. `cancel` is a [`Cancellation`](progress.md#Cancellation) that stops the work.

Source: [`boorulab/api/update.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/update.py)

## UpdateReport {#UpdateReport}

```python
UpdateReport(
    way: UpdateWay,
    download: ExportDownload | None = None,
    rebuilt: tuple[str, ...] = (),
    fetch: FetchReport | None = None,
    added: int = 0,
    posts_error: str = "",
    dropped_above: int | None = None,
)
```

What a download or an update did, step by step.

More about some of its fields:

- `rebuilt`: The tables the build made again.
- `fetch`: The API fetch, when there was one.
- `added`: Posts added through the API.
- `posts_error`: Why the posts newer than the exports were not added, when the exports were built.
- `dropped_above`: The newest post the rebuilt database holds, where the one before it held newer ones, added through the API, and this update did not ask for newer posts.

### UpdateReport.more {#UpdateReport-more}

```python
UpdateReport.more: bool
```

Whether the site may have newer posts still: the API was asked for as many
pages as one update may ask. What was added has no gap, and the next update carries
on from there.

### UpdateReport.passed_over {#UpdateReport-passed_over}

```python
UpdateReport.passed_over: bool
```

Whether a stop at that limit may have passed newer posts over for good. Read
upward from the newest post held, it has not. A site that can't be read so is
read newest first, or in an order of its own: newer posts may lie past where it
stopped, and the next update, which keeps only posts above the newest held, does
not go back for them.

### UpdateReport.as_dict {#UpdateReport-as_dict}

```python
UpdateReport.as_dict() -> dict[str, Any]
```

The report as plain values, for JSON.

### UpdateReport.describe {#UpdateReport-describe}

```python
UpdateReport.describe() -> str
```

What happened, as the lines the command prints.

Source: [`boorulab/api/update.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/api/update.py)
