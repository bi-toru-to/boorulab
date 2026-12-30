---
type: explanation
version: 0.1.1
owner: bi-toru-to
---

# Design decisions

The choices that are hard to undo once people build on them: what BooruLab does, why, what
else was weighed, and what would make it worth choosing again. Each entry describes
BooruLab as it is. When a choice changes, its entry is rewritten to say what is now true.

## D1. Keep a local copy of the catalogue, rather than search the site

- **Chosen:** a library that keeps a local copy of a site's whole catalogue (posts, tags,
  pools, aliases) and answers questions about it, with saving as one thing it does. The
  copy is built from the site's published exports where it has them (e621), and walked
  from its API where it doesn't (Danbooru, Safebooru, Gelbooru). `boorulab db update`
  brings it up to date, using whatever the site offers (D17).
- **Why:** a tool that searches the site and fetches what comes back inherits the site's
  search. That means a few tags at a time on Danbooru's free accounts, and at most 750
  pages on e621. Such a search has no set operations, no count or size before
  downloading, and no "what changed since last time". A local catalogue removes every one
  of those limits at once, and a question asked of it costs the site nothing.
- **Weighed:** fetching what the site's search returns, as most downloaders do (every
  limit above); a hosted index shared by many users (see D12).
- **Revisit:** if a site's API stops letting its catalogue be walked at a polite pace, or
  a catalogue grows past what one computer's disk holds.

## D2. A local Parquet database, one schema for every site

- **Chosen:** each site's catalogue built into Parquet files under `db/`, the posts table
  split into score-ordered parts, all in one canonical schema (`boorulab/schema.py`).
- **Why:** a query reads a few columns of millions of rows, and a columnar file reads only
  those. Score-ordered parts let a score or rating filter skip whole files from their
  statistics. Counting `score:>=100` over 6 million posts takes 21 ms at 4 threads
  ([measured.md](measured.md) says how). The files are open: polars, pandas, DuckDB or a
  spreadsheet read them without BooruLab. One schema means a query or a collection works
  on any site.
- **Weighed:** SQLite (row storage: a scan of one column reads every row; not measured
  here); DuckDB's own file (one more engine and format to depend on); a schema per site
  (every feature written per site).
- **Revisit:** if many processes must write one database at once, or a site's data stops
  fitting the canonical schema with optional columns and extra tables.

## D3. polars as the query engine

- **Chosen:** polars lazy frames for every query, build and save.
- **Why:** lazy scans push filters into the Parquet reader, stream where they can, and
  hold memory to what a query selects. Over 6 million posts at 4 threads that is a peak of
  0.62 GB ([measured.md](measured.md)), and `--threads` bounds it further. Expressions
  compose, so a filter is a registered function returning one.
- **Weighed:** pandas (eager: the table would be read whole); DuckDB (SQL strings, a
  second dialect for filters to compose in).
- **Its version:** one patch line, `polars~=2.1.0` in `pyproject.toml`, and 2.1.0 exactly
  in the portable zip's lock. What installs is then what the tests ran on and what
  [measured.md](measured.md) measured. And on Windows, Smart App Control blocks the
  unsigned files of some polars versions and not of others, which no version number
  predicts. 1.42.1 and 2.2.0 are blocked; 1.43.2 to 2.1.0 load.
  - Weighed: any newer version (`>=`): a fresh install would take 2.2.0, blocked and
    unmeasured. An older line that also loads, such as 1.44: it gives up fixes and gains
    nothing.
- **Revisit:** if polars' API breaks often across versions, or if memory per query must
  fall below what lazy scans give. The version: when polars signs its Windows files, or a
  fix or feature needs a newer line. Then the requirement, the lock and the measured
  figures move together, after the new files have loaded with Smart App Control on.
  One reason is known already: on Linux, 2.2.0 ran the ten searches of
  [measured.md](measured.md) in 100 s at a peak of 1.0 GB, against 163–165 s and 1.20–1.21 GB.

## D4. The public API: registries, and operations by name

- **Chosen:** filters, steps, attributes, tag operations, sites, tools for language models
  and more are entries in registries. The app, the language-model tools and the command
  line call named operations with JSON in and out (`boorulab.operations`), each with a
  JSON Schema for its input.
- **Why:** one feature is one registration, and every front end gets it. A GUI builds its
  form from the schema, an agent its tool, a script its call, with no edit elsewhere.
