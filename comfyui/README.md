# BooruLab for ComfyUI

Booru posts in your workflows, from BooruLab's local catalogue or straight from a site's API.

<p align="center"><img src="docs/img/nodes.svg" alt="Posts or Posts from Site Search feed Load Images, Load Videos and Tags to Prompt, which feed ComfyUI's own nodes; Check Prompt and Tags That Go With work on prompts; Save a Collection fills a folder that Load Image-Text reads"></p>

**Contents:** [Install](#install) · [Start with a template](#start-with-a-template) · [Nodes](#nodes) · [In ComfyUI's window](#in-comfyuis-window) · [Problems and questions](#problems-and-questions)

## Install

1. Install BooruLab itself, as [its README](https://github.com/bi-toru-to/boorulab#install) says. Its last step checks it: `boorulab --help` answers.
2. Put this folder into ComfyUI's `custom_nodes` as `comfyui-boorulab`. It is the `comfyui` folder of the code you cloned in step 1, or the ComfyUI pack attached to each [release](https://github.com/bi-toru-to/boorulab/releases). Don't name it `boorulab`: that would hide the library from ComfyUI's Python. `custom_nodes/comfyui-boorulab` now holds `__init__.py` and `nodes.py`. Like any custom node, the pack is code ComfyUI runs with your rights: take it only from those two places.
3. Restart ComfyUI. The nodes are in the node menu under **BooruLab**, and the sidebar has a BooruLab tab (Alt+B, or ⌥B on a Mac).

The pack installs nothing into ComfyUI's Python, and BooruLab's memory stays in its own process. It uses a BooruLab app you already have open, or starts one and stops it when unused.

If BooruLab's Python is somewhere else, set it in ComfyUI's Settings > BooruLab.

## Start with a template

1. In ComfyUI, open the main menu (the ComfyUI logo, top left) and choose **Browse Templates**.
2. Under **Extensions**, choose **comfyui-boorulab**, then **Reference images**. A workflow of three nodes and a note opens.
3. In **Posts**, choose a database. The note says what the template shows, what to set first, what it makes and what it needs.
4. Press **Run**. The pictures appear in the preview, and each node says under its settings what it found: "4 of 1,463 posts · e621".

The other templates are **Prompts from posts**, **A collection into a tagged folder** and **Inspiration**.

## Nodes

| Node | Colour | |
|---|---|---|
| Posts | blue | A search in one of BooruLab's databases, as typed in the app; or, with `follow_app`, whatever the app searches now. |
| Posts from Site Search | blue | A site's own search through its API, newest or oldest first: no database needed. |
| Load Images | green | The posts' pictures, as image and mask lists, cached once. |
| Load Videos | green | The posts' videos and animations, as ComfyUI videos, cached once. |
| Tags to Prompt | purple | Each post's tags as a prompt, escaped for ComfyUI, A1111 or Prompt Control. |
| Check Prompt | purple | A prompt checked against a site's tags: unknown ones, old names, brackets to escape. |
| Tags That Go With | purple | The tags typical of a search, for ideas. |
| Save a Collection | cyan | A BooruLab collection into a folder of ComfyUI's input, with tag files, for Load Image-Text (from Folder). Only folders inside ComfyUI's `input` are in that node's list. |

The colour says what a node does: blue finds posts, green loads their files, purple works with tags and prompts, cyan saves. A node keeps a colour you give it, and Settings > BooruLab > Look switches the colours off.

After a run, each node says under its settings what it found, in amber when something was left out. Each node has a help page in ComfyUI.

## In ComfyUI's window

- **Where a collection must be saved:** ComfyUI's Load Image-Text and its other loaders list only folders inside ComfyUI's `input`. Save a Collection always saves there, whatever folder the collection names in the app. A collection run in the app itself goes to its own folder, which ComfyUI lists only if that folder is inside `input`; the pictures are then in a folder per batch (`boorulab/forest`). After a save from the sidebar, the lists are read again without a reload.
- **The BooruLab sidebar** (Alt+B, or on a Mac ⌥B outside a text box) holds the whole app, and keeps it as you left it: closing the tab and opening it again shows the same search, page and view. **Extensions > BooruLab > Load BooruLab in the sidebar again** starts it afresh. **Use in workflow** sends its search to a Posts node; drag a post onto the canvas to make one. Started with `--offline` (or `--disable-api-nodes`, its older name), ComfyUI can't show the app in its page: the tab then has a button that opens the app in a browser tab, and a Posts node with `follow_app` takes its search from there.
- **Tag suggestions** as you type in a node's search field, each with a dot in its category's colour and its number of posts; in other nodes' prompt boxes too, if you switch them on in Settings > BooruLab: alone, or alongside another extension's (then with Alt+↓ ↑ and Alt+Enter, or ⌥↓ ↑ and ⌥↩ on a Mac).
- **Messages from the nodes** appear as notices: posts Load Images left out, or a search where nothing stands out.
- **Check tags**, in the toolbox above a selected prompt node.
- **BooruLab's jobs**, in the bottom panel, each with how far it is and a Cancel button.
- **Your own colours:** every colour of the list, the panel and the sidebar is a `--boorulab-…` property in `web/boorulab.css`, which ComfyUI's `user.css` can set.
- **Extensions > BooruLab**: put a database's tags into custom-scripts' autocomplete list. Its own list is kept aside, and can be put back.

## Problems and questions

Report a problem with the nodes, or ask a question, in BooruLab's
[issue tracker](https://github.com/bi-toru-to/boorulab/issues): say what you did, what you
expected, and what happened instead. A problem with ComfyUI itself belongs to
[ComfyUI's own tracker](https://github.com/comfyanonymous/ComfyUI/issues).

Checked against BooruLab 0.1.2 by bi-toru-to.
