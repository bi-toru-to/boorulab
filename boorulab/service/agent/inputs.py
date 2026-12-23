"""The tools' arguments, as pydantic models: their JSON Schemas are what a model reads."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    pass


_IN = ConfigDict(extra="forbid")


_DB = (
    "Which database, by name (see sources); a site's API is live:<site>, e.g. "
    "live:danbooru. The first database when not given."
)


_SEARCH = (
    "Booru search text: tags, -tag to leave one out, ~a ~b for either, * as a "
    "wildcard, and metatags such as rating:safe score:>=50 date:2020.. "
    "order:score (search_syntax lists them). Empty for every post."
)


class NoIn(BaseModel):
    """A tool that takes nothing."""

    model_config = _IN


class DbIn(BaseModel):
    """A tool on one database."""

    model_config = _IN
    db: str | None = Field(default=None, description=_DB)


class SearchIn(DbIn):
    """A search of one database, in booru search text."""

    search: str = Field(default="", max_length=20_000, description=_SEARCH)


class CountIn(SearchIn):
    """How many posts a search finds, with each step's share if asked."""

    explain: bool = Field(
        default=False, description="Also give each filter step and how many posts it removed."
    )


class FindIn(SearchIn):
    """A page of a search's posts."""

    limit: int = Field(default=10, ge=1, le=50, description="Posts to give.")
    offset: int = Field(default=0, ge=0, description="Posts to skip, for the next page.")
    tags: bool = Field(
        default=False,
        description="Also give each post's tags, artist first, as a tag file holds them.",
    )


class PostIn(DbIn):
    """One post, by id."""

    id: int = Field(ge=0, description="The post's id.")


class TagsIn(SearchIn):
    """The tags of a search's posts."""

    limit: int = Field(default=25, ge=1, le=200, description="Tags to give.")
    category: str | None = Field(
        default=None,
        description="Only this tag category: "
        "artist, character, general… (search_syntax lists a "
        "site's).",
    )


class FindTagsIn(DbIn):
    """Tags looked up by name."""

    text: str = Field(
        min_length=1,
        max_length=200,
        description="A tag's name, the start or part of one, or an old name.",
    )
    limit: int = Field(default=10, ge=1, le=50, description="Tags to give.")


class PromptIn(DbIn):
    """A prompt whose tags are checked against a site's."""

    text: str = Field(
        min_length=1,
        max_length=20_000,
        description="The prompt, as written: tags separated by commas, with weights if any.",
    )
    syntax: str | None = Field(
        default=None,
        description="Whose prompt syntax: comfyui, a1111 or prompt_control. Left out: "
        "a1111 for a prompt with <lora:...> in it, else comfyui.",
    )


class CompareIn(BaseModel):
    """One search counted on several databases."""

    model_config = _IN
    search: str = Field(default="", max_length=20_000, description=_SEARCH)
    dbs: list[str] = Field(
        min_length=2,
        description="The databases to compare, by name; "
        "the search is read for each one's site, ratings and aliases "
        "translated.",
    )


class SaveIn(SearchIn):
    """Saving a search's posts: where, named how, and what else is written."""

    folder: str = Field(
        min_length=1,
        description="Where to save: a folder relative to "
        "the database's, or a whole path inside it or inside a folder the "
        "user allowed for saving.",
    )
    names: str = Field(
        default="{id}",
        description="How files are named, a template over "
        "post attributes: {id}, {md5}, {artist}_{id}…",
    )
    subfolders: str = Field(
        default="",
        description="Subfolders as a template: {artist}, {rating}/{year}; empty for one folder.",
    )
    tag_files: bool = Field(
        default=False, description="Write a .txt of each post's tags beside its file."
    )
    resize_to: int | None = Field(
        default=None,
        ge=16,
        description="Downscale pictures so "
        "the shorter side is at most this many pixels; the "
        "resized file replaces the downloaded one.",
    )
    image_format: Literal["same", "png", "jpg", "webp"] = Field(
        default="same", description="Convert pictures to this format."
    )
    leave_out_saved: bool = Field(
        default=True,
        description="Leave out the posts this folder's record says were saved into it before.",
    )
    also: list[str] = Field(
        default_factory=list,
        description="Other databases to search with db and save from too, by name, in "
        "order: each picture is saved once, from db if it has it, else the first of these "
        "that does. The search is read for each one's site, ratings and aliases translated.",
    )
    combine: str = Field(
        default="any",
        min_length=1,
        description="With also: which pictures to save, by which databases have them: "
        "'any', 'every', 'only' (db's and none of the others'), 'at_least:N' (on N of the "
        "databases or more), or a rule an extension adds.",
    )
    shape_across: bool = Field(
        default=True,
        description="With also: run the search's shaping steps and top_n once, on every "
        "database's pictures together ('at most 3 per artist' over all of them). False: "
        "on each one's own.",
    )
    prefer: str = Field(
        default="order",
        min_length=1,
        description="With also: whose post a picture on several databases is -- its tags "
        "and details. 'order': db's, else the first of also that has it; 'most_tags': the "
        "best-tagged post; 'score'; 'favourites'; or a rule an extension adds.",
    )


class SaveRunIn(SaveIn):
    """A planned save, run once the user agreed to its plan."""

    confirmation: str = Field(
        min_length=1,
        description="What plan_save gave for these "
        "same arguments, once the user agreed to that plan.",
    )


class CollectionIn(DbIn):
    """A collection of one database, by name."""

    name: str = Field(min_length=1, description="The collection's name (see collections).")
    only: list[str] | None = Field(default=None, description="Only these of its batches.")


class CollectionRunIn(CollectionIn):
    """A planned collection run, once the user agreed to its plan."""

    confirmation: str = Field(
        min_length=1, description="What plan_collection gave, once the user agreed to that plan."
    )


class JobIn(BaseModel):
    """A save's progress: one job, or the recent ones."""

    model_config = _IN
    id: int | None = Field(
        default=None,
        ge=1,
        description="The job's id, as save_posts or "
        "run_collection gave it; none for the recent jobs.",
    )


class JobIdIn(BaseModel):
    """A job, by its id."""

    model_config = _IN
    id: int = Field(ge=1, description="The job's id.")
