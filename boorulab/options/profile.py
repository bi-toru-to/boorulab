"""A whole job as data: :class:`Profile`, its :class:`Batch` es, and the run's ledger.

A profile is what a UI names, saves and re-opens, and what ``ws.run(profile)`` and
``boorulab run profile.json`` execute: a shared query, named batches that each state only
what differs, the stages to run, and each stage's options. Queries are stored as plain
JSON-shaped data (:func:`stored_query`), so a profile loads even where a filter it names
has since been renamed, and the bad key is reported with its field path when the profile
is checked (:meth:`Profile.compile_queries`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any, Iterable, Literal, Mapping, Sequence

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from .. import formats
from ..errors import ConfigError, UsageError, validation_message
from ..registry import POOL, POST
from ..tagfiles import TagPipeline
from .query import QueryBase, parse_criteria, query_data, query_model
from .stage_options import DownloadOptions, ImagePolicy, TagFileOptions
from ..field_titles import written_title
from ..i18n import msg
from ..text_input import ENCODING

#: The collection file's format (see :mod:`boorulab.formats`).
PROFILE_FORMAT = 1

#: What a database may be called: letters, digits, spaces, '.', '-' and '_', up to 60,
#: starting with a letter or digit. A batch's sites are named so, and the names go into
#: file names (``3_danbooru.png``, ``5.danbooru.txt``): never a path separator.
DATABASE_NAME = re.compile(r"^[\w][\w .-]{0,59}$")


class Batch(BaseModel):
    """One named selection in a :class:`Profile`: its own criteria, and its folder.

    ``query`` holds only what this batch changes. It is laid over the profile's
    shared ``query`` key by key. So ``{"require": "forest"}`` under a shared
    ``{"min_score": 100, "ratings": ["safe"]}`` has all three. What differs between
    batches is said in each batch, and the rest is said once.
    """

    model_config = ConfigDict(extra="forbid")

    query: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "What this batch changes. Each key replaces the profile's shared value of "
            "the same name; a Query, a mapping or 'require=cat; min_score=100' text."
        ),
    )
    dest: str | None = Field(
        default=None,
        description=(
            "Folder for this batch's files, relative to the profile's output_dir. "
            "Defaults to the batch's name; '.' writes into output_dir itself. Not a "
            "whole path, and without '..': change output_dir to save elsewhere. Each "
            "folder in it is named as a batch is: no device name such as 'con' or 'nul', "
            "and no trailing dot or space. Not the reports' folder, nor inside it."
        ),
    )
    repeats: int | None = Field(
        default=None,
        ge=1,
        description=(
            "A repeat count written into the folder name: '<repeats>_<name>', the "
            "layout ComfyUI's Load Image-Text node reads as 'repeat each image this "
            "often'. None uses the profile's repeats."
        ),
    )

    sites: tuple[str, ...] = Field(
        default=(),
        description=(
            "Other databases searched with this one, by the names the app lists them "
            "under, in order: each picture is saved once, from the first of this "
            "database and these that has it, into the batch's one folder."
        ),
    )
    combine: str = Field(
        default="any",
        min_length=1,
        description=(
            "With sites: which pictures to save, by which databases have them: 'any', "
            "'every', 'only' (this database and none of the others), 'at_least:N', or a "
            "rule an extension adds."
        ),
    )
    shape_across: bool = Field(
        default=False,
        description=(
            "With sites: run the search's shaping steps and its top_n once, on every "
            "site's pictures together ('at most 3 per artist' over all of them, "
            "artists matched by name) rather than on each site's own. The app writes "
            "this for every batch it adds, ticked unless you untick it."
        ),
    )
    prefer: str = Field(
        default="order",
        min_length=1,
        description=(
            "With sites: when a picture is on several of them, which site's post gives its "
            "tags and details: 'order' (the first in the order), 'most_tags', 'score', "
            "'favourites', or a rule an extension adds."
        ),
    )

    @field_validator("query", mode="before")
    @classmethod
    def _query(cls, value: Any) -> dict:
        return stored_query(value) or {}

    @field_validator("sites")
    @classmethod
    def _sites(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for name in value:
            if not DATABASE_NAME.match(name):
                raise ValueError(
                    f"{name!r} is not a database's name: letters, digits, spaces, '.', '-' "
                    "and '_', up to 60"
                )
        if len(set(value)) != len(value):
            raise ValueError("each site is listed once: its place in the list is its priority")
        return value

    @model_validator(mode="after")
    def _combine_needs_sites(self) -> Batch:
        if self.combine != "any" and not self.sites:
            raise ValueError(
                "combine says how this database's pictures meet other sites'; list them in sites"
            )
        if self.shape_across and not self.sites:
            raise ValueError("shape_across shapes several sites together; list them in sites")
        if self.prefer != "order" and not self.sites:
            raise ValueError(
                "prefer says whose post a picture on several sites is; list them in sites"
            )
        return self

    @field_validator("dest")
    @classmethod
    def _dest_stays_inside(cls, value: str | None) -> str | None:
        """A batch's folder is inside the collection's: a whole path, or one that climbs
        out with ``..``, would save where nothing that names the collection's folder --
        a plan, a ComfyUI node's input folder -- says it does."""
        if value is None:
            return value
        from ..paths import safe_name

        both = (PurePosixPath(value), PureWindowsPath(value))
        if any(p.is_absolute() or p.drive or p.root or ".." in p.parts for p in both):
            raise ValueError(
                "dest is a folder inside the collection's folder: not a whole path, "
                "and without '..'; change output_dir to save somewhere else"
            )
        # Each folder named as a batch's name is: no device name (con, nul), no trailing
        # dot or space, no character a system refuses -- the same folder on every one.
        for part in both[1].parts:
            if safe_name(part) != part:
                raise ValueError(
                    f"{part!r} in dest cannot be a folder name; try {safe_name(part)!r}"
                )
        return value

    @model_validator(mode="after")
    def _repeats_need_a_folder(self) -> Batch:
        if (
            self.repeats is not None
            and self.dest is not None
            and PurePath(self.dest).name in ("", ".")
        ):
            raise ValueError(
                "repeats names a folder '<repeats>_<name>', so dest cannot be "
                "'.'; give the batch a folder of its own"
            )
        return self


