---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Environment variables

The environment variables BooruLab reads, and the switches that say more about what it does.

| Variable | What it sets |
|---|---|
| `BOORULAB_CONFIG_DIR` | The configuration folder: settings, API keys, the sites folder, extensions. Default `%APPDATA%\boorulab` on Windows, `~/.config/boorulab` elsewhere. |
| `BOORULAB_<SITE>_LOGIN`, `BOORULAB_<SITE>_API_KEY` | A site's account, e.g. `BOORULAB_DANBOORU_API_KEY`; read before the keychain and the credentials file. |
| `BOORULAB_SITE_MODULES` | Python modules that register sites, separated like `PATH`; as `--site-module`. |
| `BOORULAB_UPDATE_URL` | Where Update BooruLab and `boorulab update` ask for the latest release: a fork's releases on GitHub. Default: BooruLab's own. |
| `BOORULAB_PYTHON` | ComfyUI pack: the Python that has BooruLab, to start the app's server with. |
| `BOORULAB_URL` | ComfyUI pack: the address of a BooruLab server to use instead of finding or starting one. |
| `BOORULAB_FFMPEG`, `BOORULAB_FFPROBE` | The video extensions: FFmpeg's and FFprobe's whole paths, when they are not on PATH. A collection never names the program to run. |
| `POLARS_MAX_THREADS` | polars' own thread count; `boorulab app --threads N` sets it. |
| `MIMALLOC_PURGE_DELAY` | How long polars' memory allocator (on Windows and macOS) keeps memory a search freed before giving it back, in milliseconds. `boorulab app` sets `0`, at once, unless you set it. |

`-v`, `--debug` and `--log FILE`, anywhere in a command, say more about what BooruLab does;
`boorulab -v app` lists each call the app answers.
