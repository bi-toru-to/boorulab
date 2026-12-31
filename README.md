<div align="center">

<h1><img src="boorulab/gui/static/icon.svg" width="36" height="36" align="absmiddle" alt=""> BooruLab</h1>

**Powerful, feature-rich search for your favourite boorus: ask a whole catalogue anything in
seconds, see exactly what you'll get before you download, and save it the way you like.**

**[Download for Windows](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip)** · [Install on macOS or Linux](#install) · [Quick start](#quick-start) · [Every feature](https://bi-toru-to.github.io/boorulab/features/)

Windows, macOS and Linux · English, [日本語](README.ja.md), [简体中文](README.zh-Hans.md) and [Русский](README.ru.md) · Apache-2.0

<p><img src="docs/images/showcase.webp" width="100%" alt="A 30-second animation of BooruLab, drawn as a wireframe: a search is typed as on the site and the count drops from 6,109,433 posts to 671; the Funnel shows what each filter removed; the Save dialog puts each post in a folder per artist with a tag file beside it; and a collection is run again to fetch only what is new"></p>

BooruLab in 30 seconds: search a whole catalogue, see what each filter removed, save, and
fetch only what is new.

</div>

BooruLab keeps a local copy of a booru's metadata (every post, tag, pool and alias) and
answers questions about it on your own computer. It is an app in your browser, a command
line and a Python library.

<table>
  <tr><td width="1012"><b>Ask anything</b><br>Any number of tags, over the whole catalogue. In millions of posts, a tag search is counted in about two seconds (<a href="docs/measured.md">how that was measured</a>).</td></tr>
  <tr><td width="1012"><b>See it first</b><br>How many posts a search finds, what each filter removed and how much disk it will take, before a single file is fetched.</td></tr>
  <tr><td width="1012"><b>Save it your way</b><br>Named by artist or date, resized, with a tag file (a text file of its tags) beside each image.</td></tr>
  <tr><td width="1012"><b>Keep it current</b><br>Run a collection again and it fetches only what is new. Files already in its folder are not fetched again.</td></tr>
</table>

To start, [install it](#install), then follow the [Quick start](#quick-start); its first step
tries BooruLab with nothing to download. Words BooruLab uses in a sense of its own are
explained in [Words used here](#words-used-here).

<div align="center">

**Contents**

[Features](#features) · [What to expect](#what-to-expect) · [Install](#install) ·
[Quick start](#quick-start) · [Sites and accounts](#sites-and-accounts) · [ComfyUI](#comfyui) ·
[Language models](#language-models) · [Extensions](#extensions) · [Languages](#languages) ·
[Your data](#your-data) · [Backing up](#backing-up) ·
[Upgrading and uninstalling](#upgrading-and-uninstalling) ·
[Environment variables](#environment-variables) · [Words used here](#words-used-here) ·
[Problems and questions](#problems-and-questions) · [License](#license)

</div>

## Features

The highlights; the [feature catalogue](https://bi-toru-to.github.io/boorulab/features/) has every one, each with where to use it.

### Search

<img src="docs/images/workbench.webp" align="right" width="48%" alt="The Workbench: the search and its filters on the left, labelled thumbnails in the middle, and on the right the funnel of what each filter removed and the tags the posts share">

- The booru search you already know: tags, `-exclusions`, `a | b`, wildcards, `order:score`
- No site limits: any number of tags, every page, the whole catalogue offline
- Ranges on score, favourites, file size, resolution, aspect ratio, duration and date
- Pools, and set operations between searches and lists
- The posts you already have on disk, found by their files: search them, or leave them out
- Your own search aliases, and a blacklist every search leaves out
- A site searched live through its API (its interface for programs), with nothing to download first
- Several sites in one grid, each picture once, and saved that way into one folder

[Every search feature](https://bi-toru-to.github.io/boorulab/features/search/) · [Sites and databases](https://bi-toru-to.github.io/boorulab/features/sites/)

<br clear="right">

### See it before you save it

<img src="docs/images/stats.webp" align="right" width="48%" alt="Stats for a search: 459 posts and 690 MB, by rating, media, file type, score and upload date">

- The count as you type
- What each filter removed, step by step
- The tags that go with any selection, and how often
- Thumbnail galleries, labelled as you choose
- A dry run of a whole collection: how many posts, how much disk, which folders

[More about seeing before saving](https://bi-toru-to.github.io/boorulab/features/see-before-saving/)

<br clear="right">

### Save

<img src="docs/images/save.webp" align="right" width="48%" alt="The Save dialog: a folder per artist and a tag file beside each image, with the first posts shown as they would be saved">

- Folders and file names from any post attribute: `{artist}/{date:%Y-%m}_{id}`
- A tag file beside each image, its categories in your order
- Faithful resizing and conversion with libvips
- Caps per artist or character, the top N percent, seeded random samples
- Files already in the folder are not fetched again, and a stopped save picks up where
  it left off
- Every original checked against the site's md5
- A save your disk cannot hold is refused before it starts

[Every save feature](https://bi-toru-to.github.io/boorulab/features/save/)

<br clear="right">

### Keep it current

<img src="docs/images/collections.webp" align="right" width="48%" alt="A collection of three batches, each with its search, how many posts, their size and its folder">

- Collections: saved searches and folders that fetch only what is new since last time
- A history of each saved folder: what was wanted, and what landed

[More about collections](https://bi-toru-to.github.io/boorulab/features/keep-current/)

<br clear="right">

### Make it yours

- An app in your browser, a command line, and a Python library
- Popular boorus built in, and any other added with a site profile (a file, not code)
- Six themes: light, dark, high contrast, Parchment, Saffron and Blueprint; or add your own
- Layouts you save, shortcuts you choose
- English, Japanese, Simplified Chinese and Russian
- ComfyUI nodes, and tools for language models
- [Extensions](#extensions) for videos, similar pictures, and more

[The app, the command line and the library](https://bi-toru-to.github.io/boorulab/features/app/)

<img src="docs/images/themes.webp" width="100%" alt="An animation of BooruLab's window showing one search, swiped from theme to theme, each named as it shows: Light, Parchment, Saffron, Blueprint, Dark and High contrast">

## What to expect

- Once BooruLab has built its copy of a site's catalogue, searching it needs no connection
  and puts no load on the site.
- It saves ordinary picture and text files, which any viewer or program opens and which
  stay usable without BooruLab.
- It runs on one ordinary computer, with no server or account of its own.
  [Install](#install) says how much disk and memory a large booru takes.

It does not upload, edit or vote on a site, run in the cloud or for several people at once,
or find images similar to a picture across the whole catalogue. The reasons behind its
larger choices are in [docs/decisions.md](docs/decisions.md).

## Install

<!-- --8<-- [start:install] -->
BooruLab is one Python tool, which gives you the `boorulab` command and its local web app.
It runs on Windows, macOS and Linux, and every change is tested on all three with Python
3.11 and 3.14.

**Which way to choose.** On Windows, the portable zip is the recommended way. You download
it, unzip it and double-click, with nothing to install first, and the app updates itself
from its Help menu. Its steps are under "Windows portable zip", further down. On macOS and Linux, or
if you want the `boorulab` command in your terminal, follow the steps here.

You need:

- Python 3.11 or newer. `python --version` says which you have (`python3 --version` on
  macOS and Linux).
- [pipx](https://pipx.pypa.io/) or [uv](https://docs.astral.sh/uv/), which install a Python
  program in a folder of its own. Each one's page says how to install it.
- [git](https://git-scm.com/), to get the code.
- Disk space to keep a whole catalogue. For a large booru, that is about 11 GB free
  before you start, which BooruLab checks: its 2 GB of exports (the files a site publishes
  of every post's tags and details) and room for the build. Afterwards, about 3 GB stays
  in use if you keep the exports
  ([details](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md#disk)).
- Memory: about 2.5 GB free while a large booru's database builds (about 2 GB with
  `--threads 1`). A search of it afterwards takes under 1 GB.

1. Get the code. This makes a folder named `boorulab` in the folder your terminal is in:

   ```bash
   git clone https://github.com/bi-toru-to/boorulab
   ```

   Git prints `Cloning into 'boorulab'...` and a few lines of progress.

2. Go into that folder:

   ```bash
   cd boorulab
   ```

   Nothing is printed. The folder you are in now holds this README and `pyproject.toml`.

3. Install BooruLab from it, with pipx or with uv:

   ```bash
   pipx install ".[images,keyring]"
   ```

   ```bash
   uv tool install ".[images,keyring]"
   ```

   pipx ends by listing `boorulab` among the apps it installed, and uv prints
   `Installed 1 executable: boorulab`. The `.` is the folder you are in. `images` adds
   resizing and converting images, and brings libvips, the image library, with it, so
   there is nothing else to install. `keyring` keeps API keys (the keys a site account
   gives programs) in your system keychain. Without it, they are kept as plain text in a
   file in the config folder.

4. Open a new terminal and check that the command is there:

   ```bash
   boorulab --help
   ```

   You see `usage: boorulab` and a list of commands. If the terminal says the command is
   not found, run `pipx ensurepath` (or `uv tool update-shell`), then open a new terminal
   and try again.

**Next:** the [Quick start](https://github.com/bi-toru-to/boorulab/blob/main/README.md#quick-start)
builds a database and saves your first posts.

### Using it from Python

Step 3 puts the `boorulab` command in a folder of its own, where your own scripts can't
reach it, so `import boorulab` in a script ends in `ModuleNotFoundError`. A script needs
BooruLab installed in the Python that runs it, and there are two ways to do that. Run
either one in the folder that holds your script (here `forest.py`), and put the path of the
`boorulab` folder you cloned in place of `path/to/boorulab`. Keep a `/` in that path, such
as `./boorulab` for a folder beside the script, because a bare `boorulab[images]` is read as
the name of a package to download, not as your folder.

With uv there is nothing to set up. This runs the script with BooruLab beside it, and gets
a new enough Python if yours is older:

```bash
uv run --no-project --with "path/to/boorulab[images]" forest.py
```

The first time, uv lists what it installs. Then you see what your script prints.

Or use a virtual environment, a folder named `.venv` that holds a Python of its own.

1. Make it (`python3` on macOS and Linux):

   ```bash
   python -m venv .venv
   ```

   Nothing is printed. A folder named `.venv` is now beside your script.

2. Install BooruLab into it. On Windows:

   ```bash
   .venv\Scripts\python -m pip install "path/to/boorulab[images,keyring]"
   ```

   On macOS and Linux:

   ```bash
   .venv/bin/python -m pip install "path/to/boorulab[images,keyring]"
   ```

   pip's last line starts with `Successfully installed`. A notice that a newer pip is out
   may follow it. You can ignore it.

3. Run your script with that Python. On Windows:

   ```bash
   .venv\Scripts\python forest.py
   ```

   On macOS and Linux:

   ```bash
   .venv/bin/python forest.py
   ```

   You see what your script prints. You need steps 1 and 2 only once.

### Windows portable zip

This is for Windows without Python. The zip has its own Python and everything BooruLab needs.

1. [Download the latest portable zip](https://github.com/bi-toru-to/boorulab/releases/latest/download/boorulab-windows-portable.zip), or choose a version on the
   [releases page](https://github.com/bi-toru-to/boorulab/releases).
2. Check it: the release's `SHA256SUMS` lists the zip's checksum, and PowerShell shows
   your copy's checksum with `Get-FileHash boorulab-windows-portable.zip`. The two must
   match. `start.bat` runs the Python in the zip, so take the zip only from the releases
   page.
3. Unzip it anywhere. It makes a folder named `BooruLab`.
4. Double-click `start.bat` in the `BooruLab` folder. The app opens in your browser, and
   closing the window stops it. Windows may ask a question first, or block the file. "If
   Windows asks first, or blocks it", below, says why and what to do.

To update it, use Help > **Update BooruLab…** in the app, or close BooruLab and
double-click `update.bat`. Either downloads the latest release, checks it against the
release's checksums, and puts it in the folder. Then it starts the new version's Python
once, to check it runs, and keeps the version you had if it doesn't. Your settings, keys,
collections and databases are kept elsewhere and aren't touched.

### If Windows asks first, or blocks it

BooruLab's files are not signed. Signing takes a certificate bought from a company that
Windows trusts, and this project has none yet, so Windows can't say who published them. It
treats them as it treats any program it doesn't know:

- **"The publisher could not be verified. Are you sure you want to run this software?"**
  Windows asks this when `start.bat` came from a downloaded zip. Choose **Run**.
- **"An Application Control policy has blocked this file."** This is Smart App Control.
  Where it is on, it runs only programs that are signed or that Microsoft's service already
  knows, and it blocks a `start.bat` from a downloaded zip. To unblock it, right-click the
  zip, choose **Properties**, tick **Unblock**, choose **OK**, and unzip it again. The new
  `start.bat` runs.

  Smart App Control also blocks the `boorulab` command that pipx and uv make. BooruLab
  can't change that, and doesn't ask you to turn Smart App Control off, so on such a PC use
  the portable zip. Smart App Control also blocks some versions of polars, the table
  library BooruLab is built on, so the zip ships polars 2.1.0, a version it lets run. An
  install with pipx or uv takes the newest 2.1 release. One file of the zip is still
  blocked, the image library's. Searching, databases and saving work, but resizing and
  converting images say that they can't start. To use those too, install BooruLab in
  Windows Subsystem for Linux by the steps for Linux, since Smart App Control doesn't
  cover it.

Neither message means that Windows found something wrong in the file. It shows them for
any unsigned program it doesn't know. You can check three things yourself: the zip's
checksum (step 2 of the zip's steps), the code, which is all in this repository, and
[SECURITY.md](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md), which says what
BooruLab keeps on your computer and what it connects to.

The zip is built from this repository by
[`scripts/build_portable.py`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/build_portable.py), and every library in it is pinned by its hash in
[`scripts/portable.lock`](https://github.com/bi-toru-to/boorulab/blob/main/scripts/portable.lock). You can run that build yourself, on Windows with Python 3.14.
A zip you build has a different checksum from the release's, because a zip records when each
of its files was written.

**Working on the code**: [CONTRIBUTING.md](https://github.com/bi-toru-to/boorulab/blob/main/CONTRIBUTING.md) says how to set it up.

<!-- --8<-- [end:install] -->

## Quick start

<!-- --8<-- [start:quick-start] -->
**Try it first, with nothing to download.** Start the app:

```bash
boorulab app
```

It opens in your browser but runs only on your computer. Ctrl+C in the terminal stops it.
With no database yet, it opens on **Sources**, the screen that lists what you can search, and
offers **Search Safebooru now**. One click searches Safebooru live, through its API, with no
account. This needs an internet connection.

Then keep a whole catalogue on your disk, where BooruLab answers every search. A **workspace** is
the folder that holds a site's export files. BooruLab builds the database there, in `db/`, and
keeps that workspace's saved searches, collections and records of what was saved beside it.
The database holds each post's tags and details, not its image or video, which are
downloaded only when you save posts. Apart from downloading about 2 GB of exports, the steps
below take a little over 5 minutes, nearly all of it to build the database.

Open a terminal in the folder where you want to keep it, and run every command below from
there. Step 1 makes `my_workspace` inside that folder, and every other folder or file
the commands name (`saved/forest`, `forest.json`) goes there too, beside `my_workspace`
rather than in it.

1. **Build a booru's database.** One command asks e621 for the list of its export files,
   downloads them into a new folder named `my_workspace`, builds the database from them,
   and then adds the tags and details of the posts uploaded since the exports were
   written, through e621's API:

   ```bash
   boorulab db download --root my_workspace --build --topup
   ```

   It downloads about 2 GB of export files, each checked against the checksum e621 lists
   for it, and no images or videos. Stopped partway, the same command carries on from
   where it was. With `--dry-run` it only shows the files, their sizes and dates and the
   room needed. It reports each table as it builds it, and ends like this:

   ```text
   downloaded … export files, … GB, into …my_workspace
   built: …
   …
   added the tags and details of … newer posts, as they are now
   A database holds each post's tags and details as they were on …. It holds no images or videos: those are downloaded only when you save posts.
   ```

   `my_workspace` now has a `db` folder. Once the export files are downloaded, the build
   is the longest step. With 4 threads, it took about 5 minutes on e621's whole
   export (6 million posts) and used at most 2.5 GB of memory
   ([how that was measured](https://github.com/bi-toru-to/boorulab/blob/main/docs/measured.md)).
   This command uses every thread your processor has, so yours may be faster and use more
   memory.

   If it stops with `not enough free space for …: need about … GB`, free that much on the
   disk that holds `my_workspace`, or move the folder to a larger one, and run it again:
   what is already downloaded is kept. If the computer slows to a crawl or the build stops
   for lack of memory, build with one thread, which needs about half a gigabyte less:
   `boorulab db build --root my_workspace --threads 1`.

   To download the files yourself instead, get them from
   [e621's export page](https://e621.net/db_export/) into a folder named `my_workspace`,
   keeping their names, and run `boorulab db build --root my_workspace --threads 4`. You
   need `posts` and `tags`; `pools` and `tag_aliases` are optional.

2. **See what you have:**

   ```bash
   boorulab db status --root my_workspace
   ```

   ```text
   export files:
   posts … dated …
   tags … dated …
   …
   ready to query.
   ```

   The date is the day e621 wrote the exports. The database holds e621's tags and
   details as of that day, plus those of the newer posts that step 1 added. To bring it up
   to date later, run `boorulab db update --root my_workspace`: it downloads the current
   export files your database needs if you don't have them, builds what changed, and adds
   the tags and details of newer posts.

3. **Open the app** on it, or use the commands in steps 4 to 6:

   ```bash
   boorulab app --root my_workspace
   ```

   The app remembers the folder, so next time `boorulab app` is enough. Search as you would
   on the site (`forest -night score:>=50 order:score`). The count and what each filter
   removed update as you type, and saving shows its plan before anything is fetched.

4. **Count a search,** and see what each filter removed:

   ```bash
   boorulab query --root my_workspace --require "forest, river" --exclude night --min-score 50 --explain
   ```

   You see one line per filter: the posts left after it, and how many it removed. These
   numbers are from one e621 export; yours will differ.

   ```text
         step                             remaining    removed
      0. all posts                        6,109,433          0
      1. min_score = 50                   2,972,164  3,137,269
      2. tags require 'forest, river'           729  2,971,435
      3. tags exclude 'night'                   671         58
   ```

   **Find the tags that go with one:**

   ```bash
   boorulab tags related waterfall --root my_workspace
   ```

   You see one line per tag. `here` is the share of the posts tagged `waterfall` that also
   carry it, `site` is its share of all posts, and `lift` is how many times more common it
   is here than across the site.

   ```text
   tag                  category      here     site     lift
   …
   ```

5. **Plan a save.** With `--dry-run`, nothing is downloaded. You see how many posts, how
   much disk, and where the first files would go.

   ```bash
   boorulab get --root my_workspace --require "forest, river" --min-score 50 --top-n 200 --sort-by score_desc --out saved/forest --filename "{artist|slug}/{id}" --tag-files --dry-run
   ```

   ```text
   200 posts, 2,371.6 MB
   …
   dry run: nothing was downloaded
   ```

   Run it without `--dry-run` to save them into `saved/forest` in the folder you are in,
   with a folder per artist and a tag file (`.txt`) beside each picture. If you run it
   again, it fetches nothing that is already there: a file on disk with the right size is
   left alone. A file of another size that an earlier run didn't save is also left alone,
   and reported, since it may be a different picture.

   If it ends with `… failed; re-run to retry them`, the site or the connection dropped
   some files. Run the same command again, and it fetches only those. If it refuses with
   `not enough space for this save`, free the space it names or choose another `--out`
   folder. A save stopped with Ctrl+C carries on from where it stopped when you run it again.

6. **Make it a collection.** A **collection** is one or more batches, each with its own
   search, folder and steps, that you can run again to bring its folders up to date. On
   the command line a collection is a JSON file, which the commands call a **profile**
   (`boorulab profile`, `boorulab run`). When the file is in the workspace's `profiles/`
   folder, the app lists it under **Collections**.

   ```bash
   boorulab profile init forest.json --template starter
   ```

   This writes `forest.json` in the folder you are in, with two example batches: `forest`,
   and `sky` (its 500 best posts scoring 200 or more). Each batch is a search, written as in
   step 4. In the file, `forest`'s search is `"query": {"require": "forest"}`.

   ```text
   wrote forest.json from the 'starter' template. Edit it, then:
   ```

   See its plan as it is now, then change each batch's `query` to what you want and see the
   plan again. `boorulab schema --of collection` lists every field a profile can have.

   ```bash
   boorulab run forest.json --root my_workspace --dry-run
   ```

   ```text
   profile 'forest': 26,214 posts, 159,942.1 MB at most, in 2 batches
     forest     25,714 posts  149,953.6 MB  -> downloads/forest/forest
     sky           500 posts    9,988.5 MB  -> downloads/forest/sky
   ```

   Each batch has its own folder under `downloads/forest` (`downloads\forest` on Windows),
   in the folder you are in. The starter's `forest` batch has no limit, so on e621 it plans
   25,714 posts and 150 GB. Narrow it before you run the collection without `--dry-run`.

**For a site without exports**, or for posts newer than the last export, BooruLab fetches
posts through the site's API:

```bash
boorulab api fetch --site safebooru --require "forest, river" --limit 500 --root safebooru_workspace
```

Safebooru needs no account. A site that needs one takes your API key once, before the first
fetch.

<!-- --8<-- [start:key-warning] -->
> **Before you give BooruLab a key: treat it as a password.** It acts for your account, and
> on Danbooru and e621 it can do anything the account can. BooruLab keeps it in your system
> keychain or, where there is none, as plain text in `credentials.toml` in the config
> folder. Keep that file private, and don't share or copy it. If a key leaks, revoke it on the
> site, and the leaked key stops working
> ([If an API key leaks](https://github.com/bi-toru-to/boorulab/blob/main/SECURITY.md#if-an-api-key-leaks)).
<!-- --8<-- [end:key-warning] -->

`boorulab auth set gelbooru` asks for your login (on Gelbooru, your user id) and then the key.

The same steps work in Python. This script prints the count, then each filter's line as step
4's `--explain` does, and then saves the selection as step 5 would. A script that imports BooruLab needs it
installed where the script's Python can find it:
[Using it from Python](https://github.com/bi-toru-to/boorulab/blob/main/README.md#using-it-from-python) says how.

```python
from boorulab import Query, Workspace

ws = Workspace("my_workspace").load_db()
query = Query(require="forest, river", exclude="night", min_score=50)

print(ws.count(query))
for step in ws.explain(query):
    print(step["description"], step["rows"], step["removed"])

posts = ws.collect(query.sort("score_desc", top_n=200))
ws.download(posts, "saved/forest")
```

**Next:** the [feature catalogue](https://bi-toru-to.github.io/boorulab/features/) lists
everything else BooruLab does, each entry with where to use it, and
[the built-in sites](https://bi-toru-to.github.io/boorulab/sites/) says how to build a
database of another booru. To write scripts of your own,
[Your first script](https://bi-toru-to.github.io/boorulab/python/first-script/) goes on
from the Python sample above.

<!-- --8<-- [end:quick-start] -->

## Sites and accounts

- **Exports** are the main route: files a site publishes of every post's tags and details,
  built once and queried offline. Where a site lists its export files, as e621 does,
  `boorulab db download`, or **Build from a site's exports…** in the app, downloads them
  when you ask and never otherwise, and `boorulab db update`, or **Update…**, brings the
  database up to date. You can also download them yourself. No images or videos are in
  them.
- **APIs** cover a site without exports, and posts newer than the last export. Danbooru
  and e621 give more to an account, Safebooru answers anyone, and Gelbooru needs an
  account's key. Requests go one at a time, at the rate the site asks for.
- **API keys** are kept where `boorulab auth set` puts them: in your system keychain or,
  where there is none, in `credentials.toml` in the config folder. A key in the environment
  (`BOORULAB_<SITE>_API_KEY`) is read first. A key is never kept in a workspace, collection,
  log or command line, and never printed, and goes only to the API address it was stored
  for. [SECURITY.md](SECURITY.md) says what to do if one
  leaks, and how to report a security problem.

[The built-in sites](https://bi-toru-to.github.io/boorulab/sites/) says what each site offers
and where to make its key, how to build a database of it, and how to add another booru with a
site profile.

## ComfyUI

`comfyui/` is a node pack. Put it into ComfyUI's `custom_nodes` as `comfyui-boorulab`. Its
nodes search a database or a site's API, load the pictures, turn tags into prompts, check a
prompt, and save a collection into a folder of ComfyUI's input. Its sidebar holds the whole
app. It installs nothing into ComfyUI's Python, because it uses BooruLab's own, through the
app's server. See
[comfyui/README.md](comfyui/README.md).

## Language models

`boorulab mcp` is an MCP server. A chat app starts it, and the app's model can then count,
search and describe posts and tags, check prompts and plan saves. It only reads unless
started with `--allow-save`.

> **Before you add `--allow-save`:** the model can then save posts' images and videos to your disk. Each
> save must match a plan (how many posts, how much disk, which folder), and you are asked
> before it runs: by BooruLab where the chat app lets it ask, and otherwise by the chat
> app's own approval of the call. The save goes into the database's folder, or the folder
> you name with `--save-root DIR`, and nowhere else.

In Claude Desktop's `claude_desktop_config.json`:

```json
{"mcpServers": {"boorulab": {"command": "boorulab", "args": ["mcp"]}}}
```

In Claude Code: `claude mcp add boorulab -- boorulab mcp`.

An agent with a shell uses the same tools through `boorulab tool <name> key=value ...`, and
`boorulab tools` lists them. Saving needs `--allow-save` there too.
`boorulab skill --into ~/.claude/skills` installs the skill that teaches the agent how to use
them.

## Extensions

An extension adds a feature: a search step, a save step, a tag-file step, a panel in the app.
Fourteen extensions are published beside BooruLab, in
[boorulab-extensions](https://github.com/bi-toru-to/boorulab-extensions); its README lists
them all and says how to install one. An extension is code BooruLab runs with your rights, as
any program you install is, so install only ones you trust
([what an extension can do](https://github.com/bi-toru-to/boorulab-extensions/blob/main/SECURITY.md#what-an-extension-can-do)).
A few of them:

- `video_ffmpeg` and `video_advanced` resize and convert videos with FFmpeg, as BooruLab
  does images (mp4 or webm, H.264 to AV1, frame rate, length and sound).
- `similar_images` finds the saved pictures that look like a post, or like a picture file
  of your own.
- `smallest_format` saves each image in whichever format makes it smallest, such as PNG or
  lossless WebP.
- `one_per_pool` shows a comic among the results as one post, not forty.
- `other_names` finds a tag by its names in other languages (初音ミク finds `hatsune_miku`).

Settings > Extensions lists what each one added and can turn one off, and
`boorulab --no-extensions` runs without any. Site modules, the Python files that add a
site, are not extensions and still run. **For developers:** [Writing an
extension](docs/extending.md) says how to make one.

## Languages

The app speaks English, Japanese (日本語), Simplified Chinese (简体中文) and Russian
(Русский). It uses your system's language, or the one you choose in Settings > General >
Language. The translations were made by a language model, and Settings says so.
Corrections are welcome: [Translating BooruLab](docs/translating.md) says how to correct
one, or add a language.

This README is also in [日本語](README.ja.md), [简体中文](README.zh-Hans.md) and
[Русский](README.ru.md), translated by a language model too. The command line and the other
docs are in English only.

## Your data

BooruLab sends no telemetry. [SECURITY.md](SECURITY.md#what-boorulab-keeps-about-you) says
what it does send, and to whom, and lists everything it keeps on your computer, where, and
how to remove each. A database is a folder of Parquet files that other tools can read, as
[Reading a database with other tools](docs/sites/database-files.md) shows.

## Backing up

Only what you made yourself needs a backup. BooruLab can make everything else again.

- **Keep:** the config folder (`%APPDATA%\boorulab` on Windows, `~/.config/boorulab`
  elsewhere), and in each workspace `searches.json`, `profiles/` and `db/history/`. API
  keys kept in the system keychain are not in the config folder, so note them, or store
  them again after a restore. Where there is no keychain, the config folder's
  `credentials.toml` holds your keys as plain text. Keep the backup where only you can read
  it, or leave that file out and store the keys again after a restore.
- **Leave out:** the rest of `db/`, which is built again from the exports; `.cache/`, whose
  thumbnails are fetched again; and the saved files themselves, which are as safe as
  wherever you keep them. The ledger in `db/history/` records which posts they are.

To restore:

> **Warning: step 1 replaces the config folder that is there.** Settings, aliases, post lists
> and keys in its credentials file that are newer than the backup are lost. Copy it aside
> first if you are not sure.

1. Copy the config folder back into its place (or point `BOORULAB_CONFIG_DIR` at the copy).
2. Copy each workspace's `searches.json`, `profiles/` and `db/history/` back into a workspace
   folder.
3. Put the site's exports in that folder. Where the site lists them,
   `boorulab db download --root my_workspace` downloads the current ones.
4. Build its database with `boorulab db build --root my_workspace`, using that folder's name.

Saved searches, collections, settings, post lists and ledgers are then as they were, and the
app lists the workspace's collections again.

## Upgrading and uninstalling

### Upgrading

Help > **Update BooruLab…** in the app says whether a newer version is out. The portable
zip updates itself from there, or with `update.bat` ([Windows portable zip](#windows-portable-zip)).

Otherwise, in the `boorulab` folder, get the new code with `git pull`, then install it over the old one:
`pipx reinstall boorulab` (pipx installs it again from the folder it came from) or
`uv tool install --reinstall ".[images,keyring]"`.
Your settings, keys, collections and databases are kept. An older BooruLab refuses a file
that a newer one wrote, rather than misreading it.

### Uninstalling

Removing the program leaves what BooruLab kept on your computer. These steps remove that
too, and [SECURITY.md](SECURITY.md) lists all of it and where it is.

1. Remove the API keys you gave BooruLab, while the `boorulab` command is still there. Name
   each site you gave a key (`danbooru`, `e621`, `gelbooru`), for example:

   ```bash
   boorulab auth clear danbooru
   ```

   It prints where it removed the key from (`removed from: …`), or `nothing stored for danbooru`.

2. Remove the program with `pipx uninstall boorulab` or `uv tool uninstall boorulab`. pipx
   prints `uninstalled boorulab!` and uv prints `Uninstalled 1 executable: boorulab`, and
   the `boorulab` command is gone.

> **Warning: steps 3 and 4 delete your own records for good.** The config folder holds your
> settings, aliases, post lists and any keys in its credentials file; a workspace holds its
> saved searches, collections, and the ledger of what was saved, which nothing can rebuild.
> To keep any of them, copy them first ([Backing up](#backing-up) says which). Pictures you
> saved stay where you saved them: the Quick start's `saved/forest` sits beside
> `my_workspace`, not in it.

3. Delete the config folder: `%APPDATA%\boorulab` on Windows (paste it into File Explorer's
   address bar; in PowerShell it is `$env:APPDATA\boorulab`), `~/.config/boorulab` on macOS
   and Linux.

4. Delete each workspace folder you no longer want.

## Environment variables

BooruLab reads a few environment variables: where its configuration folder is, a site's
account, and paths to FFmpeg among them. [Environment variables](https://bi-toru-to.github.io/boorulab/reference/environment/)
lists every one. Add `-v`, `--debug` or `--log FILE` anywhere in a command to see more of
what BooruLab does.

## Words used here

<!-- --8<-- [start:words] -->
Words BooruLab uses in a sense of its own. A booru's own words (post, tag, rating, score, pool,
tag alias) mean what they mean on the site.

| Word | What it means here |
|---|---|
| Always leave out | Your blacklist: tags every search leaves out, for every site or for one. Set them, or turn them off for a while, in Settings > Always leave out. |
| API, API key | A site's interface for programs, and the key from your account's settings on the site that lets BooruLab use it as you. |
| batch | One search inside a collection, saved into a folder of its own. |
| collection | One or more batches, each a search with where and how its posts are saved, kept so you can run them again. It is a JSON file in the workspace's `profiles/` folder, which the command line calls a profile (`boorulab profile`, `boorulab run`). |
| ComfyUI | An app that makes images with image-generation models, from nodes you connect. BooruLab has a node pack for it. |
| database | What `boorulab db build` makes from a site's exports: its whole catalogue as tables in the workspace's `db/` folder, searched offline. It holds each post's tags and details, not its image or video, which is downloaded only when you save it. |
| dry run | A save or a run that only shows its plan (how many posts, how much disk, which folders) and saves nothing: `--dry-run`. |
| export | Files a site publishes of its whole catalogue's data: every post's tags and details, and its tags, pools and aliases, as compressed CSV. They hold no images or videos. |
| extension | An add-on: Python code, and sometimes parts of the app, that adds a feature ([Extensions](https://github.com/bi-toru-to/boorulab#extensions)). |
| keychain | Your system's password store: Credential Manager on Windows, Keychain on macOS, Secret Service on Linux. |
| ledger | BooruLab's record of which posts the app and collections saved into which folder (`db/history/`). A later save into the folder can leave them out. |
| libvips | The image library BooruLab resizes and converts images with. |
| MCP | Model Context Protocol: how chat apps such as Claude Desktop let a language model use a program's tools. |
| md5 | A fingerprint of a file's contents. Sites publish each file's md5, so a saved file with the same md5 is exactly the site's. |
| Parquet | A file format for tables that many data tools read. |
| post list | Posts you name (by id, by md5, or as files you already have), used in a search as a tag is: `list:seen`, `-list:seen`. |
| search alias | A word of your own that stands for search text, e.g. `sfw` for `rating:general`. |
| site profile | A file describing a site's exports and API, so BooruLab can use a booru it does not know. Not a collection. |
| tag file | A text file beside a saved image, listing its tags; some tools call it a caption. |
| workspace | A folder holding one site's exports and the database built from them; its collections and saved searches are kept there too. |
<!-- --8<-- [end:words] -->

## Problems and questions

Report a problem, or ask a question, in the [issue tracker](https://github.com/bi-toru-to/boorulab/issues): say what you did,
what you expected, and what happened instead (with `--log FILE`'s output, if you have it).
In the app, it is Help > Report a problem. Report security problems privately, as
[SECURITY.md](SECURITY.md) says.

## License

Apache-2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). This README covers BooruLab 0.1.2;
bi-toru-to maintains it, and has checked it against that version.
