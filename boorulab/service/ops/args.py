"""The inputs operations take, as pydantic models: their JSON Schemas are what the app's
forms, the ComfyUI pack and the MCP tools are built from.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from pydantic import ValidationError


_ARGS = ConfigDict(extra="forbid")


class NoArgs(BaseModel):
    """An operation that takes nothing."""

    model_config = _ARGS


class LocaleArgs(BaseModel):
    """Which language the app speaks."""

    model_config = _ARGS

    accept: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="The browser's languages, most wanted first (navigator.languages).",
    )
    want: str | None = Field(
        default=None,
        max_length=40,
        description="A language to use instead of the settings' (a page's ?lang=).",
    )


class DbArgs(BaseModel):
    """An operation on one database."""

    model_config = _ARGS
    db: str | None = Field(default=None, description="Which database; the first when not given.")


class QueryArgs(DbArgs):
    """A query on one database."""

    query: dict[str, Any] = Field(
        default_factory=dict,
        description="A query as plain data: what 'parse' returns, or a profile's query.",
    )


class TextArgs(DbArgs):
    """Search text to read for one database's site."""

    text: str = Field(default="", description="Booru search text.")


class RowArgs(BaseModel):
    """What each post of a page carries besides the usual: attributes, by name."""

    model_config = _ARGS
    attributes: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Attributes of each post to send "
        "too, as attrs -- what the grid's labels show beyond the usual: pool, pools, "
        "artist, an extension's. One a post set cannot give is left out.",
    )


class PageArgs(QueryArgs, RowArgs):
    """A page of a query's posts."""

    offset: int = Field(default=0, ge=0, description="Posts to skip.")
    limit: int = Field(default=60, ge=1, le=500, description="Posts to return.")


class PostArgs(DbArgs):
    """One post of a database."""

    id: int = Field(ge=0, description="The post's id.")


class TagArgs(QueryArgs):
    """The tags of a query's posts, most common first."""

    limit: int = Field(default=40, ge=1, le=500, description="Tags to return.")
    category: str | None = Field(default=None, description="Only this tag category.")
    syntax: str | None = Field(
        default=None,
        description="Also give the tags as prompt "
        "text in this syntax (comfyui, a1111, prompt_control): "
        "related's 'prompt'.",
    )


class SuggestArgs(DbArgs):
    """Tag names to suggest while a search is typed."""

    needle: str = Field(min_length=1, description="Part of a tag's name.")
    site: str | None = Field(
        default=None,
        description="Without a database: suggest from "
        "the first built database of this site, or nothing if none.",
    )
    limit: int = Field(default=12, ge=1, le=100)
    syntax: str | None = Field(
        default=None,
        description="Also give each tag as prompt "
        "text in this syntax (comfyui, a1111, prompt_control): "
        "its 'prompt'.",
    )
    terms: bool = Field(
        default=False,
        description="Suggest as the search box does: the "
        "needle is the word typed, and every registered source answers -- "
        "search terms and their values (rating:, rating:explicit) and "
        "extensions' sources besides your aliases and the tags.",
    )


class NameArgs(DbArgs):
    """Something kept beside a database, by name: a saved search."""

    name: str = Field(min_length=1)


class RenameUndoArgs(NameArgs):
    """A rename of one of a collection's batches, to undo."""

    rename: str = Field(min_length=1)
    """The rename, as ``profile_rename_batch`` returned it."""


class SearchSaveArgs(QueryArgs):
    """A search to keep by name: its query, and the text it was typed as."""

    name: str = Field(min_length=1, max_length=120)
    text: str = ""


