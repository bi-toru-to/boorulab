"""BooruLab's nodes: posts from a database or straight from a site, their pictures and
videos, their tags as prompts, a prompt checked against a site's tags, and the tags that go with a
search. Each is a thin client of the BooruLab server (:mod:`.bridge`); none holds a
database in ComfyUI's memory.

``BOORULAB_POSTS`` carries a search's posts between the nodes: ``{"db", "text",
"posts"}``, each post as the app's grid has it (id, md5, rating, score, size, links).
"""

from __future__ import annotations

import logging
from typing import Any

from comfy_api.latest import ComfyExtension, io, ui

from . import pictures
from .bridge import BridgeError, shared

log = logging.getLogger("boorulab")


class NodeError(Exception):
    """What a node tells the person running the workflow; ComfyUI shows it on the node."""


POSTS = io.Custom("BOORULAB_POSTS")
CATEGORY = "BooruLab"
SYNTAXES = ["comfyui", "a1111", "prompt_control", "none"]
SYNTAX_HELP = (
    "Whose prompt syntax the tags are escaped for: comfyui escapes ( ); a1111 "
    "( ) [ ]; prompt_control also \\ : | < > #; none leaves them as they are."
)
LIVE = "live:"


def _notice(message: str, severity: str = "info") -> None:
    """Say something to whoever is looking: a toast in ComfyUI's page, and the console."""
    log.info("BooruLab: %s", message)
    try:
        from server import PromptServer

        PromptServer.instance.send_sync(
            "boorulab.notice", {"message": message, "severity": severity}
        )
    except Exception as exc:  # no page connected, or no server: the console has it
        log.debug("the notice reached no page: %s", exc)


def _remote(route: str) -> io.RemoteOptions:
    # Generous: the first ask may wait for BooruLab to start.
    return io.RemoteOptions(route=route, refresh_button=True, timeout=120_000, max_retries=3)


def _call(name: str, args: dict[str, Any]) -> Any:
    try:
        return shared().call(name, args)
    except BridgeError as exc:
        raise NodeError(f"BooruLab: {exc}") from None


def _database_input() -> io.Combo.Input:
    return io.Combo.Input(
        "database",
        options=[],
        tooltip="Which of BooruLab's databases. Sources, in the app, adds more.",
        remote=_remote("/boorulab/databases"),
    )


def _search_input() -> io.String.Input:
    return io.String.Input(
        "search",
        multiline=True,
        default="",
        placeholder="forest -night rating:general order:score",
        tooltip="Booru search text, as typed in the app: tags, -tag "
        "to leave one out, ~a ~b for either, and metatags such as "
        "score:>=50, rating:, order:. The site's search aliases "
        "are read first (another site's word for a rating among "
        "them), then yours from the app's Settings. Suggestions "
        "come as you type.",
        # BooruLab suggests tags here itself; a prompt autocompleter
        # would read the search as a prompt.
        extra_dict={"pysssss.autocomplete": False},
    )


def _fetch(
    posts: dict[str, Any], rows: list[dict[str, Any]], variant: str, fallback: str | None = None
) -> list[dict[str, Any]]:
    """These posts' files in ``variant``, fetched into BooruLab's cache, with the
    node's progress bar and ComfyUI's cancel."""
    import comfy.model_management
    import comfy.utils

    if not rows:
        return []
    bar = comfy.utils.ProgressBar(len(rows))
    try:
        got = shared().run_job(
            "post_files",
            {
                "db": posts["db"],
                "ids": [p["id"] for p in rows],
                "variant": variant,
                "fallback": fallback,
            },
            progress=lambda done, total: bar.update_absolute(done, total),
            check=comfy.model_management.throw_exception_if_processing_interrupted,
        )
    except BridgeError as exc:
        raise NodeError(f"BooruLab: {exc}") from None
    return got["files"]


def _left_out(node: str, skipped: list[str], total: int, hint: str) -> None:
    some = (
        f"1 of {total} posts was" if len(skipped) == 1 else f"{len(skipped)} of {total} posts were"
    )
    _notice(f"{node}: {some} left out: {', '.join(skipped[:6])}. {hint}", "warn")


