---
type: how-to
version: 0.1.1
owner: bi-toru-to
---

# Writing an extension

This page is for developers. It says what an extension can add to BooruLab, how, and which
published extension to start from. To install one someone else wrote, see the extensions'
README, [Installing one](https://github.com/bi-toru-to/boorulab-extensions#installing-one).

**You need:** Python 3.11 or newer, and enough of it to write a package. You also need a
BooruLab checkout set up as [CONTRIBUTING](https://github.com/bi-toru-to/boorulab/blob/main/CONTRIBUTING.md#setting-up)
says, for its tests, and git, to start from a published extension. Start with
[Start from a published one](#start-from-a-published-one), which says which published
extension to copy for each kind.

## Start from a published one

Each of the fourteen published extensions is a small example of one kind:

| To make | Start from |
|---|---|
| A tag-file step | `keep_only`, a dozen lines |
| A save step | `checksums` |
| A search step | `one_per_pool` |
| A file handler | `video_ffmpeg` or `smallest_format` |
| A web part with operations | `compare_runs` or `retag` |

A save step works on a batch's posts by default. When a save searches several sites, it
runs once for each site, on the posts that site gives. A step that writes one file for the
whole folder, such as a checksum file or a manifest, says `scope="folder"` in its `@stage`.
It then runs once, after every site's files are in. `ctx.results` holds all the sites'
reports, and `ctx.parts` holds each site's posts. `checksums` and `trainer_handoff` do this.

When a picture is on several of the searched sites, a *preference* says whose post it
comes with. `boorulab.prefer.register_prefer(PreferRule(...))` adds one to the choices in
**+ Sites** and to a collection batch's `prefer`. A rule is a sort over a post's columns,
such as the oldest post first, and the user's order of the sites settles a tie.
`boorulab.combine.register_combine(CombineRule(...))` adds a choice under **Show images**:
a rule keeps a picture by which sites have it, such as "not on the site I already keep".

A search of several sites is written for the first one, and each site numbers its own
posts. A filter whose value names a post by id defines `elsewhere(value, home)`, which
returns the value the other sites are asked. `similar_images` does this: the other sites
are asked for the hash of the first site's post, not for their own post of that id.

`recipes/` in this repository holds scripts that use the library itself: a custom stage of a
run, a site variant, a balanced selection.

## What an extension is

An extension is a Python module or package. BooruLab loads it from the `extensions` folder in
its config folder, or from an installed package that names it under the `boorulab.extensions`
entry point. Settings > Extensions shows where that folder is.

It registers into the same registries BooruLab's own features use:

- filters, sites and search steps;
- save steps and tag-file steps;
- file handlers: code that makes some files' outputs in place of the built-in resizing;
- operations, and tools for language models.

With a `web/` folder of ES modules, it also adds panels, views, menus and commands to the
app. The Save dialog offers what an extension adds, each with a form made from its settings.
Settings > Extensions lists what each one added, and turns one off.

[CONTRIBUTING's "Adding things"](https://github.com/bi-toru-to/boorulab/blob/main/CONTRIBUTING.md#adding-things) lists every registry, with
the call that registers into it and an example of each. The Python library reference has
the main calls, each with what it takes:
[`register_filter`](reference/python/filters.md#register_filter),
[`register_site`](reference/python/sites.md#register_site) and
[`register_stage`](reference/python/collections.md#register_stage).

An extension calls the same library a script does. [The Python library](python/index.md)
shows how to search, select and save with it.

> **An extension runs with the user's rights**, as any program they install does. [What an
> extension can do](https://github.com/bi-toru-to/boorulab-extensions/blob/main/SECURITY.md#what-an-extension-can-do)
> says what that allows.

## Saying what it is and where it is published {#versions}

An extension can describe itself in a `BOORULAB_EXTENSION` dict in its module. Every key
is optional:

```python
__version__ = "1.0.0"

BOORULAB_EXTENSION = {
    "name": "Checksum file",
    "version": __version__,
    "api": 1,
    "repository": "https://github.com/you/your-extensions",
    "description": "A save step: a checksum of every file saved.",
}
```

`api` is the extension API it is written for: a BooruLab offering an older one does not
load it, and says so. Settings > Extensions shows the name, version and description.

`repository` is what Settings > Extensions > **Check for newer versions** asks. For the
check to find your releases:

- give the address of a repository on GitHub, `https://github.com/<owner>/<repository>`;
- write each version as three numbers, such as `1.2.0`;
- publish each version as a GitHub release tagged `<id>-v<version>`, where `<id>` is the
  name of the extension's module or package: `checksums-v1.2.0`. A repository of one
  extension can tag its releases plainly: `v1.2.0`.

Drafts and pre-releases are not counted. BooruLab keeps no list of extensions and approves
none: the check reads what your repository says, and the answer is shown as yours.

## Reading more of a site's exports

An extension can read exports BooruLab has no use for itself. The site's profile declares
the table ([Read more of a site's exports](sites/add-a-site.md#extra-tables)), or the
extension does, with `sites.register_extra_table`. `boorulab db build` reads it beside the
others, and the extension reads it back. e621's tag implications, artists and wiki pages
are declared already: `drop_implied` reads the first, `other_names` the other two.

## A site that isn't asked as a booru is

A site an extension registers can carry the hooks a profile can't hold. `api_request`
asks the site in place of BooruLab's own request. It is for a site whose posts are listed
on a web page or a feed, or whose API reads its question from a request body, as
[A site that is asked another way](reference/site-modules.md#asked-another-way) shows.
`file_address` gives a file's address as the file is saved, for a site that gives it only
on request: [A file's address that has to be asked for](reference/site-modules.md#file-address).
What a post has and no column holds, such as a title, goes in an extra table read from the
fetch's posts: [Read more of a site's exports](sites/add-a-site.md#extra-tables). The site's
posts are still one file each: [Sites that can't be added](sites/add-a-site.md#cannot-add).

## Search terms, suggestions, keys and settings

- **Search terms:** `syntax.register_metatag` adds a term the search box reads.
- **Suggestions:** `boorulab.suggest.register_suggester`, or `app.registerSuggester` in the
  app, adds to what the search box suggests as the user types. The built-in suggestions come
  first: the user's aliases, search terms and their values, then the tags.
- **Keyboard shortcuts:** `app.registerCommand` adds a command with a key, and
  `app.registerKeybinding` gives any command another key. An extension's screens, views,
  panels and actions are commands already. An extension's key wins over the app's own, and
  the user's keys (Settings > Keyboard) win over both. Help > Keyboard shortcuts says which
  key is whose.
- **Settings:** `app.registerSetting({id, label, type, default, section, ...})` in a web
  part. From Python, for an extension without a web part or code that runs where the app is
  not open, use `register_setting(SettingSpec(...))` and `setting_value(name)`, from
  `boorulab.service.extension_settings`. It also checks a value before it is saved. Name
  each setting after the extension (`mygame_speed`): a name the app or another extension
  has is refused, and the extension does not load.

## Lists other extensions add to

An extension made to be extended opens a list of its own that other extensions add to:
`boorulab.extensions.contribution_point` in Python, `app.openPoint` in the app. `minigame`
does this: other extensions add games to it.

## Words and translations

An extension's words go through `msg()` in Python and `app.t("…")` in the app, with
`app.tn("{n} item", "{n} items", n)` for a text with a count. Its labels and help are found
from what it registers. Its translations go in a `locales` folder of its own, which the app
reads beside BooruLab's. The commands that make and check them are in the extensions'
README, [Making one](https://github.com/bi-toru-to/boorulab-extensions#making-one).

## Running an operation by name

Every command runs with the extensions loaded, so a profile, a search flag or an operation an
extension adds works from the command line too. `boorulab --no-extensions` runs without
them, but still loads [site modules](reference/site-modules.md).

`boorulab call` runs any operation by name, an extension's included, with JSON in and out.
On its own it lists the operations, and `--schema` prints what one takes. `--root` names the
workspace whose database it asks. Without it, it asks the databases the app remembers:

```bash
boorulab call
boorulab call --root my_workspace count '{"query": {"require": "forest"}}'
```

Windows PowerShell 5.1 drops the inner quotes of an argument, so there, pass the JSON on
standard input with `-` instead:

```powershell
'{"query": {"require": "forest"}}' | boorulab call --root my_workspace count -
```