class HistoryOptions(BaseModel):
    """The ledger a run keeps (:meth:`Workspace.history`), and how a run uses it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = Field(
        default=True,
        title="Keep a record",
        description=(
            "Record what each run selected and what landed, so the posts a run did not "
            "get are always one call away: history.unobtained()."
        ),
    )
    name: str | None = Field(
        default=None, description="The ledger's name. None uses the profile's name."
    )
    skip_obtained: bool = Field(
        default=False,
        description=(
            "Leave out posts an earlier run of this ledger already obtained. The "
            "downloader skips files it can see on disk anyway; this is for when it "
            "cannot: a resize that replaced the originals, or files moved elsewhere."
        ),
    )


#: Which posts a post id file lists: every one the batch selected, those saved now,
#: those already there from before, those that could not be had.
PostIdList = Literal["selected", "saved", "already_there", "failed"]


class ReportOptions(BaseModel):
    """What a run writes about itself beside what it saves: a summary, each step's
    outcome per batch, and text files of post ids. An id file has an id (or md5) a line,
    which BooruLab reads as a post list: link it, then search it or leave it out."""

    model_config = ConfigDict(frozen=True, extra="forbid", field_title_generator=written_title)

    folder: str | None = Field(
        default="_reports",
        description="Where reports go, relative to the output folder. Empty writes no "
        "reports, and post id files then go in each batch's own folder.",
    )
    summary: bool = Field(
        default=True,
        description="run.json: the run's batches, what each step did, and how long it took.",
    )
    tables: Literal["parquet", "csv", "none"] = Field(
        default="parquet",
        description="Each step's outcome per batch (every post "
        "fetched, already there or failed, and where it went), as parquet (small, for "
        "tools) or csv (opens in a spreadsheet).",
    )
    post_ids: frozenset[PostIdList] = Field(
        default_factory=frozenset,
        description="Text files of post ids, per batch: selected, saved, already_there, failed.",
    )
    post_ids_as: Literal["id", "md5"] = Field(
        default="id", description="Write ids, or md5s (the same image on every site)."
    )
    post_ids_in: Literal["reports", "batch"] = Field(
        default="reports",
        description="Beside the batch's reports, or in the batch's own folder, beside its files.",
    )

    @field_validator("folder")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return value.strip() or None if isinstance(value, str) else value


#: The stages a new profile runs. Resizing is opt-in: it needs a policy to mean anything.
DEFAULT_STAGES = ("download", "tag_files")


class Profile(BaseModel):
    """A whole job as data: what to select, and what to do with it. The app calls it a
    collection.

    For example::

        profile = Profile(
            name="scenery",
            query={"min_score": 50},
            batches={"forest": {"require": "forest"}, "lake": {"require": "lake"}},
            output_dir="saved",
        )
        print(profile.batch_names())  # ['forest', 'lake']

    A UI names, saves and opens it, and ``ws.run(profile)`` and ``boorulab run
    profile.json`` run it. One profile can hold several **batches**. They are named
    selections that share the profile's ``query`` and differ only where each says so.
    Each batch gets its own folder under ``output_dir`` and goes through the same
    **stages**: download, tag files, resize, or any stage a recipe registers.

    Queries are held as plain dicts, not as query objects. A profile can then be
    loaded before the registry knows every filter, and an older saved profile still
    loads after a filter is renamed. A bad key is reported, with its field path, when
    the profile is checked or run (see :meth:`compile_queries`).
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = ""
    site: str | None = Field(
        default=None,
        description=(
            "The site this profile is written for, whose ratings, categories and "
            "attributes it uses. A run refuses a database built from another. None runs on "
            "whichever site the database is."
        ),
    )
    output_dir: str = Field(
        default=".",
        description=(
            "Where a run writes: a folder per batch, and the reports. One that is not "
            "a whole path is in the folder 'boorulab run' is run from; the app puts it "
            "in the database's folder."
        ),
    )
    repeats: int | None = Field(
        default=None,
        ge=1,
        description=(
            "A repeat count for every batch that does not set its own: each folder "
            "becomes '<repeats>_<name>', the layout ComfyUI's Load Image-Text node "
            "reads."
        ),
    )
    query: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Criteria every batch shares. With no batches, the profile's one selection "
            "(named after the profile)."
        ),
    )
    pool_query: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Pool criteria every batch shares: when set, a batch takes only posts in "
            "the matching pools, the same as query={'in_pool': ...}."
        ),
    )
    batches: dict[str, Batch] = Field(
        default_factory=dict,
        description=(
            "Named selections, each a Batch or just its criteria. Run in the order "
            "given; every one is checked before the first starts."
        ),
    )
    stages: tuple[str, ...] = Field(
        default=DEFAULT_STAGES,
        description=(
            "What happens to each batch: 'download', 'tag_files', 'resize', or a stage "
            "a recipe registered. They run in their registered order, whatever the "
            "order here, so a resize always sees the tag files it should carry along."
        ),
    )
    download: DownloadOptions = Field(default_factory=DownloadOptions)
    tag_files: TagFileOptions = Field(default_factory=TagFileOptions)
    tag_pipeline: TagPipeline | None = Field(
        default=None,
        description=(
            "A tag pipeline used instead of tag_files' switches, for anything they "
            "cannot say. tag_files.write_tag_counts still applies."
        ),
    )
    tag_files_by_site: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description=(
            "In a batch that searches several sites: tag_files options one database's "
            "pictures take differently, by the database's name, e.g. {'danbooru': "
            "{'categories': ['artist', 'general']}} where e621's list names a category "
            "Danbooru lacks. Only what differs; the rest is tag_files'. other_sites and "
            "other_sites_name are the batch's, set in tag_files."
        ),
    )
    images: ImagePolicy = Field(default_factory=ImagePolicy)
    history: HistoryOptions = Field(default_factory=HistoryOptions)
    stage_options: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description=(
            "Options for stages registered by a recipe or plugin, by stage name. Kept "
            "as plain data so the profile loads even where that stage's code is absent."
        ),
    )
    reports: ReportOptions = Field(
        default_factory=ReportOptions,
        description="What each run writes about itself: where, a summary, each step's "
        "outcome per batch, post id files (ReportOptions).",
    )

    @model_validator(mode="before")
    @classmethod
    def _format(cls, data: Any) -> Any:
        """A saved collection names its format; one from a newer BooruLab is refused."""
        if isinstance(data, dict) and formats.KEY in data:
            data = formats.without(data, PROFILE_FORMAT, "this collection")
        return data

    @model_validator(mode="after")
    def _batches_beside_the_reports(self) -> Profile:
        """No batch saves among the reports: its pictures would be mixed with each
        batch's reports, and a run would write into the folder it saves."""
        for name in self.batches:
            if self.meets_the_reports(name):
                raise ValueError(
                    f"batch {name!r} would save into the reports' folder "
                    f"{self.reports.folder!r}, or keep its reports where run.json is; give "
                    "it another name or folder, or move the reports with reports.folder"
                )
        return self

    @model_validator(mode="before")
    @classmethod
    def _reports_dir(cls, data: Any) -> Any:
        """A profile from before ``reports``: its ``reports_dir`` is the folder."""
        if isinstance(data, dict) and "reports_dir" in data:
            data = dict(data)
            folder = data.pop("reports_dir")
            data["reports"] = {**(data.get("reports") or {}), "folder": folder}
        return data

    @field_validator("query", mode="before")
    @classmethod
    def _shared_query(cls, value: Any) -> dict:
        """Store queries exactly as JSON would represent them.

        ``Query.model_dump()`` yields tuples and frozensets, which JSON flattens to
        lists. Without canonicalising here, saving a profile and loading it back would
        produce an unequal object -- surprising on its own, and a real problem for a UI
        that compares the loaded profile against the edited one to detect changes.
        """
        return stored_query(value) or {}

    @field_validator("pool_query", mode="before")
    @classmethod
    def _pool_query(cls, value: Any) -> dict | None:
        return stored_query(value, POOL)

    @field_validator("batches", mode="before")
    @classmethod
    def _batches(cls, value: Any) -> dict | None:
        """A batch may be given as just its criteria: a Query, a mapping or text."""
        if not value:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("batches must be a mapping of name to batch")
        out = {}
        for name, item in value.items():
            if isinstance(item, Batch) or (
                isinstance(item, Mapping) and item and set(item) <= set(Batch.model_fields)
            ):
                out[name] = item
            else:
                out[name] = {"query": item}
        return out

    @field_validator("batches")
    @classmethod
    def _batch_names(cls, value: Any) -> Any:
        from ..paths import safe_name

        for name in value:
            if not name or safe_name(name) != name:
                raise ValueError(
                    f"batch name {name!r} cannot be a folder name; try {safe_name(name)!r}"
                )
        return value

    @field_validator("stages", mode="before")
    @classmethod
    def _stage_list(cls, value: Any) -> tuple:
        if isinstance(value, str):
            value = [part.strip() for part in value.split(",")]
        names = [str(v).strip() for v in value]
        if any(not n for n in names):
            raise ValueError("a stage name cannot be empty")
        duplicated = sorted({n for n in names if names.count(n) > 1})
        if duplicated:
            raise ValueError(f"stages listed twice: {duplicated}")
        return tuple(names)

    @field_validator("tag_files_by_site")
    @classmethod
    def _tag_files_by_site(
        cls, value: dict[str, dict[str, Any]], info: ValidationInfo
    ) -> dict[str, dict[str, Any]]:
        if not value:
            return value
        if info.data.get("tag_pipeline") is not None:
            raise ValueError(
                "a tag pipeline replaces tag_files for every site; set its steps for one "
                "site in tag_files_by_site, or leave the pipeline out"
            )
        base = info.data.get("tag_files") or TagFileOptions()
        for name, changes in value.items():
            if not DATABASE_NAME.match(name):
                raise ValueError(f"{name!r} is not a database's name")
            batch_wide = sorted(set(changes) & {"other_sites", "other_sites_name"})
            if batch_wide:
                raise ValueError(
                    f"{name}: {', '.join(batch_wide)} is the batch's, for every site; "
                    "set it in tag_files"
                )
            try:
                _merged_tag_files(base, changes)
            except ValidationError as exc:
                problem = exc.errors()[0]
                where = ".".join(str(p) for p in problem.get("loc", ()))
                raise ValueError(
                    f"{name}: {where}: {str(problem.get('msg', exc)).removeprefix('Value error, ')}"
                ) from None
        return value

    @field_validator("tag_pipeline", mode="before")
    @classmethod
    def _pipeline(cls, value: Any) -> dict | TagPipeline | None:
        if isinstance(value, str):
            return TagPipeline.from_json(value)
        return value

    # -- the selections -----------------------------------------------------------

    def batch_names(self) -> list[str]:
        """The batches, in the order they run. A profile without batches has one, under
        its own name."""
        return list(self.batches) or [self.name]

    def batch_query(self, name: str) -> dict[str, Any]:
        """All the criteria for one batch, as plain data: the shared ones, then the
        batch's own.

        An unknown batch name raises a ConfigError that lists the batches.
        """
        if self.batches:
            if name not in self.batches:
                raise ConfigError(
                    msg(
                        "no batch named {name!r}; this collection has {batches}",
                        name=name,
                        batches=", ".join(self.batches),
                    ),
                    field_path=("batches",),
                    input_value=name,
                )
            merged = {**self.query, **self.batches[name].query}
        elif name == self.name:
            merged = dict(self.query)
        else:
            raise ConfigError(
                msg(
                    "no batch named {name!r}; a collection without batches has one, named after the collection ({name2!r})",
                    name=name,
                    name2=self.name,
                ),
                field_path=("batches",),
                input_value=name,
            )
        if self.pool_query is not None and not {"in_pool", "pools"} & set(merged):
            merged["in_pool"] = self.pool_query
        return merged

    def batch_folder(self, name: str) -> str:
        """A batch's folder relative to ``output_dir``: its ``dest`` or its name, with
        ``<repeats>_`` before the last part when the batch or profile sets repeats."""
        batch = self.batches.get(name)
        relative = PurePath(batch.dest if batch is not None and batch.dest else name)
        repeats = batch.repeats if batch is not None and batch.repeats else self.repeats
        if repeats and relative.name not in ("", "."):
            relative = relative.with_name(f"{repeats}_{relative.name}")
        return str(relative)

    def meets_the_reports(self, name: str) -> bool:
        """Whether the batch ``name`` would save into the reports' folder or a folder
        inside it, or keep its own reports (``<reports>/<name>``) where the run's
        report, ``run.json``, is. Folder names are compared as Windows and macOS
        compare them, ignoring case."""
        if not self.reports.folder:
            return False

        def parts(path: str) -> tuple[str, ...]:
            return tuple(p.casefold() for p in PureWindowsPath(path).parts)

        # Reports in the collection's folder itself ('.') hold no folder of their own.
        reports = parts(self.reports.folder)
        own = parts(self.batch_folder(name))
        return bool(reports) and own[: len(reports)] == reports or name.casefold() == "run.json"

    def batch_sites(self, name: str) -> tuple[tuple[str, ...], str]:
        """The other databases a batch searches with this one, in the order they are
        preferred, and how their pictures combine. A batch of one site gives ``((),
        "any")``."""
        batch = self.batches.get(name)
        return (batch.sites, batch.combine) if batch is not None else ((), "any")

    def tag_files_for(self, db: str | None) -> TagFileOptions:
        """The tag file options that one database's pictures take in a batch of several
        sites: ``tag_files``, with what ``tag_files_by_site`` changes for that
        database."""
        changes = self.tag_files_by_site.get(db or "")
        return _merged_tag_files(self.tag_files, changes) if changes else self.tag_files

    def for_site(self, db: str | None) -> Profile:
        """This profile as one database's part of a several-site batch runs it, with
        that database's own tag file options. It is the profile itself when nothing
        differs."""
        if not db or db not in self.tag_files_by_site:
            return self
        return self.model_copy(update={"tag_files": self.tag_files_for(db)})

    def batch_shape_across(self, name: str) -> bool:
        """Whether a batch's shaping runs on its sites' pictures together."""
        batch = self.batches.get(name)
        return bool(batch is not None and batch.shape_across)

    def batch_prefer(self, name: str) -> str:
        """Whose post a picture comes with when it is on several of a batch's sites: the
        name of a :mod:`~boorulab.prefer` rule. It is ``"order"`` for a batch of one
        site."""
        batch = self.batches.get(name)
        return batch.prefer if batch is not None else "order"

    def batch_dest(self, name: str) -> str:
        """Where a batch's files go: ``output_dir/<batch_folder>``, as text."""
        return str(PurePath(self.output_dir) / self.batch_folder(name))

    def compile_queries(self, only: Iterable[str] | None = None) -> dict[str, QueryBase]:
        """Every batch's query, checked, in order. A bad key raises a ConfigError that
        names the field.

        Nothing touches the disk or the database, so a UI can call it on every edit.
        The field path points at where the bad key was set, either the batch or the
        shared query, so the UI can mark the right widget.

        ``only`` checks some batches, by name.
        """
        from pydantic import ValidationError

        model = query_model(POST)
        names = self.batch_names()
        if only is not None:
            wanted = list(only)
            for name in wanted:
                self.batch_query(name)  # raises for an unknown name
            names = [n for n in names if n in wanted]
        compiled: dict[str, QueryBase] = {}
        for name in names:
            merged = self.batch_query(name)
            try:
                compiled[name] = model.model_validate(merged)
            except ValidationError as exc:
                item = exc.errors()[0]
                loc = tuple(item.get("loc", ()))
                message = validation_message(item)
                where = f"batch {name!r}: " if self.batches else ""
                raise ConfigError(
                    msg(
                        "{where}{loc}: {message}",
                        where=where,
                        loc=".".join(map(str, loc)) or "query",
                        message=message,
                    ),
                    field_path=self.query_field_path(name, loc),
                    input_value=item.get("input"),
                ) from None
        return compiled

    def query_field_path(self, batch: str, loc: Sequence[str | int]) -> tuple:
        """Where in this profile a batch's query key was set.

        A batch's criteria come from three places: the batch's own query, the shared
        query and ``pool_query``. So an error about ``require`` must say which one to
        fix: ``("batches", "forest", "query", "require")`` or ``("query",
        "require")``.
        """
        loc = tuple(loc)
        key = loc[0] if loc else None
        if batch in self.batches and key in self.batches[batch].query:
            return ("batches", batch, "query", *loc)
        if key == "in_pool" and self.pool_query is not None and "in_pool" not in self.query:
            return ("pool_query", *loc[1:])
        return ("query", *loc)

    def build_query(self, model: type[QueryBase]) -> QueryBase:
        """Check the shared query dict and return it as a query object."""
        return model.model_validate(self.query)

    # -- persistence ---------------------------------------------------------------
    #
    # These exist because the obvious call is the wrong one. ``model_dump()`` returns
    # Python objects, and several fields are frozensets and tuples, so
    # ``json.dumps(profile.model_dump())`` raises TypeError -- which is precisely what
    # a UI's "save profile" button would do first. ``mode="json"`` is the fix, but
    # requiring every caller to know that is a trap, so the round trip is a method.

    def to_json(self, *, indent: int = 2) -> str:
        """The profile as JSON text. :meth:`from_json` reads back exactly the same
        profile.

        A tag pipeline that holds Python code cannot be written as JSON, and leaving
        it out would change what the profile does without saying so. So it is
        refused, by name.

        ``indent`` is how many spaces the JSON is indented by.

        The refusal is a ConfigError.
        """
        held = (
            (("tag_pipeline", "ops"), self.tag_pipeline.ops if self.tag_pipeline else ()),
            (("tag_files", "steps"), self.tag_files.steps),
        )
        for where, ops in held:
            for index, op in enumerate(ops):
                if op.callback:
                    raise ConfigError(
                        msg(
                            "{where} step {index} ({op}) is Python code and cannot be saved in a collection's file; keep it in a recipe, or replace it with declarative steps",
                            where=where[0],
                            index=index + 1,
                            op=op.op,
                        ),
                        field_path=(*where, index),
                        input_value=op.op,
                    )
        return json.dumps(
            {formats.KEY: PROFILE_FORMAT, **self.model_dump(mode="json")},
            indent=indent,
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, text: str) -> Profile:
        """The profile that ``text`` holds, as :meth:`to_json` writes it."""
        data = json.loads(text)
        # Checked here too: inside validation, pydantic would wrap the error.
        formats.check(data, PROFILE_FORMAT, "this collection")
        return cls.model_validate(data)

    def save(self, path: Path | str) -> Path:
        """Write the profile to the file at ``path``, and return that path."""
        from pathlib import Path

        from ..paths import atomic_write

        target = Path(path)
        text = self.to_json()  # first: a refused profile must not leave a folder behind
        with atomic_write(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return target

    @classmethod
    def load(cls, path: Path | str) -> Profile:
        """The profile in the file at ``path``, as :meth:`save` writes it."""
        from pathlib import Path

        return cls.from_json(Path(path).read_text(encoding=ENCODING))


def stored_query(value: Any, entity: str = POST) -> dict[str, Any] | None:
    """A query as a profile stores it: plain, JSON-shaped data, not yet validated.

    Accepts a query instance (only what differs from the defaults is kept), a mapping
    (kept as given, so a saved profile whose filter was since renamed still loads), or
    ``"require=cat; min_score=100"`` text.
    """
    if value is None:
        return None
    if isinstance(value, QueryBase):
        if value.entity != entity:
            raise ConfigError(
                msg(
                    "expected a {entity} query, got a {entity2} query",
                    entity=entity,
                    entity2=value.entity,
                )
            )
        value = query_data(value)
    elif isinstance(value, str):
        value = parse_criteria(value, entity)
    elif not isinstance(value, Mapping):
        raise ConfigError(
            msg(
                "expected a {entity} query, a mapping or a criteria string, not {name}",
                entity=entity,
                name=type(value).__name__,
            )
        )
    return json.loads(json.dumps(dict(value), default=_json_default))


def _json_default(value: Any) -> list:
    """Make Query.model_dump() output JSON-serialisable.

    Sets are sorted so the encoding is deterministic; validating the profile back into
    a query turns the list into a frozenset again, so nothing is lost.
    """
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, tuple):
        return list(value)
    raise UsageError(f"cannot serialise {type(value).__name__} into a profile")


__all__ = [
    "Batch",
    "DEFAULT_STAGES",
    "HistoryOptions",
    "Profile",
    "stored_query",
]


def _merged_tag_files(base: TagFileOptions, changes: Mapping[str, Any]) -> TagFileOptions:
    """``base`` with ``changes`` over it, checked as a whole."""
    return TagFileOptions.model_validate({**base.model_dump(exclude_unset=True), **changes})