def _n(count: int, one: str, many: str | None = None) -> str:
    """'1 post', '1,204 posts'."""
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _summary(*parts: str, warn: bool = False) -> dict[str, list]:
    """What a run found, for the line the page draws under the node's settings
    (``web/boorulab_look.js``); ``warn`` colours it as something to look at."""
    return {"boorulab_summary": [p for p in parts if p], "boorulab_warn": [warn]}


def _posts(value: dict[str, Any] | None) -> dict[str, Any]:
    if not value or not value.get("posts"):
        raise NodeError("BooruLab: no posts came in: the search found none")
    return value


class Posts(io.ComfyNode):
    """The posts a search selects in one of BooruLab's databases, or the app's current search."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabPosts",
            display_name="Posts (BooruLab)",
            category=CATEGORY,
            description="The posts a search selects in one of BooruLab's databases, in "
            "its order: booru search text, as typed in the app.",
            search_aliases=["booru search", "e621", "danbooru", "gelbooru", "search posts"],
            inputs=[
                _database_input(),
                _search_input(),
                io.Int.Input(
                    "count", default=8, min=1, max=1000, tooltip="How many posts to pass on."
                ),
                io.Int.Input(
                    "skip",
                    default=0,
                    min=0,
                    max=10_000_000,
                    tooltip="Posts to skip first: the next page of the search.",
                ),
                # Optional, so workflows made before it still run.
                io.Boolean.Input(
                    "follow_app",
                    default=False,
                    optional=True,
                    tooltip="Use whatever the BooruLab app searches now, "
                    "instead of the database and search here: the node runs "
                    "again each time that changes.",
                ),
            ],
            outputs=[
                POSTS.Output(
                    display_name="posts",
                    tooltip="The posts found, in the search's order: for Load Images, "
                    "Load Videos and Tags to Prompt.",
                ),
                io.Int.Output(
                    display_name="matching", tooltip="How many posts the search selects in all."
                ),
            ],
        )

    @classmethod
    def validate_inputs(cls, database: str, follow_app: bool = False) -> bool | str:
        """Refuse to run until a database is chosen -- unless the app's search is followed,
        which names its own."""
        return True if database or follow_app else "choose a database"

    @classmethod
    def fingerprint_inputs(cls, follow_app: bool = False, **kwargs: Any) -> Any:
        """When following the app, its search's revision: a new search there runs the node again."""
        # Following the app: a new search there is a new input here.
        return _call("shared_search", {})["revision"] if follow_app else ""

    @classmethod
    def execute(
        cls, database: str, search: str, count: int, skip: int, follow_app: bool = False
    ) -> io.NodeOutput:
        """The search's posts from ``skip`` on, up to ``count``, and how many match in all."""
        if follow_app:
            shared = _call("shared_search", {})
            if not shared.get("db"):
                raise NodeError("BooruLab: the app has not searched anything yet")
            database, search = shared["db"], shared["text"]
        got = _call("select", {"db": database, "text": search, "limit": count, "offset": skip})
        found, matching = len(got["posts"]), got["count"] or 0
        return io.NodeOutput(
            {"db": database, "text": search, "posts": got["posts"]},
            matching,
            ui=_summary(
                f"{found:,} of {_n(matching, 'post')}" if matching else "no posts",
                f"from {skip + 1:,}" if skip and found else "",
                database + (", as the app searches" if follow_app else ""),
                warn=not found,
            ),
        )


