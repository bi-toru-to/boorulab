# Contributing to BooruLab

This page is for changing BooruLab's code: setting up, the checks a change has to pass,
how the code is laid out, and where to add things. BooruLab is a Python library with five
front ends on top of it: a command line, a local web app, an MCP server, a ComfyUI node pack
and the recipes.

**Contents:** [Setting up](#setting-up) · [Checks](#checks) · [Layout](#layout) · [Adding things](#adding-things) · [Design rules](#design-rules) · [Quality targets](#quality-targets) · [Compatibility](#compatibility) · [Changes](#changes) · [Releasing](#releasing) · [Questions](#questions)

## Setting up

You need Python 3.11 or newer, and git. Get the code, go into its folder, and install it there in
editable mode (a virtual environment keeps it apart from your other Python projects):

```bash
git clone https://github.com/bi-toru-to/boorulab
```

```bash
cd boorulab
```

```bash
python -m pip install -e ".[images,keyring,dev]"
```

pip ends with `Successfully installed …`, with `boorulab` among the packages. The checks below
then run from this folder.

`images` adds pyvips (for resizing), `keyring` adds the system keychain for API keys, and
`dev` adds pytest, ruff and mypy. Node.js 24 or newer is needed only for the front end's tests and lint.

## Checks

Each must pass before a change is merged. CI (`.github/workflows/ci.yml`) runs them, with
the tests on Linux, Windows and macOS under Python 3.11 and 3.14. `pytest` runs the shipped
extensions' tests too, so a change to BooruLab that breaks one shows up here.

```bash
python -m pytest -q
```

```bash
python -m ruff check
```

```bash
python -m ruff format --check
```

```bash
python -m mypy
```

```bash
npx eslint@10 boorulab/gui/static/js comfyui/web tests/js
```

```bash
python scripts/secret_scan.py --history
```

- `ruff check` includes the security rules (`S`) for everything shipped. A call they flag
  that is safe (a fixed program, a URL already checked) says why on its own line
  (`# noqa: S603 -- ...`). `python -m ruff format` formats every file, so run it before
  committing.
- mypy checks the library, the ComfyUI pack and the recipes. The extensions live in
  [boorulab-extensions](https://github.com/bi-toru-to/boorulab-extensions), with checks
  of their own run against this repository. A mixin declares what its class gives it
  (`workspace/_host.py`, `service/_host.py`) rather than reaching for attributes the type
  checker cannot see. A `# type: ignore` says why on its line.
- The secret scan looks through the files and every line any commit added, and never
  prints a value. `--exact samples/keys.txt` also looks for your own test keys.

- The Python tests build small SFW sample databases in temporary folders
  (`tests/fixtures.py`). They need no network, because the API and the CDN are stand-ins
  (`tests/fake_api.py`, `tests/fake_cdn.py`), and the ComfyUI pack loads against stub
  ComfyUI modules (`tests/comfy_stubs.py`).
- `tests/test_js.py` runs the front end's own tests (`tests/js/*.test.mjs`) with
  Node's test runner, and is skipped where Node is not installed. Run them alone with
  `node --test "tests/js/*.test.mjs"`.
- Sample data in tests, docs and examples is safe-for-work. That includes tag names.

## Layout

Lower layers never import higher ones. `tests/test_app_rules.py` enforces the rules
that matter most: the service knows nothing of HTTP, and library code never prints.

| Layer | Modules | What it is |
|---|---|---|
| Front ends | `__main__`, `cli_*`, `gui/`, `mcp_server`, `comfyui/`, `reporters`, `i18n.tools`, `i18n.kit`, `i18n.kit_files`, `i18n.scan` | Commands, the web app, the MCP server, the node pack, and the tooling of `boorulab locale`. Only these print or serve. |
| Service | `service/`, `extensions` | Operations by name with JSON in and out, jobs, agent tools. Every front end calls the library through it. |
| Workflows | `workspace/`, `runner/`, `catalog`, `catalog_pages`, `merged_shaping`, `collect/`, `download/`, `tag_writer`, `images`, `gallery/`, `database_export`, `exports`, `prompts`, `stats`, `saved_files`, `updates`, `extension_updates`, `api/` | A database opened, queries run, posts saved, profiles run, sites fetched. |
| Queries | `options/`, `syntax/`, `engine`, `filters/`, `shaping`, `prefer`, `combine`, `attributes`, `template`, `site_links`, `tagfiles/`, `cache`, `diagnostics`, `related`, `suggest`, `profile_templates`, `searches` | What a search can say, and how it becomes polars expressions. |
| Data | `db/`, `sites/`, `exchange`, `json_paths`, `template_syntax`, `schema`, `csv_stream`, `text_columns`, `attribute_joins`, `tagframe` | Building the parquet tables from a site's exports, and how each site's exports read. |
| Base | `registry`, `_registry`, `operations`, `events`, `errors`, `formats`, `paths`, `file_lock`, `text_input`, `memory`, `units`, `_config`, `programs`, `_aio`, `_threads`, `_log_switches`, `_version`, `i18n/`, `credentials`, `aliases`, `lists`, `history`, `filehash`, `field_titles`, `file_handlers`, `site_waits`, `thumbnail_cache`, `agent_tools`, `contribution_points`, `extension_api` | Registries, progress and cancellation, errors, file formats, paths, memory budgets, the option forms' labels. |

Every dependency points downwards, including imports inside functions. There are no
import cycles, and every module is in the table. `tests/test_app_rules.py` checks all
three over the source with `tests/import_graph.py`, which you can run alone to see the
graph. A module
used from two places that must not import each other goes beneath both, in a module of
its own: `sites/known.py` (the registry of sites), `service/rows.py` (a grid's rows),
`service/site_only.py`, `json_paths`, `extension_api`, `database_export` (which reads a
workspace, so it is not in `exchange`, the export format the database build reads). A
package's own modules import each other, never the package. Two more places keep
the layers apart in their own way, and new code must follow them:

- **Site links.** A site profile holds its file and post links as name templates, and
  rendering a template reads attributes that read the site. So `sites/` only checks a
  template's syntax (`template_syntax`), and `site_links`, above both, renders the links.
- **The tag writer.** A profile holds a tag-file pipeline, and the writer names its files
  the way a download does. So the pipeline (`tagfiles/`) knows nothing of downloads, and
  `tag_writer`, above both, writes the files.

## Adding things

BooruLab is built from registries. Where there is a registry for a kind of feature, adding
one is a single registration with no edit elsewhere. A feature of a new kind first needs
its hook in the core. Of the 11 changes that added the extensions, 10 added one, and every
later extension then has it. Each of these also works from an extension
(`boorulab/extensions.py`), which is an installed package or a module in the configuration
folder's `extensions/`.

| To add | Register with | Example |
|---|---|---|
| A site | `sites.register_site(Site(...))`, or a JSON profile in the sites folder | `recipes/site_variant.py`, `boorulab/sites/e621.py` |
| A search filter | `@registry.register_filter` on a `FilterSpec` subclass | `boorulab/filters/media.py` |
| A stage of a run | `@runner.stage(...)` | `recipes/custom_stage.py` |
| A tag-file op | `@tagfiles.register_op` on a `TagOp` subclass | `boorulab/tagfiles/text_ops.py` |
| A shaping step | `@shaping.register_shaper` | `boorulab/shaping.py` |
| Whose post a picture on several sites is | `prefer.register_prefer(PreferRule(...))` | `boorulab/prefer.py` |
| Which pictures several sites show | `combine.register_combine(CombineRule(...))` | `boorulab/combine.py` |
| A metatag | `syntax.register_metatag(Metatag(...))` | `boorulab/syntax/metatags.py` |
| A post attribute (templates, captions) | `attributes.register_attribute(...)` | `boorulab/attributes.py` |
| A service operation | `@operation(name, Args)` | `boorulab/service/ops/query.py` |
| A tool for language models | `@tool(name, Input, title=...)` | `boorulab/service/agent/reading.py` |
| A setting of its own in Settings | `register_setting(SettingSpec(...))`, or `app.registerSetting` in a web part | `boorulab/service/extension_settings.py` |
| A panel or action in the app | an extension's `web` folder of ES modules, given `app` in `setup(app)` | `boorulab/gui/static/js/core/app.js` |

Once registered, an operation is offered by every front end, and a tool by both
`boorulab mcp` and `boorulab tool`.

## Design rules

- **Memory first.** Imports of heavy modules (polars, pyvips, aiohttp) sit inside
  the functions that need them where a command may not, and large tables are scanned
  lazily. Measure with `boorulab.memory` before raising a batch size.
  - `import boorulab` loads nothing heavy: it takes 0.11 s, down from 1.04 s (see
    [docs/measured.md](docs/measured.md)). The package's names
    are found where they live on first use, and the built-in filters register the first
    time the filter registry is read (`Registry.on_first_read`). A test keeps it so.
  - The command line still loads polars before any command, `--help` included, because it
    reads every site (the built-in ones and the sites folder's) to name them, and a site's
    columns are polars types (`schema`). Starting takes 1.0 to 1.1 s. Revisit this if site
    definitions become plain data.
  - A loaded database holds its whole tag vocabulary in memory (for e621's, 0.1 GB in the
    app and 0.2 to 0.3 GB in a command), and reads pool membership whole when pools are
    first asked about. That is what makes resolving a tag or a wildcard immediate. The
    posts are never held in memory, only scanned.
- **Errors are data.** Raise BooruLab's errors (`boorulab.errors`) with a
  `field_path` that names the input at fault. The front ends turn them into messages.
- **Files are written whole and say their format.** Use `paths.atomic_write` or
  `paths.write_parquet_atomic`, and version a new file format through
  `boorulab.formats`.
- **No third-party JavaScript.** The app's front end is plain ES modules with no build
  step and no dependencies.
- **Library code logs and never prints.** Printing belongs to the front ends.
- **Never put credentials in a URL, a log or a file outside the credentials store.**

## Quality targets

When two of these pull against each other, the higher one wins. The figures are for
e621's export (6 million posts) at 4 threads, on a Windows 11 laptop with 15.4 GB of
memory. [docs/measured.md](docs/measured.md) has each figure and how it was measured. A
change that misses a target says so in its CHANGELOG entry.

1. **Your records stay valid.** No interrupted write leaves a kept file unreadable, no
   save loses what another recorded at the same time, no file already in its folder is
   fetched again, and every original kept as verified matches the site's md5. The target
   is none, ever, and each is a test.
2. **Memory.** A query's peak memory stays under 1 GB (measured: 0.62 GB), and
   `import boorulab` loads nothing heavy (a test keeps it so).
3. **Safety.** No credential leaves the credentials store, no path built from a site's
   data leaves its folder, and no page but the app's own reaches the app (SECURITY.md).
   The target is none, and each is a test.
4. **Speed.** A tag search is counted in under 3 s (measured: 2.0 s). The same count
   asked again, or a count on score or rating alone, takes under 50 ms.
5. **Politeness.** One request at a time per site, at its stated rate, following
   Retry-After, with a User-Agent that names BooruLab. The target is that no site ever has
   reason to block it. A test checks the pacing, and `tests/test_site_waits.py` that
   nothing is sent before the time a site named.

## Compatibility

Others build on these, so a change must not take them away unannounced:

- the names in `boorulab.__all__`, and what each takes and returns;
- the operations (`boorulab call`), their names and their arguments;
- the tools for language models and their arguments;
- the commands and their flags;
- the extension API: `extension_api.API_VERSION`, the registries, and `app` in the
  app's front end;
- the kept file formats (`boorulab.formats`) and the database's columns
  (`boorulab/schema.py`).

Adding to any of them is free. Before 1.0, a minor version (0.x) may remove or rename.
From 1.0, only a major version may, after the old name has warned for at least one minor
version. A file format is never broken. A new version gets a new `format_version`, older
files are read or migrated, and a newer one is refused. A change to what extensions are
given that an existing extension could notice raises `API_VERSION`.

`tests/test_contracts.py` checks that every name in `tests/contracts.json` (the last
release's record of these surfaces) is still there. After a deliberate removal or
rename, note it in the CHANGELOG under the version that makes it, and record the surfaces
again with `python tests/contracts.py --write`.

## Changes

Note user-visible changes in CHANGELOG.md. The
choices that would be hard to undo are recorded in [docs/decisions.md](docs/decisions.md).
A change to one of them rewrites its entry to say what is now true.

The docs site is built from `docs/` and `zensical.toml`. To build it, run
`pip install ".[docs]"` and then `zensical build --strict`. A new command, screen, dialog, stage, node, tool or extension
needs an entry in the feature catalogue (`docs/features/`) and its place in
`tests/docs_coverage.toml`. The reference pages for the command line, search
syntax, save options, site profiles and the Python library are written from the code, so run
`python scripts/docs_reference.py` after changing any of them. The Python library's pages
(`docs/reference/python/`) are written from each public name's signature and docstring: a name
added to `boorulab.__all__` needs a place in `scripts/docs_python.py`, and a public method needs
a docstring. The docstring names each optional parameter in double backticks and says what it
does, and a public class attribute has a `#:` comment above it. The script says what is
missing. An example in a docstring follows `For example::` and is run by
`tests/test_docs_steps.py`, which checks that a `print(...)  # text` line prints that text. `.github/workflows/pages.yml` publishes the site from main.

## Releasing

1. Run `python scripts/set_version.py X.Y.Z`. It sets the version in `boorulab/_version.py`,
   `comfyui/pyproject.toml`, the README's License section and every docs page's front
   matter, and writes the reference pages again.
   Read the docs pages whose features changed before you tag.
2. Date the CHANGELOG's entry for it.
3. Push a tag `vX.Y.Z` with that version. A tag that is not the files' version is refused.
4. Wait for the release workflow (`.github/workflows/release.yml`). It runs every check
   above, then builds, from that commit only, the wheel and sdist, the Windows portable zip
   (`scripts/build_portable.py`) and the ComfyUI pack (`scripts/pack_comfyui.py`). It then
   installs or unpacks each one and tries it, audits what each installs, and attaches them,
   with their checksums, to a draft release.
5. Look the draft release over on GitHub, and publish it.

## Questions

Ask in the [issue tracker](https://github.com/bi-toru-to/boorulab/issues) before starting a
large change, so it can be weighed first. Report security problems privately, as
[SECURITY.md](SECURITY.md) says.

Checked against BooruLab 0.1.2 by bi-toru-to.
