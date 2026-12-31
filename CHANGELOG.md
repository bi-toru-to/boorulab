# Changelog

What changed in each release of BooruLab, and what you need to do about it, newest first.

**Versions:** [0.1.2 (2026-12-31)](#012-2026-12-31) · [0.1.1 (2026-12-29)](#011-2026-12-29) · [0.1.0 (2026-12-23)](#010-2026-12-23)

## 0.1.2 (2026-12-31)

- When a site answers "too many requests" or "busy" and says how long to wait, BooruLab
  sends it nothing until then (a day at most). It waits up to 2 minutes in a save
  (`max_retry_after` in a collection's file), 5 minutes in a fetch, and 30 seconds in the
  app's live search and account check. If the site wants longer, it stops at once and says
  when to try again, and the next save into the folder fetches the rest. Before, a longer
  wait was cut short and the site asked again, up to five times, and other searches, saves
  and thumbnails didn't know of it.
  - When a site calls a single file of a save busy for more than those 2 minutes, only that
    file is left out. The save stops when this happens to several files in a row.
  - In the app, thumbnails already on your disk no longer wait for those being fetched.
- When two saves run at the same time and share a record of what was saved (the same
  collection, or folders of the same name), in one BooruLab or two, the record keeps the
  posts of both. Some could go missing from it before, and on Windows one of the saves could
  stop with an error.
- `boorulab auth set` says so when the keychain is locked, and the key it held before stays.
  It ended in a traceback before, and a keychain that locked part-way could keep the new
  login beside the old key. If the older key can't be put back, the message says that too.
  - `boorulab auth clear`, and **Remove…** in the app, say when the keychain couldn't be
    cleared. `auth clear` said "nothing stored" while the key was still there.
  - `boorulab auth show` and the app's **Sources** say when the keychain can't be read.
  - With `--store file`, a key can be stored while the keychain is locked. If the keychain
    holds an older key, that one is used first once it opens, which the command and the app
    say.
  - With two keychains, such as KWallet beside GNOME's on Linux, `--store file` and `auth
    clear` also take the key out of the second one. It stayed in use before.
- A build stops when an export lacks the column that marks deleted posts (`is_deleted` on
  e621), such as after the site renames it, or when that column holds anything but the `t`
  and `f` e621 writes. Your database stays as it was. Before, the deleted posts were built
  in. **If you wrote a site profile:** one with `drop_rows` for a column its exports lack no
  longer builds. Add the column's new name to the rule, or take the rule out
  ([Change a built-in site](https://bi-toru-to.github.io/boorulab/sites/add-a-site/#change-a-built-in)).
  - In a profile of your own, name the values of the rows to keep in `kept`, beside
    `values`, to have other values stop a build too.
  - `boorulab site NAME --save` writes a site's profile into the sites folder, to change it
    there.
- `drop_rows` in a site profile also works for tags, pools and tag aliases. It was ignored
  there. Build with `--force` to apply it to a database you have.
- A build that stops because an export lacks a column names the columns in the file that
  BooruLab doesn't know, which the renamed one is among.
- An export file (`.csv.gz`) that is cut off or damaged, such as one you downloaded yourself
  that stopped early, is named, with what to do. The build ended in a traceback before.

## 0.1.1 (2026-12-29)

- Reading the posts for a database stays close to `--memory` on a Mac. A build of e621's
  whole export peaked at 8.2 GB on a budget of 3 GB, and now peaks at 2.6 GB in the same
  time ([measured](docs/measured.md#the-build-on-a-mac)). Memory is measured while a batch
  of posts is held, not after it is freed, and counts what macOS has compressed. On
  Windows and Linux the batches are measured the same way, so a build there may use
  smaller ones.
- On a Mac, **Browse…** opens macOS's own folder and file dialog, over the browser even
  while the browser fills the screen. The dialog opened on the desktop before, out of
  sight, and the page waited for it.
- Keyboard shortcuts on a Mac: Command+Option+B hides the right panels and Option+1, 2 and
  3 choose a layout (outside a text field), which did nothing before. Command+Shift+Z
  redoes, as in other Mac apps (Ctrl+Shift+Z elsewhere, beside Ctrl+Y). Menus, tooltips
  and Settings > Keyboard show Mac keys, such as ⌥⌘B. BooruLab's Settings open with ⌘, or,
  in Safari, which keeps that key for its own, with ⌃,. A key of your own that you set with
  Option and a letter, digit or sign needs setting again.
- In ComfyUI on a Mac, Option+B shows or hides BooruLab's sidebar (outside a text box), as
  Alt+B does elsewhere. It did nothing before. On any computer, the key now also hides the
  sidebar while you're working in it. You can change that key in the sidebar's own
  Settings > Keyboard.
- In a ComfyUI started with `--offline` (or `--disable-api-nodes`, its older name),
  BooruLab's sidebar tab stayed empty. It now says that ComfyUI's page can't show the app
  then, and has a button that opens it in a browser tab.
- After you closed ComfyUI's bottom panel on BooruLab's tab and opened it again, the tab
  stayed empty. It now shows the jobs every time.
- A key you gave to an extension's command no longer stays taken while the extension is off.
- A site that gives no file sizes, such as Safebooru, is said to give none. The plan of a
  save from it said "up to 0 B" in the app and "0.0 MB" in a terminal, and Stats said
  "0 B". BooruLab can't check first that such a save fits on the disk, and the app's plan
  says so.
  `BatchPlan.unsized` and `RunPlan.unsized` count the posts without a size.

## 0.1.0 (2026-12-23)

The first release.

- Query an imageboard's whole catalogue on your disk. Danbooru, Safebooru, e621 and
  Gelbooru are built in, and any other board is a site profile in the sites folder.
- Build a site's database from the export files it lists, with one command or one button:
  `boorulab db download --build --topup`, or **Build from a site's exports…** in the app.
  They hold every post's tags and details as of their date, and no images or videos.
  `boorulab db update`, or **Update…**, brings a database up to date, using whatever its
  site offers. BooruLab contacts a site only when you ask it to.
- Filter, sample and save posts, with tag files, resizing, naming templates, and
  collections that bring their folders up to date.
- Search several sites' databases in one grid, each picture once. Show those on any of
  them, on every one, only on the first, or on at least as many as you choose.
  - Save or collect what it shows into one folder. Each picture comes from the first site
    in your order that has it, or from the post with the most tags, the highest score or
    the most favourites.
  - Names never clash, and every other site's tags can go beside each picture. You choose
    what a clashing name gets and what other sites' tag files are called. One site's tag
    files can have options of their own.
  - Balancing steps such as "at most 3 per artist" count every site's pictures together,
    or each site's own if you untick that.
  - The grid shows exactly the posts a save would take, in the save's order.
- A local web app, a ComfyUI node pack, and tools for language models: an MCP server and a
  skill for agents with a shell.
- A documentation site: a catalogue of every feature, each saying where to use it, and
  references for every command, search term and option, written from the code.
- A log for when something goes wrong: `-v`, `--debug` (with tracebacks) and `--log FILE`
  anywhere in a command.
- Files BooruLab keeps are written whole and say their format. A newer one is refused rather
  than misread.
- A database build or append replaces the tables completely or not at all. One stopped
  halfway, even by a crash, leaves the database as it was.
- A save stopped or failed partway is finished by the next one into the same folder. A post
  counts as saved there only once every step has run for it, its tag file and resizing
  included. So "Leave out posts saved here before" never leaves a half-done post out.
- A collection's folder is in the database's folder unless you give it a whole path, and
  the app shows it in full. A new collection can be given its folder as it is made.
  - A batch's search can be changed where the batch is listed.
  - A batch can be renamed there too. Its folder and what was saved into it go with it, so
    nothing is fetched again. Or the old folder stays as it is, and the batch fetches
    everything again into a new one. While the collection is saving, its batches keep
    their names.
- Nothing a collection or list says is run. Opening its folder opens a folder, and a list
  opens as text. FFmpeg is the one on PATH or in `BOORULAB_FFMPEG`, never a saved setting.
- An API key goes only to the API address it was stored for, so a site file someone sends
  you can't move a site's key elsewhere. A key is kept in one place: storing it in the
  keychain removes the plain-text copy, and storing it in the file removes the keychain's.
- The portable zip carries the licence of everything in it, libvips' LGPL texts and notices
  included.
- The portable zip updates itself: Help > Update BooruLab… in the app, or `update.bat`.
  - It downloads the latest release, checks it, and puts it in place. If the new one
    doesn't start, the old one is put back.
  - `boorulab update` says whether a newer version is out.
  - The zip's file name is the same in every release, so a link to the latest one never
    changes.
- SECURITY.md: how to report a vulnerability, what to do if a key leaks, and everything
  BooruLab keeps on your computer.
- Deleting a saved search or removing a collection's batch can be undone.
- The thumbnail cache keeps to a size you set (1 GB by default).
- Originals are checked against the site's md5. A copy from another host that differs is
  kept but reported as unverified.
- Agents save only when allowed (`boorulab tool --allow-save`). They save only under the
  database's folder or a folder named with `--save-root`.
- Post lists, made from ids, md5s or files you already have, combine in searches as tags do
  (`list:a,b`, `-list:seen`). Pools combine the same way, and a pool search can say what its
  posts must be.
- Thumbnail labels you choose, keyboard shortcuts for every command, resizable dialogs and
  saved layouts. In a narrow window or at 200% zoom, the side panels open over the results.
  The top bar then takes a second line (a third in the narrowest) rather than hiding any of
  it.
- Six themes: light, dark and high contrast, and three with a look of their own. Parchment
  is a page from an old book, Saffron the spice and its flower, and Blueprint an
  engineering drawing. A theme of your own is a CSS file in the themes folder, with any
  fonts and pictures it uses beside it.
- Ctrl+Z does what a notice's **Undo** does, or takes back the last change to the search.
  A batch's rename can be undone with it on the Collections screen after its notice has
  gone, until the collection is changed again.
- The results by keyboard: one Tab stop, the arrow keys between posts, Space to pick one
  and Enter to enlarge it.
- The app in Japanese, Simplified Chinese and Russian, translated by a language model, and
  `boorulab locale kit` to translate it into another language.
- Extensions: anything a registry holds can come from an extension, and an extension can
  open a registry of its own. A registry holds filters, steps, file handlers, operations,
  sites or views.
  - Fourteen are published beside BooruLab, in
    [boorulab-extensions](https://github.com/bi-toru-to/boorulab-extensions). They range
    from implied tags dropped from tag files to similar pictures among what you saved.
  - Settings > Extensions > Check for newer versions, and `boorulab update --extensions`,
    say which installed extensions have a newer version out. Each is asked of the GitHub
    repository it says it is published in, only when you ask. Nothing is downloaded or
    installed.
- `import boorulab` loads in a tenth of a second, and a count asked again answers at once
  ([measured](docs/measured.md)).
- Safebooru is built in, needs no account, and is listed first. With no database yet, the
  app offers to search it live in one click.
- A site whose file paths are not built from the md5 keeps each file's place in the posts'
  `file_path`. `{file_path|parent}` and `{file_path|basename}` split it in a link template.
- A site's API may answer in XML.
- An extension can bring settings of its own from Python as well as from the app. A
  setting's name another extension or the app has is refused.
- A copy fetched from another host, when the site no longer has a file, is fetched only over
  https from a public address: never from this computer or the local network.
- Errors about a record, a saved search or an empty export say what there is, or what to
  do next.
- The README says who BooruLab is for and what to back up, and `docs/decisions.md` records
  why it is built as it is.
- Pages of their own for writing an extension ([docs/extending.md](docs/extending.md)),
  translating the app ([docs/translating.md](docs/translating.md)) and reading a database
  with other tools ([docs/sites/database-files.md](docs/sites/database-files.md)).
- A Sites part of the docs, beside the feature catalogue
  ([docs/sites/index.md](docs/sites/index.md)):
  - a page for each built-in site: its API, account, ratings, tag categories, files and
    what its posts lack;
  - building a database from exports, an API or another BooruLab export;
  - adding a site with a profile.

Report a problem or ask for a feature in the project's
[issue tracker](https://github.com/bi-toru-to/boorulab/issues). Report a security problem
privately, as [SECURITY.md](SECURITY.md) says.

Checked against BooruLab 0.1.2 by bi-toru-to.