class SiteSearch(io.ComfyNode):
    """Posts straight from a site's own search, through its API, newest or oldest first."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabSiteSearch",
            display_name="Posts from Site Search (BooruLab)",
            category=CATEGORY,
            description="Posts straight from a site's own search, through its API: no "
            "database needed. Newest or oldest first; what the site cannot be asked is "
            "checked here.",
            search_aliases=["booru api", "e621", "danbooru", "gelbooru", "live search"],
            inputs=[
                io.Combo.Input(
                    "site",
                    options=[],
                    tooltip="Which site to search.",
                    remote=_remote("/boorulab/sites"),
                ),
                _search_input(),
                io.Int.Input(
                    "count", default=8, min=1, max=1000, tooltip="How many posts to pass on."
                ),
                io.Combo.Input(
                    "order",
                    options=["newest", "oldest"],
                    default="newest",
                    tooltip="Newest or oldest first.",
                ),
            ],
            outputs=[
                POSTS.Output(
                    display_name="posts",
                    tooltip="The posts found, newest or oldest first: for Load Images, "
                    "Load Videos and Tags to Prompt.",
                ),
                io.Int.Output(display_name="count", tooltip="How many posts were found."),
            ],
        )

    @classmethod
    def validate_inputs(cls, site: str) -> bool | str:
        """Refuse to run until a site is chosen."""
        return True if site else "choose a site"

    @classmethod
    def execute(cls, site: str, search: str, count: int, order: str) -> io.NodeOutput:
        """Up to ``count`` posts of the site's search, as a live source of BooruLab reads them."""
        db = site if site.startswith(LIVE) else LIVE + site
        got = _call("select", {"db": db, "text": search, "limit": count, "order": order})
        for note in got.get("notes", []):
            log.info("BooruLab %s: %s", site, note)
        found = len(got["posts"])
        return io.NodeOutput(
            {"db": db, "text": search, "posts": got["posts"]},
            found,
            ui=_summary(
                _n(found, "post") if found else "no posts",
                f"{site.removeprefix(LIVE)}, {order} first",
                warn=not found,
            ),
        )