- **Weighed:** hand-written endpoints per front end (each feature written several times).
- **Revisit:** if operations need streaming results or partial answers that JSON in and
  out cannot carry. Jobs and the event socket carry progress.
- **What is stable:** the names `from boorulab import ...` gives, and the registries they
  add to, keep their signatures within a minor version. The names a script imports from a
  module of the library may change in any version, and a name that starts with `_` is
  private. The [Python library reference](reference/python/index.md#stable) says which names
  are which.

## D5. The command line

- **Chosen:** `boorulab` with subcommands (`db`, `query`, `get`, `run`, `api`, `app` and
  the rest), built with the standard library's `argparse` and named as the library is.
  `boorulab call` reaches any operation.
- **Why:** no third-party dependency for the entry point, and every flag documented by
  its own help. `call` means the command line never falls behind the operations.
- **Weighed:** click or typer (nicer to write; one more dependency on every install).
- **Revisit:** if the command tree needs shell completion or plugins that argparse makes
  awkward.

## D6. Kept files: JSON and Parquet, each saying its format

- **Chosen:**
  - Collections, settings, saved searches, the list of databases and build records are
    JSON or TOML, and ledgers are Parquet.
  - Each has a `format_version` (`boorulab/formats.py`). A change an older BooruLab
    can't read raises that number.
  - A file from a newer BooruLab is refused in words, never misread or overwritten.
  - Every write is whole: a temporary file, then a rename.
  - A ledger is locked while it is changed (`boorulab/file_lock.py`), so saves that run at
    the same time, in one BooruLab or two, keep each other's rows. When two programs save
    any other file, the later one replaces what the earlier one saved.
- **Why:** these files are the user's own work, and nothing can rebuild them. Files a
  person can read, back up and hand to someone else, and that an older BooruLab will not
  damage, keep that work safe. A number raised only when an older release can't read the
  file means an upgrade never locks out a version that would have read it.
  - Only ledgers are locked, because only they are added to by work that runs for hours,
    several at a time. A setting or a collection is changed by one person at a screen.
- **Weighed:** one SQLite file for all state (atomic, but opaque to a person and harder to
  hand over a single collection); raising the number with every change (an older release
  would refuse files it reads correctly).
- **Revisit:** if two programs must edit the same settings, collection or list at the same
  time.

## D7. Extensions: Python, given the same registries

- **Chosen:** an extension is a Python package (an entry point, or a folder in the config
  folder's `extensions/`) that registers into the library's registries. It may open
  registries of its own (contribution points). `extension_api.API_VERSION` says which API
  it was written for, and one that fails is reported and rolled back.
- **Why:** an extension can do anything a built-in feature does, so a feature can start
  as one, and a need for one person's use stays out of the core.
- **Weighed:** a sandboxed plugin language (much less capable); no extensions (every
  feature in the core).
- **Revisit:** if extensions from strangers become common: they run with the user's
  rights, as any Python package does (SECURITY.md).

## D8. A front end with no third-party JavaScript and no build step

- **Chosen:** plain ES modules served as they are, styled by design tokens.
- **Why:** nothing to install or audit for the page, no supply chain behind it, and the
  served files are the source an extension's web part builds on (`app.ui`).
- **Weighed:** a framework with a bundler (faster to write some screens; a toolchain and
  a dependency tree for every release).
- **Revisit:** if the page grows past what plain modules keep manageable.

## D9. The local server's security model

- **Chosen:**
  - The app listens on 127.0.0.1 only.
  - Every call and the event socket need a token made for that run, which only a page
    served by the app, or a program reading the app's own file, can get.
  - The Host must name this computer and the app's port, and a browser's Origin must be
    the app's own or one it allowed.
  - A strict Content Security Policy runs only the app's own scripts, and framing and
    other sites' reads are refused. API keys never reach the page (SECURITY.md).
- **Why:** "only on loopback" is not enough on its own. Any web page the user visits can
  send requests to localhost, and DNS rebinding can make a site's name point there.
- **Weighed:** no checks (open to those pages); a login (needless for one user on their
  own computer).
- **Revisit:** if the app is ever served to another computer, which D12 rules out.

## D10. Sites as data

- **Chosen:** a site is a profile, JSON in the sites folder or a module. It says how the
  site's exports and API map onto the schema, with its words (ratings, categories) and
  file links. Its parsers are picked by name from a registry. Danbooru, Safebooru, e621
  and Gelbooru are profiles like any other; Safebooru's is data alone, with no hook.
- **Why:** another booru is a file, not a library edit. A profile from someone else runs
  no code, as its parsers are only those already registered.
- **Weighed:** a Python class per site (more power, and code to trust in every profile).
- **Revisit:** if a site's data needs parsing no registered parser does. A site module,
  which the user installs on purpose, is the way in for that: it may add the four Python
  hooks a profile can't hold. [Add a site](sites/add-a-site.md) shows both.

## D11. Saving several sites: one save per site, into one folder

- **Chosen:** a save from several sites, and a collection batch that searches them, is one
  ordinary save per site, all into one folder.
  - Each picture comes from the first site, in the order the user set in **+ Sites**, that
    has it. The same picture is the same md5.
  - Or, when the user chooses, from the post another rule prefers: the most tags, the
    highest score, the most favourites, or a rule an extension adds. The order settles a
    tie, and the grid uses the same rule as the save.
  - Which pictures are shown and saved is a combine rule over which sites have each one:
    on any, on every one, only on the first, on at least N, or a rule an extension adds.
    Any rule but "any" needs every site's whole selection, so its grid pages are cut from
    the save's own match, kept while the search is the same.
  - A search's shaping steps and its best N run once on the merged selection. Tags are
    matched by name and category, and ratings by meaning. The app, the operations and the
    language-model tools do this unless **Shape them together** is unticked. Then each
    site's selection is shaped on its own. Steps on one site's pools stay per site.
  - A batch in a collection file says which of the two it uses. One that doesn't say is
    shaped per site, and the app writes the choice into every batch it adds.
  - The grid of a several-site search shows the save's own posts in its order. A site is
    asked for a page's worth only where that can give the merged rows. A search with
    steps or a best N is paged from the save's match instead, since what a site keeps of
    it comes in the site's own order.
  - A picture two sites select is shown as the post of the site the save takes it from.
    That site's copy is looked up only where it may be further down than the rows read.
  - Each site's part uses that site's tags, file name checks and download rules, and keeps
    its record with that site.
  - A picture the folder already holds, by md5 in any of the sites' records, is left out,
    whatever the order.
  - File names are chosen across all the sites at once. A name two sites' posts would
    share gets each one's database name (or the ending the user sets), and a file already
    at a name is checked by md5 before it is kept.
  - Another site holding the same picture can write its own tag file beside it.
- **Why:**
  - Every rule of a one-site save keeps working unchanged, including the record that saves
    nothing twice and the History screen.
  - The grid and the save agree on every picture: scrolling shows each post the save
    would take once, in the save's order, with none skipped.
  - Shaping together reads a step as people say it. "At most 3 per artist" over two sites
    means three in all, while per site it would give up to six.
  - No kept file needs a format of its own for several sites.
- **Weighed:**
  - Saving one site at a time: the same picture saved twice, and "on every one" or "only
    on the first" can't be kept in a collection.
  - One record shared by all sites, keyed by md5: two owners of one fact, and a new
    format for every record.
  - A temporary combined database: each site's tags and categories are its own, and memory
    would suffer.
  - A collection per site: the same faults as saving one site at a time.
  - Paging each site on its own and merging the pages: once steps cut a site's
    selection, a scrolled grid repeats some pictures and skips others.
- **Revisit:**
  - if a record has to be shared across sites;
  - if pictures must be matched by more than their md5, such as resized copies;
  - if the extra memory of matching across sites matters. It is measured at about 100 MB
    for a million posts across two sites ([measured](measured.md#saving-from-several-sites)).

## D12. On one computer, for one person, reading only from sites

- **Chosen:** BooruLab runs on the user's own computer for that user alone. It reads from
  sites and never writes to them: no upload, tag edit, vote or favourite. It keeps to
  each site's rate limits, sends a site nothing before the time it named to come back
  (`boorulab/site_waits.py`), and fetches only what the user's account may see. What it
  leaves out is listed in [What BooruLab doesn't do](features/not-included.md).
- **Why:**
  - One person's catalogue, settings and saved files need no accounts, no server to run
    and no one else's hardware.
  - Nothing BooruLab does can change the user's standing on a site, and a fault can't
    act on their account.
  - A site that is asked politely and only for what it offers has no reason to block it.
- **Weighed:**
  - A hosted service for many users: accounts, a server someone pays for, and everyone's
    queries and saved files in one place.
  - Writing back to sites: the site's own pages do that better, and a mistake there would
    be made with the user's account.
  - Keeping the times sites named in a file, so that a second BooruLab, or one started
    again, knows of them: a site that names a far too long time by mistake would then shut
    the user out, and starting BooruLab again wouldn't help. They are kept in memory
    instead, for a day at most.
- **Revisit:** if BooruLab is ever to serve more than one person. D9's security model
  and D6's whole-file writes would have to change first.

## D13. The portable zip updates itself in place

- **Chosen:**
  - The Windows portable zip is named `boorulab-windows-portable.zip` in every release, and
    its folder inside is `BooruLab`, so a link to the latest one never changes.
  - It updates in two halves. First the latest release is downloaded from GitHub only, over
    https, checked against the release's `SHA256SUMS`, and unpacked beside the running copy.
    Then, once BooruLab has closed, `update.bat` swaps the folder's `python` and its top files
    for the new ones, checks the new Python starts, and puts the old ones back if not.
  - Nothing is asked of GitHub until the user opens Update BooruLab or runs `update.bat`.
  - Other installs (pipx, uv, a clone) are told their commands, not updated.
- **Why:**
  - A running Python can't replace its own files on Windows, so the swap waits for it to close.
  - The kept data (settings, keys, collections, databases) is outside the folder, so a swap
    of the folder can't lose it.
  - A fixed name is what lets the README link straight to the download.
- **Weighed:**
  - Unpacking the new version into a second folder beside the old: safe, but every update
    would leave the user a new folder and new shortcuts.
  - Checking for updates at start-up: convenient, but BooruLab would then contact a server
    nobody asked it to.
  - Signing the zip: the checksums come from the same release, so they catch a damaged
    download but not a release that was itself replaced. Signing would, at the cost of a
    key to keep.
- **Revisit:**
  - if releases are signed, or GitHub's attestations can be checked without extra software;
  - if the portable zip is offered for another system.

## D14. API keys: never in a file BooruLab writes, unless there is no keychain

- **Chosen:** a site's login and API key are read, when a request needs them, from the
  first of these that has them (`boorulab/credentials.py`):
  - a credentials object given in code;
  - the environment (`BOORULAB_<SITE>_LOGIN`, `BOORULAB_<SITE>_API_KEY`);
  - the operating system's keychain, through the optional `keyring` package, which
    `boorulab auth set` writes to;
  - `credentials.toml` in the config folder, in plain text, used only where there is no
    keychain and said so whenever it is written.

  A key never appears in profiles, site files, workspaces, reports, events, error messages
  or arguments. It is sent only to the API address it was stored for, which is kept
  with it (`api_host`). A key stored without one (from before addresses were kept, or in
  the environment) is for the built-in site's own address when the name is a built-in's,
  and otherwise for whatever address the site has. A site's key is kept in one place:
  storing it in the keychain removes the file's copy, and storing it in the file removes
  the keychain's.
- **Why:** on Danbooru and e621 an API key can do anything the account can, so it is a
  password. The keychain keeps it encrypted for the user's login alone. The environment
  serves scripts and scheduled jobs, which no one is there to answer a prompt for.
  - The address is kept because a key is filed under a site's name, and a site profile,
    which D10 lets anyone send as data, can take a built-in's name and give it another
    API address. Without the address, the built-in's key went there.
  - A key stored without an address is bound to the built-in's address, not refused,
    because the rubric's first quality driver is that saved files stay valid, and the
    credentials file is kept state. Every key stored before keeps working where it was
    meant to go, and only a key someone moved to another address has to be stored again.
  - One place per key, because the keychain is read before the file. A key stored in the
    file behind an older keychain entry was never used, and a key moved into the
    keychain left its plain-text copy behind.
  - A keychain that is locked, or locks part-way, is an error, and BooruLab does not turn
    to the file by itself: that would write a password in plain text without being asked.
    The older key is taken out first and the new one written last, so whatever stops in
    between leaves a whole key or none, never one beside another account's login or
    another address.
  - Where `keyring` finds two keychains, such as KWallet beside the Secret Service, each is
    read, written and cleared by itself. `keyring` looks up every entry wherever it is, and
    could give the login from one with the key from the other.
- **Weighed:** the key in the settings file (plain text, and copied wherever the settings
  are backed up or shared); asking for it every run (no scheduled jobs). Refusing a site
  file of a built-in's name (it would also refuse a user's own mirror or fix); keys filed
  under the address alone (a site's key would no longer follow its name in `auth show`,
  the environment or the app).
- **Revisit:** if a supported system commonly has no keychain `keyring` can reach.

## D15. Images: libvips, as an optional part

- **Chosen:** resizing and conversion use libvips through `pyvips`, installed with the
  `images` extra (`boorulab/images.py`). Saving originals, querying and the rest need no
  image library.
- **Why:** a saved picture should lose nothing it doesn't have to.
  - A 16-bit picture stays 16-bit, and transparency is resized with premultiplied alpha.
  - The colour profile is kept, and resampling can run in linear light.
  - Every frame of an animation is kept, and a file needing no work can be copied byte
    for byte rather than encoded again.
  - libvips works on a picture in pieces, so a large one doesn't need its whole size in
    memory.
  - It is optional, so a library that can't load costs only what needs it. Windows'
    Smart App Control blocks libvips' unsigned file on a PC where it is on. There,
    searching, databases and saving still work, and resizing says it can't start.
- **Weighed:** Pillow (no 16-bit colour modes, so 16-bit colour pictures would be cut to
  8 bits); OpenCV (its usual read drops transparency, 16 bits and colour profiles).
- **Revisit:** if libvips' ready-built packages stop covering a supported system, or a
  library as faithful that Smart App Control lets run becomes available.

## D16. A theme's fonts and pictures come from the themes folder, not the web

- **Chosen:** a theme is a CSS file in the themes folder, and the fonts and pictures it
  names are files beside it (or in a folder under it), served by the app. The Content
  Security Policy keeps styles and fonts to the app's own address, so a theme that
  imports a font from the web (`@import` of a Google Fonts stylesheet, say) is refused,
  and the browser goes down the theme's own `font-family` list instead.
- **Why:**
  - The only places BooruLab contacts are the sites the user chose. A web font would be
    fetched each time the app opens, telling its host the user's address and when.
  - The policy is the same for every page. Letting styles and fonts load from any web
    address would let them load from anywhere, including from markup that site-supplied
    text might one day smuggle into a page (D9).
  - A font file in the themes folder works offline and loads at once. The font's own
    licence says whether it may be passed on with the theme.
- **Weighed:** allowing `https:` for styles and fonts (the wider policy above); allowing
  Google Fonts' two hosts alone (one company named in the policy, and the same report of
  each start to it); fetching a web font once and keeping it in the themes folder (a
  download nobody chose at the moment it happens, for what copying one file does).
- **Revisit:** if many people want web fonts and copying a file proves a real obstacle;
  a one-time download the user starts would then be weighed again.

## D17. A site's exports are downloaded on request, from the list the site gives

- **Chosen:**
  - A site's profile says where the site lists its export files (`export_list`). Where it
    does, `boorulab db download` and the app's **Build from a site's exports…** download
    them and build, and `boorulab db update` and **Update…** bring a database up to date:
    the newer export files, a build of what changed, then the tags and details of newer
    posts through the site's API.
  - Nothing is asked of a site until the user runs one of them.
  - The list is read as untrusted data. Only tables the profile reads are taken, a file is
    saved under a name BooruLab makes, its address must be https on the list's host or one
    the profile names, and it is checked against the size and checksum listed.
  - Every text says what is downloaded: export files, which hold each post's tags and
    details as of a date, and no images or videos.
- **Why:**
  - Downloading by hand was the first step of every use, and the one most likely to go
    wrong: the wrong files, an old file beside a new one, a download cut short.
  - A list a site gives as data stays readable when its pages change. An earlier
    downloader read the export page itself, and broke with its layout and its redirects.
  - Exports are up to a day old, so an update that stopped at them would never reach the
    newest posts. One action that uses whatever the site offers needs no choice from the
    user, and names no site.
- **Weighed:**
  - Keeping it by hand only: nothing to maintain, and the first step stays the hardest.
  - Downloading when a database is found to be old: convenient, but 2 GB and a request to
    a site that nobody asked for.
  - An extension for one site: every later site with a list would need its own.
  - Reading the site's export page where there is no list: the approach that broke before.
- **Revisit:**
  - if a site lists its exports in a form a profile can't describe, a profile would then
    name a function that reads it;
  - if a site publishes what changed since a date, an update could take that in place
    of whole files.