class SaveChoices(BaseModel):
    """How a save is laid out and what it writes: the Save dialog's choices, for a save of
    a search (SaveArgs) and for a collection (profile_options) alike."""

    model_config = _ARGS
    dest: str = Field(
        min_length=1,
        description="The folder to save into; a relative path is under the database's folder.",
    )
    filename: str = Field(
        default="{id}", description="How files are named: a template over post attributes."
    )
    subdir: str = Field(
        default="",
        description="Subfolders, as a template: '{artist}', "
        "'{rating}/{year}'; empty for one folder.",
    )
    tag_files: bool = Field(default=False, description="Write a .txt of tags beside each file.")
    skip_obtained: bool = Field(
        default=True, description="Leave out posts this folder's record says were saved before."
    )
    tag_options: dict[str, Any] = Field(
        default_factory=dict,
        description="How tag files are written, when tag_files is on: TagFileOptions' fields.",
    )
    images: dict[str, Any] | None = Field(
        default=None,
        description="Resize and convert the "
        "saved images (ImagePolicy's fields); None leaves "
        "them as fetched.",
    )
    reports: dict[str, Any] = Field(
        default_factory=dict,
        description="What the save writes "
        "about itself: where, a summary, tables, post id files "
        "(ReportOptions' fields).",
    )
    download: dict[str, Any] = Field(
        default_factory=dict,
        description="How the files are "
        "fetched: DownloadOptions' fields -- the variant, "
        "alternative sources, transfers at once -- but filename "
        "and subdir, which are their own choices.",
    )
    stages: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Further steps each file goes through -- a "
        "stage a recipe or an extension registered, by name, with its options; they run "
        "in their registered order, after the download.",
    )


class SitesArgs(BaseModel):
    """The other databases a search asks with its own, as the several-site grid does."""

    model_config = _ARGS
    dbs: list[str] = Field(
        default_factory=list,
        description="The other databases searched with this one (db), in order: a picture "
        "on several of them comes from the first that has it, this one first.",
    )
    combine: str = Field(
        default="any",
        min_length=1,
        description="With dbs: which pictures, by which databases have them: 'any', 'every', "
        "'only' (this one and none of the others), 'at_least:N', or a rule an extension adds; the query "
        "schema's combine lists them.",
    )
    shape_across: bool = Field(
        default=True,
        description="With dbs: run the search's shaping steps and its top_n once, on every "
        "database's pictures together ('at most 3 per artist' over all of them). False: on each one's own.",
    )
    prefer: str = Field(
        default="order",
        min_length=1,
        description="With dbs: whose post a picture on several of them is -- a rule's "
        "name, as the query schema's prefer lists them: 'order' (the first in the order), "
        "'most_tags', 'score', 'favourites'.",
    )
    text: str | None = Field(
        default=None,
        description="The search text the query was read from: read again for each "
        "database whose search aliases make it mean something else there.",
    )


class SaveArgs(QueryArgs, SitesArgs, SaveChoices):
    """Saving a query's posts with the Save dialog's choices -- from several sites, with
    dbs, each picture once."""

    only_posts: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Only these of the posts the query finds, by id or md5 -- with dbs as "
        "'database:id', the site each is shown from, since an id is another picture on each "
        "site. The query's shaping steps, its top_n and the combine rule are not run again "
        "on them.",
    )
    tag_options_by_site: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="With dbs and tag_files: what one database's tag files do differently "
        "from tag_options, by its name -- {'danbooru': {'categories': ['artist', "
        "'general']}}. A database the save doesn't search is ignored.",
    )


class ProfileArgs(DbArgs):
    """A collection (a saved profile) of one database, by name."""

    name: str = Field(min_length=1, description="The profile's file name, without .json.")
    only: list[str] | None = Field(default=None, description="Only these batches.")


class ProfileRunArgs(ProfileArgs):
    """Running a collection, into its own folder or another."""

    output_dir: str | None = Field(
        default=None,
        description="Save into this folder (an "
        "absolute path) instead of the profile's own: "
        "ComfyUI's input folder, say.",
    )


class ProfileSaveArgs(DbArgs):
    """A collection to write, whole, as plain data."""

    name: str = Field(min_length=1)
    profile: dict[str, Any]


