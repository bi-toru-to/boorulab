"""Starting points for a profile: ``boorulab profile init --template NAME``.

A template is a function from a name to a :class:`~boorulab.options.Profile`, registered
by name, so a recipe or plugin can add its own and the command line and a GUI list them
with no edit here. Every template writes plain JSON the user then edits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ._registry import Registry
from .options import Batch, HistoryOptions, ImagePolicy, Profile, TagFileOptions


@dataclass(frozen=True)
class ProfileTemplate:
    name: str
    make: Callable[[str], Profile]
    help: str = ""


PROFILE_TEMPLATES: Registry[ProfileTemplate] = Registry("profile template")


def register_template(name: str, help: str = "") -> Callable:
    """Decorator: ``@register_template("mine", "what it is for")`` over ``def f(name)``."""

    def wrap(make: Callable[[str], Profile]) -> Callable[[str], Profile]:
        PROFILE_TEMPLATES.add(ProfileTemplate(name, make, help))
        return make

    return wrap


def profile_from_template(template: str, name: str) -> Profile:
    return PROFILE_TEMPLATES.lookup(template).make(name)


@register_template("empty", "no batches yet: add them from the Workbench")
def _empty(name: str) -> Profile:
    return Profile(name=name, output_dir=f"downloads/{name}")


@register_template("starter", "an example: two batches sharing score >= 100")
def _starter(name: str) -> Profile:
    return Profile(
        name=name,
        description="Started by 'boorulab profile init'. Every field is shown with its "
        "default; delete any you do not need.",
        output_dir=f"downloads/{name}",
        query={"min_score": 100},
        batches={
            "forest": {"require": "forest"},
            "sky": {"require": "sky", "min_score": 200, "top_n": 500, "sort_by": "score_desc"},
        },
    )


@register_template(
    "tagged-folder",
    "an example: still images as png with a tag file beside each, in a "
    "'<repeats>_<name>' folder, the layout ComfyUI's Load Image-Text node reads",
)
def _tagged_folder(name: str) -> Profile:
    return Profile(
        name=name,
        description=(
            "Images with a tag file beside each, in the folder layout ComfyUI's Load "
            "Image-Text DataSet from Folder node reads. To use it there, point "
            "output_dir at ComfyUI's input folder plus a name (for example "
            "C:/ComfyUI/input/" + name + ") and give that name to the node. Each batch "
            "is a '<repeats>_<name>' folder: the node repeats its images that many "
            "times. Images are still images only (the node reads png, jpg and webp), "
            "resized so the shorter side is at most 1024 and stored as lossless png "
            "beside their tag files. Tag files leave out meta tags and escape "
            "parentheses, because ComfyUI's nodes parse them as prompts. For tools that "
            "read tag files as plain text, set tag_files.escape to 'none'."
        ),
        output_dir=f"collections/{name}",
        query={"media": ["image"], "min_score": 50, "sort_by": "score_desc"},
        batches={"subject": Batch(query={"require": "forest", "top_n": 200}, repeats=10)},
        stages=("download", "tag_files", "resize"),
        tag_files=TagFileOptions(escape="comfyui", topical_only=True, write_tag_counts=True),
        images=ImagePolicy(max_short_side=1024, ext=".png", delete_original=True),
        # The originals are replaced, so the downloader cannot see them on the next
        # run; the ledger can.
        history=HistoryOptions(skip_obtained=True),
    )


__all__ = [
    "PROFILE_TEMPLATES",
    "ProfileTemplate",
    "profile_from_template",
    "register_template",
]