class LoadImages(io.ComfyNode):
    """The posts' pictures as images and masks, fetched into BooruLab's cache on first use."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabLoadImages",
            display_name="Load Images (BooruLab)",
            category=CATEGORY,
            description="The posts' pictures, fetched into BooruLab's cache on first use "
            "and kept there. An animation gives its first frame; videos are for Load "
            "Videos. Pictures differ in size, so they come as a list.",
            search_aliases=["booru images", "load posts"],
            inputs=[
                POSTS.Input(
                    "posts",
                    tooltip="The posts whose pictures to load, from Posts or Posts from Site Search.",
                ),
                io.Combo.Input(
                    "file",
                    options=["sample", "original", "thumbnail"],
                    default="sample",
                    tooltip="sample: the site's resized copy "
                    "(about 850 px), or the original where the picture is small "
                    "enough to have none. original: the full file. thumbnail: "
                    "the small preview.",
                ),
            ],
            outputs=[
                io.Image.Output(
                    display_name="images",
                    is_output_list=True,
                    tooltip="One image per post, each in its own size.",
                ),
                io.Mask.Output(
                    display_name="masks",
                    is_output_list=True,
                    tooltip="Where each picture is transparent.",
                ),
                POSTS.Output(
                    display_name="posts",
                    tooltip="The posts loaded, in the same order as the images: "
                    "for Tags to Prompt.",
                ),
                io.Int.Output(display_name="count", tooltip="How many pictures were loaded."),
            ],
        )

    @classmethod
    def execute(cls, posts: dict[str, Any], file: str) -> io.NodeOutput:
        """Each post's picture in the chosen size, with its transparency as a mask; posts without
        one are left out and said so."""
        posts = _posts(posts)
        rows = posts["posts"]
        files = _fetch(posts, rows, file, "original" if file == "sample" else None)
        by_id = {p["id"]: p for p in rows}
        images, masks, loaded, skipped = [], [], [], []
        for item in files:
            if not item["path"] or (item["ext"] or "").lower() not in pictures.DECODABLE:
                skipped.append(f"{item['id']} ({item['reason'] or item['ext']})")
                continue
            image, mask = pictures.load(item["path"])
            images.append(image)
            masks.append(mask)
            loaded.append(by_id[item["id"]])
        videos = sum(1 for p in rows if p.get("media") == "video")
        hint = (
            "Load Videos takes the videos; " if videos else ""
        ) + "add media:image,animation to the search for pictures only."
        if not images:
            raise NodeError(
                "BooruLab: none of these posts is a picture that could be "
                f"loaded: {', '.join(skipped[:5])}. {hint[0].upper()}{hint[1:]}"
            )
        if skipped:
            _left_out("Load Images", skipped, len(rows), hint[0].upper() + hint[1:])
        return io.NodeOutput(
            images,
            masks,
            {**posts, "posts": loaded},
            len(images),
            ui=_summary(
                _n(len(images), "picture"),
                f"{len(skipped):,} left out" if skipped else "",
                warn=bool(skipped),
            ),
        )


#: What ComfyUI's videos open: PyAV reads these.
MOVING = frozenset({"mp4", "webm", "gif", "mov", "mkv", "m4v"})


class LoadVideos(io.ComfyNode):
    """The posts' videos and animations as ComfyUI videos, fetched into BooruLab's cache."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabLoadVideos",
            display_name="Load Videos (BooruLab)",
            category=CATEGORY,
            description="The posts' videos and animations, as ComfyUI videos, fetched into "
            "BooruLab's cache on first use and kept there. Pictures and flash are left out. "
            "Get Video Components splits a video into frames, audio and frame rate.",
            search_aliases=["booru videos", "load animations", "load webm"],
            inputs=[
                POSTS.Input(
                    "posts",
                    tooltip="The posts whose videos and animations to load, from Posts or Posts from Site Search.",
                ),
                io.Combo.Input(
                    "file",
                    options=["sample", "original"],
                    default="sample",
                    tooltip="sample: the site's smaller copy where it has one "
                    "(e621: 480p mp4), or else the original. original: the full "
                    "file. An animation always comes as its original.",
                ),
            ],
            outputs=[
                io.Video.Output(
                    display_name="videos",
                    is_output_list=True,
                    tooltip="One video per post. An animation comes as a video too.",
                ),
                POSTS.Output(
                    display_name="posts",
                    tooltip="The posts loaded, in the same order as the videos: "
                    "for Tags to Prompt.",
                ),
                io.Int.Output(display_name="count", tooltip="How many videos were loaded."),
            ],
        )

    @classmethod
    def execute(cls, posts: dict[str, Any], file: str) -> io.NodeOutput:
        """Each post's video or animation; pictures and flash are left out and said so."""
        from comfy_api.latest import InputImpl

        posts = _posts(posts)
        rows = posts["posts"]
        clips = [p for p in rows if p.get("media") == "video"]
        # An animation's sample is a still picture on some sites: its original moves.
        animated = [p for p in rows if p.get("media") == "animation"]
        files = {
            f["id"]: f
            for f in _fetch(posts, clips, file, "original" if file == "sample" else None)
            + _fetch(posts, animated, "original")
        }
        videos, loaded, skipped = [], [], []
        for row in rows:
            item = files.get(row["id"])
            if item is None or not item["path"] or (item["ext"] or "").lower() not in MOVING:
                why = item["reason"] if item and item.get("reason") else row.get("media") or "?"
                skipped.append(f"{row['id']} ({why})")
                continue
            videos.append(InputImpl.VideoFromFile(item["path"]))
            loaded.append(row)
        hint = (
            "Load Images takes the pictures; add media:video,animation to the search "
            "for moving posts only."
        )
        if not videos:
            raise NodeError(
                "BooruLab: none of these posts is a video or animation that "
                f"could be loaded: {', '.join(skipped[:5])}. {hint}"
            )
        if skipped:
            _left_out("Load Videos", skipped, len(rows), hint)
        return io.NodeOutput(
            videos,
            {**posts, "posts": loaded},
            len(videos),
            ui=_summary(
                _n(len(videos), "video"),
                f"{len(skipped):,} left out" if skipped else "",
                warn=bool(skipped),
            ),
        )


