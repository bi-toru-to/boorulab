---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# ComfyUI and prompts

BooruLab in ComfyUI, and tags as prompts.

## Search and load posts in ComfyUI {#comfyui-nodes}

BooruLab's node pack for ComfyUI searches a database or a site, loads the pictures and
videos, works with their tags, and saves a collection into ComfyUI's input folder. For
example, **Posts** searches `forest -night`, **Load Images** loads the posts, and
**Tags to Prompt** turns their tags into a prompt. Its sidebar holds the whole app, and four templates start you off. It uses
BooruLab's own Python, so nothing is installed into ComfyUI's.

Use it from: ComfyUI · [Its README](https://github.com/bi-toru-to/boorulab/blob/main/comfyui/README.md)

## Check a prompt, and turn posts into prompts {#prompts}

Check each term of a prompt against the site's tags (known or not, how common, the closest
real tag), or write a post's tags as a prompt. `boorulab prompt check` and
`boorulab prompt post` do it in a terminal.

Use it from: ComfyUI · Command line · Library

## Autocomplete and wildcard files {#tag-files-for-tools}

Export the site's tags as an autocomplete file (name, category, count, aliases) or as one
wildcard file per category, for tools that read them, with `boorulab tags export`.

Use it from: Command line