class TemplateArgs(DbArgs):
    """A new collection from one of the profile templates."""

    template: str
    name: str = Field(min_length=1)
    output_dir: str | None = Field(
        default=None,
        description="The folder it saves into; by default downloads/<name>. One that "
        "is not a whole path is in the database's folder.",
    )


class AddBatchArgs(QueryArgs, SitesArgs):
    """A query added to a collection as a batch."""

    profile: str = Field(min_length=1)
    batch: str = Field(min_length=1)
    dest: str | None = Field(
        default=None,
        description="The batch's folder inside the "
        "collection's: another batch's to share it (posts already "
        "saved there are left out), '.' for the collection's own; "
        "by default the batch's name.",
    )


class BatchDestArgs(DbArgs):
    """The folder a collection's batch saves into."""

    profile: str = Field(min_length=1)
    batch: str = Field(min_length=1)
    dest: str | None = None


class BatchQueryArgs(QueryArgs):
    """The search of a collection's batch."""

    profile: str = Field(min_length=1)
    batch: str = Field(min_length=1)


class BatchArgs(DbArgs):
    """One batch of a collection."""

    profile: str = Field(min_length=1)
    batch: str = Field(min_length=1)


class BatchRenameArgs(BatchArgs):
    """A new name for a collection's batch."""

    to: str = Field(description="The batch's new name: a folder name, not another batch's.")
    folder: Literal["rename", "leave"] = Field(
        "rename",
        description=(
            "What happens to the folder the batch saves into under its own name. 'rename': "
            "it takes the new name, with its files and the record of them, so nothing is "
            "fetched again. 'leave': it stays as it is, and the batch saves into a new "
            "folder of its new name, so the next run fetches everything again."
        ),
    )


class SharedQueryArgs(QueryArgs):
    """A query every batch of a collection shares."""

    profile: str = Field(min_length=1)


class SettingsArgs(BaseModel):
    """App settings to change: only the fields given."""

    model_config = _ARGS
    patch: dict[str, Any] = Field(default_factory=dict)


class JobArgs(BaseModel):
    """A job, by its id."""

    model_config = _ARGS
    id: int


def _first_error(exc: ValidationError) -> str:
    from ...errors import located_message

    return located_message(exc.errors()[0])


class ProfileOptionsArgs(ProfileArgs):
    """A collection's saving choices, as the Save dialog edits them."""

    options: SaveChoices = Field(
        description="The collection's choices, as the Save dialog gives them; dest is its folder."
    )


class ListArgs(BaseModel):
    """A post list, by name."""

    model_config = _ARGS
    name: str = Field(min_length=1)


class ListAddArgs(ListArgs):
    """Posts to add to a post list."""

    entries: list[str | int] = Field(min_length=1, description="Post ids or md5s.")


class ListFromFilesArgs(ListArgs):
    """A post list made from the files in a folder, by their md5s."""

    db: str | None = Field(
        default=None, description="The database to count the posts in; the first when not given."
    )
    folder: str = Field(min_length=1, description="The whole path of a folder of files.")
    recursive: bool = Field(default=True, description="Its folders' files too.")


class ListLinkArgs(ListArgs):
    """A post list that is a text file kept elsewhere."""

    path: str = Field(
        min_length=1, description="The whole path of a text file of ids or md5s, one per line."
    )


class PickArgs(BaseModel):
    """A file or folder for the person to choose, in the system's own dialog."""

    model_config = _ARGS
    title: str = Field(default="Choose", max_length=120)


class RevealArgs(DbArgs):
    """A folder to open in the file manager: one the app keeps, a job's or a collection's."""

    folder: (
        Literal["database", "extensions", "themes", "locales", "lists", "sites", "config"] | None
    ) = Field(
        default=None,
        description="A folder the app keeps: the database's own, or one in the config folder.",
    )
    job: int | None = Field(default=None, description="A job's folder.")
    profile: str | None = Field(default=None, description="A collection's folder.")
    batch: str | None = Field(default=None, description="With a collection: a batch's.")