class TagsToPrompt(io.ComfyNode):
    """Each post's tags as a prompt, in the site's order and escaped for a prompt syntax."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabTagsToPrompt",
            display_name="Tags to Prompt (BooruLab)",
            category=CATEGORY,
            description="Each post's tags as a prompt: by category, in the site's order, "
            "escaped for your prompt syntax -- as a tag file beside the post would hold "
            "them.",
            search_aliases=["booru tags", "caption", "tags to text"],
            inputs=[
                POSTS.Input(
                    "posts",
                    tooltip="The posts whose tags to write: from a search, or from Load Images or Load Videos to keep their order.",
                ),
                io.Combo.Input("syntax", options=SYNTAXES, default="comfyui", tooltip=SYNTAX_HELP),
                io.Boolean.Input(
                    "topical_only",
                    default=True,
                    tooltip="Leave out what describes the file rather than "
                    "its subject: meta tags, labels such as conditional_dnp.",
                ),
                io.Boolean.Input(
                    "underscores_to_spaces",
                    default=True,
                    tooltip="Write 'red car' rather than 'red_car'.",
                ),
                io.String.Input(
                    "leave_out",
                    default="",
                    placeholder="tagme, *_(artwork)",
                    tooltip="Tags to leave out, separated by commas, where * matches anything.",
                ),
                io.String.Input(
                    "before_artist",
                    default="",
                    placeholder="by ",
                    tooltip="Text written before each artist's name.",
                ),
                io.Boolean.Input(
                    "rating",
                    default=False,
                    tooltip="Begin with the post's rating, in the site's words.",
                ),
            ],
            outputs=[
                io.String.Output(
                    display_name="prompts",
                    is_output_list=True,
                    tooltip="One prompt per post, in the posts' order: what follows runs "
                    "once for each.",
                )
            ],
        )

    @classmethod
    def execute(
        cls,
        posts: dict[str, Any],
        syntax: str,
        topical_only: bool,
        underscores_to_spaces: bool,
        leave_out: str,
        before_artist: str,
        rating: bool,
    ) -> io.NodeOutput:
        """One prompt per post, written as a tag file beside the post would hold its tags."""
        posts = _posts(posts)
        options: dict[str, Any] = {
            "escape": syntax,
            "topical_only": topical_only,
            "replace_underscores": underscores_to_spaces,
            "include_rating_tag": rating,
            "remove_tags": [t.strip() for t in leave_out.split(",") if t.strip()],
        }
        if before_artist:
            options["prefixes"] = {"artist": before_artist}
        got = _call(
            "post_texts",
            {"db": posts["db"], "ids": [p["id"] for p in posts["posts"]], "options": options},
        )
        prompts = [t["text"] for t in got["texts"]]
        return io.NodeOutput(prompts, ui=_summary(_n(len(prompts), "prompt"), f"for {syntax}"))


class CheckPrompt(io.ComfyNode):
    """A prompt's terms checked against a site's tags, with a cleaned or corrected prompt."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabCheckPrompt",
            display_name="Check Prompt (BooruLab)",
            category=CATEGORY,
            description="Each term of a prompt checked against a site's tags: unknown "
            "ones (with the closest real tags), old names, brackets that need escaping, "
            "rare tags. Passes the prompt on cleaned, and shows what it found.",
            search_aliases=["tag check", "prompt check", "booru tags"],
            inputs=[
                io.String.Input(
                    "prompt", multiline=True, default="", tooltip="The prompt to check."
                ),
                _database_input(),
                io.Combo.Input(
                    "syntax",
                    options=SYNTAXES[:3],
                    default="comfyui",
                    tooltip="Whose prompt syntax the prompt is written in.",
                ),
                io.Combo.Input(
                    "unknown_tags",
                    options=["leave out", "closest real tag", "keep"],
                    default="leave out",
                    tooltip="What the prompt passed on does with a tag the site does not know.",
                ),
            ],
            outputs=[
                io.String.Output(
                    display_name="prompt",
                    tooltip="The prompt, with each unknown tag left out, replaced or kept, "
                    "as unknown_tags says.",
                ),
                io.String.Output(
                    display_name="report",
                    tooltip="What the check found: a summary, then a line for each term "
                    "with a problem.",
                ),
            ],
        )

    @classmethod
    def validate_inputs(cls, database: str) -> bool | str:
        """Refuse to run until a database is chosen."""
        return True if database else "choose a database"

    @classmethod
    def execute(cls, prompt: str, database: str, syntax: str, unknown_tags: str) -> io.NodeOutput:
        """The prompt with unknown tags kept, left out or replaced by the closest real tag, and a
        report of each problem."""
        got = _call("prompt_check", {"db": database, "text": prompt, "syntax": syntax})
        out = {
            "leave out": got.get("cleaned"),
            "closest real tag": got.get("fixed"),
            "keep": prompt,
        }[unknown_tags] or ""
        lines = [got.get("summary") or "Every term is a known tag."]
        for term in got.get("terms", []):
            if term.get("problem"):
                means = term.get("alias_of") or term.get("meant")
                close = ", ".join(s["name"] for s in term.get("suggestions") or [])
                lines.append(
                    f"{term.get('text') or term.get('tag')}: {term['problem']}"
                    + (f" → {means}" if means else "")
                    + (f" (closest: {close})" if close else "")
                )
        report = "\n".join(lines)
        return io.NodeOutput(out, report, ui=ui.PreviewText(report))


class AssociatedTags(io.ComfyNode):
    """The tags that typically go with a search, as a prompt: ideas for one."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabAssociatedTags",
            display_name="Tags That Go With (BooruLab)",
            category=CATEGORY,
            description="The tags far commoner in what a search selects than across the "
            "whole site: what typically goes with it, for ideas.",
            search_aliases=["related tags", "associated tags", "inspiration"],
            inputs=[
                _database_input(),
                _search_input(),
                io.Int.Input(
                    "count", default=20, min=1, max=200, tooltip="How many tags to pass on."
                ),
                io.Combo.Input("syntax", options=SYNTAXES, default="comfyui", tooltip=SYNTAX_HELP),
            ],
            outputs=[
                io.String.Output(display_name="tags", tooltip="The tags, separated by commas.")
            ],
        )

    @classmethod
    def validate_inputs(cls, database: str) -> bool | str:
        """Refuse to run until a database is chosen."""
        return True if database else "choose a database"

    @classmethod
    def execute(cls, database: str, search: str, count: int, syntax: str) -> io.NodeOutput:
        """Up to ``count`` tags far commoner in the search's posts than across the site, written as
        a prompt."""
        parsed = _call("parse", {"db": database, "text": search})
        unread = [p for p in parsed.get("problems", []) if p.get("severity") == "error"]
        if unread:
            raise NodeError(f"BooruLab: {unread[0]['message']}")
        got = _call(
            "related", {"db": database, "query": parsed["query"], "limit": count, "syntax": syntax}
        )
        if not got["prompt"]:
            selected = _call("count", {"db": database, "query": parsed["query"]})["count"]
            said = (
                f"the search selects no posts on {database}"
                if not selected
                else f"nothing stands out in the {selected:,} posts the search selects on "
                f"{database}"
            )
            _notice(
                f"Tags That Go With: {said}. A broader search, or a bigger database, gives more.",
                "warn",
            )
        return io.NodeOutput(got["prompt"], ui=ui.PreviewText(got["prompt"]))


class SaveCollection(io.ComfyNode):
    """Saves one of BooruLab's collections into a folder of ComfyUI's input."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        """The node as ComfyUI shows it: its inputs, outputs and help."""
        return io.Schema(
            node_id="BooruLabSaveCollection",
            display_name="Save a Collection (BooruLab)",
            category=CATEGORY,
            is_output_node=True,
            description="Saves one of BooruLab's collections -- its batches, with their "
            "tag files and resizing -- into a folder of ComfyUI's input, where Load "
            "Image-Text (from Folder) reads it (a batch with repeats is a '10_name' "
            "folder). Runs each time: what is already there is skipped, so it keeps the "
            "folder up to date.",
            search_aliases=["collection", "profile", "tagged folder", "save posts"],
            inputs=[
                io.Combo.Input(
                    "collection",
                    options=[],
                    tooltip="database/collection, as made in the app's Collections.",
                    remote=_remote("/boorulab/collections"),
                ),
                io.String.Input(
                    "folder",
                    default="boorulab",
                    tooltip="The folder in ComfyUI's input to save into, with a name such "
                    "as boorulab or sets/forest. ComfyUI's loaders read only from its "
                    "input, so a folder elsewhere is refused. The BooruLab app can save "
                    "a collection anywhere.",
                ),
            ],
            outputs=[
                io.String.Output(
                    display_name="folder", tooltip="The folder's name in ComfyUI's input."
                ),
                io.String.Output(
                    display_name="summary",
                    tooltip="A line for each batch: posts selected, files fetched, files "
                    "already there.",
                ),
            ],
        )

    @classmethod
    def validate_inputs(cls, collection: str, folder: str) -> bool | str:
        """Refuse to run without a collection, or with a folder outside ComfyUI's input.

        ComfyUI lists a refusal from here under each input this reads, so a wrong folder
        is listed under ``collection`` too. Both stay: ``collection``'s list comes from
        the app, so ComfyUI accepts its value only when it is read here, and a folder
        refused here stops the whole workflow before anything in it runs."""
        if "/" not in (collection or ""):
            return "choose a collection"
        return True if _input_folder(folder) else OUTSIDE_INPUT

    @classmethod
    def fingerprint_inputs(cls, **kwargs: Any) -> Any:
        """A new value every time: a save is never skipped as already done."""
        import time

        return time.time()  # saving is the point: never skipped as cached

    @classmethod
    def execute(cls, collection: str, folder: str) -> io.NodeOutput:
        """Run the collection into the folder, with the node's progress bar and ComfyUI's cancel; a
        summary of each batch."""
        import comfy.model_management
        import comfy.utils

        db, _, name = collection.partition("/")
        target = _input_folder(folder)
        bar = comfy.utils.ProgressBar(100)
        try:
            report = shared().run_job(
                "profile_run",
                {"db": db, "name": name, "output_dir": str(target)},
                progress=lambda done, total: bar.update_absolute(done, total),
                check=comfy.model_management.throw_exception_if_processing_interrupted,
            )
        except BridgeError as exc:
            raise NodeError(f"BooruLab: {exc}") from None
        lines = [f"{name} into input/{folder}" + (" (stopped)" if report.get("cancelled") else "")]
        for batch in report.get("batches", []):
            counts = (batch["stages"].get("download") or {}).get("counts", {})
            failed = counts.get("missing", 0) + counts.get("failed", 0)
            lines.append(
                f"{batch['name']}: {batch['selected']:,} posts -- "
                f"{counts.get('ok', 0):,} fetched, {counts.get('skipped', 0):,} "
                f"already there" + (f", {failed:,} could not be" if failed else "")
            )
        summary = "\n".join(lines)
        return io.NodeOutput(folder, summary, ui=ui.PreviewText(summary))


#: Why a folder elsewhere is refused, said with the refusal: the limit is ComfyUI's.
OUTSIDE_INPUT = (
    "folder must be a folder name inside ComfyUI's input, such as boorulab or "
    "sets/forest: Load Image-Text and ComfyUI's other loaders read only from there. "
    "To save anywhere else, run the collection in the BooruLab app"
)


def _input_folder(folder: str) -> str | None:
    """``folder`` inside ComfyUI's input, or None if it would lead out of it."""
    import os

    import folder_paths

    base = folder_paths.get_input_directory()
    name = (folder or "").strip()
    if not name or os.path.isabs(name):
        return None
    target = os.path.abspath(os.path.join(base, name))
    return target if folder_paths.is_within_directory(base, target) and target != base else None


NODES = [
    Posts,
    SiteSearch,
    LoadImages,
    LoadVideos,
    TagsToPrompt,
    CheckPrompt,
    AssociatedTags,
    SaveCollection,
]


class BooruLabExtension(ComfyExtension):
    """The pack's nodes, as ComfyUI's extension API asks for them."""

    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        """Every node the pack offers."""
        return NODES
