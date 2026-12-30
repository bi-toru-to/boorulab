"""What each built-in stage takes: the download, tag-file and image settings.

:class:`DownloadOptions` (with :class:`CdnLayout`, the site's CDN variant and host),
:class:`TagFileOptions` -- the tag-file switches, the simple form a GUI shows,
compiling to a :class:`~boorulab.tagfiles.TagPipeline` -- and :class:`ImagePolicy`. Each
is a frozen pydantic model, so it saves inside a profile and has a JSON Schema a UI
builds its form from. Names that are the site's words -- a category, a CDN variant --
are checked against a site by ``check(site)`` before a run, not at construction, which
has no site.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Iterator, Literal, Mapping

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from .._version import __version__
from ..field_titles import written_title
from ..i18n import msg
from ..units import DOWNLOAD_CONCURRENCY, DOWNLOAD_SPLITS

#: What a name may not hold on any of the systems BooruLab runs on.
_NOT_IN_NAMES = set('<>:"\\|?*')


def check_name_template(
    value: str,
    *,
    allowed: tuple[str, ...],
    needs: tuple[tuple[str, ...], ...],
    folders: bool,
) -> str:
    """A small name template, ``{name}.{database}.txt``: only the ``allowed`` fields, one
    of each group in ``needs``, no character a file name can't hold, and with
    ``folders`` a ``/`` for a folder inside the batch's -- never out of it."""
    import re

    used = re.findall(r"\{([^{}]*)\}", value)
    unknown = sorted({u for u in used if u not in allowed})
    if unknown:
        raise ValueError(
            f"{', '.join('{' + u + '}' for u in unknown)} can't be used here; use "
            + ", ".join("{" + a + "}" for a in allowed)
        )
    for group in needs:
        if not any(g in used for g in group):
            raise ValueError(f"needs {' or '.join('{' + g + '}' for g in group)}")
    bare = re.sub(r"\{[^{}]*\}", "", value)
    if "{" in bare or "}" in bare:
        raise ValueError("a brace that opens no field: write a field as {database}")
    bad = sorted(_NOT_IN_NAMES & set(bare)) + (["/"] if not folders and "/" in bare else [])
    if bad or any(ord(c) < 32 for c in bare):
        raise ValueError(f"a name can't hold {' '.join(bad) or 'a control character'}")
    if folders and (value.startswith("/") or value.endswith("/") or ".." in value.split("/")):
        raise ValueError("a folder here is inside the batch's folder: no leading '/' or '..'")
    return value


if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site
    from ..tagfiles.opbase import TagOp
    from ..tagfiles.pipeline import TagPipeline


# --------------------------------------------------------------------- stage options


class CdnLayout(BaseModel):
    """Which of the site's files to fetch, and from which host.

    This is data, not code in the downloader, because sites change their layouts and
    add redirects. The shape of a path is the site's own
    (:attr:`boorulab.sites.Site.cdn`). This chooses among the site's variants, and
    can point at another host, such as a mirror or a test server.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", field_title_generator=written_title)

    base_url: str | None = Field(
        default=None,
        description=(
            "Root of the static file host, without a trailing slash. None uses the "
            "site's own (e.g. e621's, https://static1.e621.net/data)."
        ),
    )
    variant: str = Field(
        default="original",
        pattern=r"^[A-Za-z0-9_]+$",
        description=(
            "Which of the site's files to fetch. 'original' is the post as uploaded. e621 "
            "also has 'sample', a downscaled copy that is far smaller and useful for a "
            "trial run but does not exist for every post, and 'preview', its "
            "thumbnail."
        ),
    )

    @field_validator("base_url")
    @classmethod
    def _no_trailing_slash(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError(f"base_url must be an http(s) URL, got {value!r}")
        return cleaned

    def check(self, site: Site | None = None, *, field_path: tuple = ("cdn",)) -> None:
        """Raise unless ``site`` has this variant. Without ``site``, the default site is
        checked."""
        from ..sites import site_of

        site_of(site).url_rule(self.variant, field_path=(*field_path, "variant"))


class DownloadOptions(BaseModel):
    """The downloader's settings: where files come from, their names, and how many are
    fetched at once."""

    model_config = ConfigDict(frozen=True, extra="forbid", field_title_generator=written_title)

    cdn: CdnLayout = Field(
        default_factory=CdnLayout, description="Where post files are fetched from."
    )
    filename: str = Field(
        default="{id}",
        description=(
            "How saved files are named, as a template over post attributes, e.g. "
            "'{id}', '{md5}', '{artist|slug}_{id:07d}' or '{date:%Y-%m}/{id}'. A '/' "
            "makes a subdirectory. The extension is appended automatically and always "
            "matches the file actually saved. See 'boorulab attributes' for what a post "
            "has."
        ),
        json_schema_extra={"x-widget": "template"},
    )
    subdir: str = Field(
        default="",
        description=(
            "A subdirectory under the output directory, also a template, e.g. '{ext}' "
            "splits by file type, '{media}' by media "
            "type, and '{rating}/{year}' nests. Empty for a flat directory, which is "
            "usually easier to point another tool at."
        ),
        json_schema_extra={"x-widget": "template"},
    )
    on_collision: Literal["suffix", "error"] = Field(
        default="suffix",
        description=(
            "What to do when two posts render to the same name, which a template "
            "without {id} or {md5} can easily do. 'suffix' appends _<id> to every "
            "post in the clash, and 'error' refuses to plan the run."
        ),
    )
    clash_suffix: str = Field(
        default="_{database}",
        min_length=1,
        max_length=80,
        description=(
            "When a batch searches several sites and two sites' files would get the same "
            "name: what each one gets before its extension. {database} is the database's "
            "name, {site} the site's own (e621); one of them is needed. '_{database}' "
            "makes 3_danbooru.png, '-from-{site}' 3-from-danbooru.png."
        ),
    )
    concurrency: int = Field(
        default=DOWNLOAD_CONCURRENCY,
        ge=1,
        le=256,
        description=(
            "The most transfers at once. It is a ceiling rather than a fixed number, "
            "because it is lowered automatically while the server pushes back. Small "
            "files are limited by latency, so this is the main control on throughput. "
            "Measured on 200 files of ~220 KB: 16 gave 10.9 MB/s and 64 gave 18.1 MB/s."
        ),
    )
    adaptive_concurrency: bool = Field(
        default=True,
        description=(
            "Halve the number of transfers in flight on every 429 or 503, and recover "
            "one slot per stretch of clean responses. Turn off only to reproduce a "
            "fixed load: a 429 is then one of a file's tries, and the save waits only if "
            "the site says for how long."
        ),
    )
    min_concurrency: int = Field(
        default=2,
        ge=1,
        le=64,
        description="How far adaptive_concurrency may reduce the ceiling.",
    )
    max_retry_after: float = Field(
        default=120.0,
        gt=0,
        description=(
            "The longest a save waits when a site asks it to (a Retry-After header). When a "
            "site asks for longer, the save asks it for nothing more, or leaves out the one "
            "file it calls busy, and the next save into the folder fetches the rest. A save "
            "also gives up on a site that has refused every request for this long with 'too "
            "many requests'."
        ),
    )
    split_large_files: int = Field(
        default=DOWNLOAD_SPLITS,
        ge=1,
        le=32,
        description=(
            "The most range requests to open within a single file, like aria2's -x. "
            "Above about a megabyte, a single connection limits throughput more than "
            "the link does, so a batch of a few large files is much faster when split. "
            "1 turns splitting off."
        ),
    )
    min_split_size: int = Field(
        default=256 * 1024,
        ge=64 * 1024,
        description=(
            "Do not make a segment smaller than this, like aria2's -k. It stops a "
            "small file from being cut into pieces whose request overhead costs more "
            "than the parallel requests save. It is lower than aria2's 1 MB on "
            "purpose. In a realistic mixed batch, most of the bytes are in files "
            "between 0.5 and 2 MB, and a 1 MB floor would leave each of them on a "
            "single connection. Measured on 120 files averaging 1 MB, dropping the floor "
            "from 1 MB to 256 KB moved the median from 9.31s to 5.35s."
        ),
    )
    max_retries: int = Field(
        default=4,
        ge=0,
        le=20,
        description=(
            "Attempts after the first before a post is called failed. Being told 'too many "
            "requests' (429) is not one of them: the save waits, unless this is 0."
        ),
    )
    timeout: float = Field(default=60.0, gt=0, description="Per-request timeout in seconds.")
    connect_timeout: float = Field(
        default=15.0, gt=0, description="Seconds to wait for the connection itself."
    )
    backoff_base: float = Field(
        default=0.5,
        gt=0,
        description=(
            "The first retry delay in seconds. It doubles with each attempt, with jitter "
            "so that a burst of failures does not retry in lockstep. It is used "
            "when the server doesn't say how long to wait, and it is the shortest rest "
            "after a 429."
        ),
    )
    backoff_max: float = Field(
        default=30.0, gt=0, description="Ceiling on the doubling retry delay."
    )
    resume: bool = Field(
        default=True, description="Continue a partial .part file with a Range request."
    )
    verify_size: bool = Field(
        default=True,
        description=(
            "Compare the finished file against file_size from the database, and treat "
            "a mismatch as corruption rather than success."
        ),
    )
    verify_md5: bool = Field(
        default=True,
        description=(
            "Check each original fetched from the site against the md5 the site "
            "publishes for it, and treat a mismatch as corruption. Samples and files "
            "from a post's other sources have no published md5 and are not checked."
        ),
    )
    check_free_space: bool = Field(
        default=True,
        description=(
            "Refuse to start when the folder's disk cannot hold the files still to "
            "fetch. Only sizes the database knows are counted."
        ),
    )
    max_speed: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Bytes per second at most, across every transfer, so a save can share the "
            "connection. None for no limit."
        ),
    )
    skip_existing: bool = Field(
        default=True,
        description=(
            "Leave a file already on disk alone. With verify_size on, 'already there' "
            "means the length matches the database, not merely that the name exists. A "
            "file of another length isn't replaced either, but is reported, unless an "
            "earlier run saved it there. When this is off, every file in the way is replaced."
        ),
    )

    @field_validator("clash_suffix")
    @classmethod
    def _clash_suffix(cls, value: str) -> str:
        return check_name_template(
            value, allowed=("database", "site"), needs=(("database", "site"),), folders=False
        )

    check_existing_md5: bool = Field(
        default=False,
        description=(
            "Before leaving a file already on disk alone, check it against the md5 the "
            "site publishes for the post. A different file is never overwritten: the "
            "post is reported as failed, naming the file in its way. This is slower, "
            "since every file already there is read. A save from several sites turns it "
            "on, because two sites' files can meet under one name."
        ),
    )
    try_alt_sources: bool = Field(
        default=True,
        description="For posts the CDN no longer has, try the URLs in the source column.",
    )
    user_agent: str = Field(
        default=f"boorulab/{__version__}",
        description=(
            "Sent with every request. Some hosts require a descriptive one naming a "
            "contact, and refuse anonymous or unusual clients."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _translate_shorthands(cls, data: Any) -> Any:
        """Accept the naming shorthands by rewriting them as templates.

        ``filename_from``, ``subdir_by`` and ``pool_index_prefix`` are a closed set of
        naming options; the templates express all of them and everything they cannot.
        Translating here means one code path renders every name, and a profile or
        recipe that uses the shorthands gets the paths they have always meant.
        """
        if not isinstance(data, Mapping):
            return data
        old = {k: data[k] for k in _NAMING_SHORTHANDS if k in data}
        if not old:
            return data
        data = {k: v for k, v in data.items() if k not in _NAMING_SHORTHANDS}
        if ("filename_from" in old or "pool_index_prefix" in old) and "filename" in data:
            raise ValueError("give either filename or filename_from, not both")
        if "subdir_by" in old and "subdir" in data:
            raise ValueError("give either subdir or subdir_by, not both")
        if "filename_from" in old or old.get("pool_index_prefix"):
            source = old.get("filename_from", "id")
            if source not in ("id", "md5"):
                raise ValueError(f"filename_from must be 'id' or 'md5', not {source!r}")
            prefix = "{pool_position:04d}_" if old.get("pool_index_prefix") else ""
            data["filename"] = prefix + "{" + source + "}"
        if "subdir_by" in old:
            try:
                data["subdir"] = _SUBDIR_BY[old["subdir_by"]]
            except KeyError:
                raise ValueError(
                    f"subdir_by must be one of {sorted(_SUBDIR_BY)}, not {old['subdir_by']!r}"
                ) from None
        return data

    @field_validator("filename")
    @classmethod
    def _valid_filename(cls, value: str) -> str:
        from ..template import stem_template

        stem_template(value, field_path=("filename",))
        return value

    @field_validator("subdir")
    @classmethod
    def _valid_subdir(cls, value: str) -> str:
        from ..template import Template

        if value:
            Template(value, field_path=("subdir",))
        return value


_NAMING_SHORTHANDS = ("filename_from", "subdir_by", "pool_index_prefix")
#: What subdir_by may be. 'ext' means the site's extension, not the saved one: a
#: sample-variant webp of a png post is under png/.
_SUBDIR_BY = {"none": "", "ext": "{file_ext}", "media": "{media}"}


def _tag_file(path: str, *, field_path: tuple = ("remove_tags_file",)) -> tuple[str, ...]:
    """The tags a file lists, one per line; blank lines and ``#`` comments skipped."""
    from pathlib import Path

    from ..errors import ConfigError
    from ..text_input import ENCODING

    try:
        text = Path(path).expanduser().read_text(encoding=ENCODING, errors="replace")
    except OSError:
        raise ConfigError(
            msg("no file of tags at {path}", path=path), field_path=field_path, input_value=path
        ) from None
    names = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return tuple(dict.fromkeys(n for n in names if n))


def _as_step(item: Any) -> Any:
    """A tag op from a step as saved -- ``{"op": name, ...settings}`` -- or as built in
    Python. The registry is read here, so an extension's op is a step like any other."""
    from pydantic import ValidationError

    from ..tagfiles import TagOp
    from ..tagfiles.opbase import _op_class, left_empty

    if isinstance(item, TagOp):
        return item
    if not isinstance(item, Mapping) or not isinstance(item.get("op"), str):
        raise ValueError("a step is a tag op's name and settings: {'op': 'dedupe'}")
    op = _op_class(item["op"])
    try:
        return op.model_validate(dict(item))
    except ValidationError as exc:
        error = exc.errors()[0]
        where = ".".join(map(str, error.get("loc", ())))
        raise ValueError(
            left_empty(op, error) or f"{item['op']}: {where + ': ' if where else ''}{error['msg']}"
        ) from None


#: One of :attr:`TagFileOptions.steps`: a tag op, read from its saved form.
_Step = Annotated[Any, BeforeValidator(_as_step)]


class TagFileOptions(BaseModel):
    """How a post's tags become its tag file (the ``.txt`` beside it), as the switches a
    form shows.

    They compile to a :class:`~boorulab.tagfiles.TagPipeline` (:meth:`to_pipeline`),
    and the pipeline is what runs. What these switches cannot say goes in ``steps``,
    which takes any registered tag step, an extension's included. Beyond that, a
    recipe can write a whole pipeline.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", field_title_generator=written_title)

    enabled: bool = Field(
        default=True,
        description=(
            "Write a sidecar .txt of tags beside each post. In a profile, leaving "
            "'tag_files' out of its stages does the same."
        ),
    )
    tag_sep: str = Field(
        default=", ",
        min_length=1,
        description="String placed between tags in the file. ', ' or ' ' are usual.",
    )
    categories: tuple[str, ...] | None = Field(
        default=None,
        description=(
            "Which tag categories to write, in the order they appear, by the site's "
            "names. None uses the site's own order (on e621: artist, copyright, "
            "character, species, general, meta, lore)."
        ),
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    )
    reorder_tags: bool = Field(
        default=True, description="Group tags by category using the order above."
    )
    prepend_tags: tuple[str, ...] = Field(
        default=(),
        description=(
            "Tags written before the post's own, e.g. a collection's name. Each may "
            "use post attributes, e.g. '{rating}' or 'year_{date:%Y}'. To write the artist as "
            "'by name', use prefixes rather than a second artist tag here."
        ),
    )
    append_tags: tuple[str, ...] = Field(
        default=(), description="Tags written after the post's own. Templates work too."
    )
    remove_tags: frozenset[str] = Field(
        default=frozenset(),
        description=(
            "Tags dropped from every file, by name, where '*' matches any run of "
            "characters (e.g. '*_(artwork)'). These are names, not templates: to leave "
            "out every artist, leave the artist category out."
        ),
    )
    remove_tags_file: str | None = Field(
        default=None,
        description=(
            "A text file of more tags to drop, one per line ('#' starts a comment). It "
            "can be kept anywhere and is read each time the files are written, so "
            "editing it changes the next save."
        ),
        json_schema_extra={"x-widget": "file"},
    )
    replace_tags: Mapping[str, str] = Field(
        default_factory=dict,
        description="Rename tags on the way out, as {tag: written_as}.",
    )
    replace_underscores: bool = Field(
        default=True, description="Write 'red car' rather than 'red_car'."
    )
    prefixes: Mapping[str, str] = Field(
        default_factory=dict,
        description=(
            "Text written before every tag of a category, by the site's category "
            "names, e.g. {'artist': 'by '} writes 'by painter a' in place of 'painter a'."
        ),
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    )
    remove_parentheses: bool = Field(
        default=False,
        description=(
            "Delete the characters ( and ), so '3d_(artwork)' is written as "
            "'3d artwork'. To drop the whole '(artwork)' qualifier, use the "
            "drop_qualifier() op."
        ),
    )
    include_rating_tag: bool = Field(
        default=False,
        description=(
            "Prepend the post's rating as a tag, in the site's words: on e621 safe, "
            "questionable or explicit."
        ),
    )
    topical_only: bool = Field(
        default=False,
        description=(
            "Leave out what describes the file rather than its subject: on e621 the "
            "meta and invalid categories (e.g. hi_res, 2024) and labels that name "
            "nobody (e.g. conditional_dnp, sound_warning)."
        ),
    )
    escape: Literal["none", "comfyui", "a1111", "prompt_control"] = Field(
        default="none",
        description=(
            "Put a backslash before the characters a prompt syntax reads as syntax, "
            "so '3d (artwork)' stays a tag. 'comfyui' escapes ( ), since ComfyUI's nodes "
            "parse tag files like prompts. 'a1111' also escapes [ ], and "
            "'prompt_control' also \\ : | < > #. Tools that read tag files as plain "
            "text want 'none'."
        ),
    )
    write_tag_counts: bool = Field(
        default=True, description="Write per-category tag frequency CSVs alongside."
    )
    dedupe: bool = Field(
        default=True,
        description="Write a tag once per file even if two tags render the same.",
    )
    other_sites: bool = Field(
        default=False,
        description=(
            "When a batch searches several sites, every other site holding the same "
            "picture also writes its tags beside the picture's own tag file, as "
            "'<name>.<database>.txt', through these same options (other_sites_name "
            "names it). Nothing more is downloaded."
        ),
    )
    other_sites_name: str = Field(
        default="{name}.{database}.txt",
        min_length=1,
        max_length=120,
        description=(
            "With other_sites: what another site's tag file is called, its extension "
            "included, in the batch's folder. {name} is the picture's name without its "
            "extension, {database} the other database's name, {site} its site's own "
            "(e621). {name} and one of the others are needed. '{name}.{site}.caption' "
            "makes 3.danbooru.caption; '{database}/{name}.txt' keeps each site's in a "
            "folder of its own."
        ),
    )
    steps: tuple[_Step, ...] = Field(
        default=(),
        description=(
            "More steps, after the switches above: any tag op by its name and settings, "
            "e.g. {'op': 'strip_parentheses'}. An extension's ops work too. Each runs in its "
            "tier, in this order, before escaping, and a 'join' step sets the separator. "
            "Steps that rename a tag or change its category come before the switches, so "
            "the switches apply to the result."
        ),
        json_schema_extra={"x-items-from": "tag_ops"},
    )

    @field_validator("other_sites_name")
    @classmethod
    def _other_sites_name(cls, value: str) -> str:
        return check_name_template(
            value,
            allowed=("name", "database", "site"),
            needs=(("name",), ("database", "site")),
            folders=True,
        )

    def to_pipeline(self) -> TagPipeline:
        """The :class:`~boorulab.tagfiles.TagPipeline` these settings describe."""
        from .. import tagfiles as tf

        ops: list[tf.TagOp] = []
        removed = set(self.remove_tags)
        if self.remove_tags_file:
            removed.update(_tag_file(self.remove_tags_file))
        if removed:
            ops.append(tf.drop(*sorted(removed)))
        if self.replace_tags:
            ops.append(tf.rename(dict(self.replace_tags)))
        ops.extend(step for step in self.steps if step.first)
        ops.append(
            tf.categories(
                *(self.categories or ()), reorder=self.reorder_tags, topical=self.topical_only
            )
        )
        if self.replace_underscores:
            ops.append(tf.underscores_to_spaces())
        if self.remove_parentheses:
            ops.append(tf.strip_parentheses())
        for category, text in sorted(self.prefixes.items()):
            if text:
                ops.append(tf.prefix(text, category=category))
        # Before escaping, so a step's text is escaped like the tags' own.
        ops.extend(self._later_steps())
        if self.escape != "none":
            ops.append(tf.escape(self.escape))
        added = (("{rating}",) if self.include_rating_tag else ()) + self.prepend_tags
        if added:
            ops.append(tf.prepend(*added))
        if self.append_tags:
            ops.append(tf.append(*self.append_tags))
        if self.dedupe:
            ops.append(tf.dedupe())
        joins = [step for step in self.steps if isinstance(step, tf.Join)]
        ops.append(joins[-1] if joins else tf.join(self.tag_sep))
        return tf.TagPipeline(ops=tuple(ops))

    def _later_steps(self) -> Iterator[TagOp]:
        """The steps after the switches. What the escaping setting escapes in every tag,
        a step does not escape as well."""
        from .. import tagfiles as tf

        for step in self.steps:
            if step.first or isinstance(step, tf.Join):
                continue
            if isinstance(step, tf.Escape) and self.escape != "none":
                left = [c for c in step.chars if c not in tf.PROMPT_ESCAPES[self.escape]]
                if left:
                    yield step.model_copy(update={"chars": "".join(left)})
            else:
                yield step

    @field_serializer("steps", when_used="json")
    def _saved_steps(self, steps: tuple) -> list[dict[str, Any]]:
        # Each step whole, its name included, whatever the caller excludes.
        return [step.model_dump(mode="json") for step in steps]

    @field_validator("remove_tags")
    @classmethod
    def _names_not_templates(cls, value: Any) -> Any:
        templates = sorted(v for v in value if "{" in v or "}" in v)
        if templates:
            raise ValueError(
                f"{', '.join(templates)}: remove_tags takes tag names, not "
                "templates; to leave out a post's artist (or any category), "
                "leave that category out"
            )
        return value

    @field_validator("categories")
    @classmethod
    def _category_list(cls, value: Any) -> Any:
        # Only the shape is checked here: which names exist is the site's to say, and
        # construction has no site. check(site) does that, before anything runs.
        if value is None:
            return value
        if not value:
            raise ValueError(
                "at least one tag category must be selected, or None for the site's own order"
            )
        repeated = sorted({c for c in value if value.count(c) > 1})
        if repeated:
            raise ValueError(f"tag categories listed twice: {repeated}")
        return value

    def check(self, site: Site | None = None, *, field_path: tuple = ()) -> None:
        """Raise a ConfigError that names the field if ``site`` has no tag category of a
        name listed here. Without ``site``, the default site is checked."""
        from ..sites import site_of

        site = site_of(site)
        for index, name in enumerate(self.prefixes):
            site.category_code(name, field_path=(*field_path, "prefixes", index))
        if self.remove_tags_file:
            _tag_file(self.remove_tags_file, field_path=(*field_path, "remove_tags_file"))
        for index, name in enumerate(self.categories or ()):
            site.category_code(name, field_path=(*field_path, "categories", index))
        if self.steps:
            from ..tagfiles import TagPipeline

            TagPipeline(ops=self.steps).check(site, field_path=(*field_path, "steps"), key=None)


class ImagePolicy(BaseModel):
    """Resizing and converting, done with libvips (``boorulab.images``).

    ``on_no_work='passthrough'`` is the default. Encoding a file again when it needs
    neither resizing nor converting loses quality for nothing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", field_title_generator=written_title)

    max_short_side: int | None = Field(
        default=None,
        ge=1,
        description="Downscale so the shorter side is at most this. None disables resizing.",
    )
    ext: Literal[".png", ".jpg", ".webp", "same"] = Field(
        default="same", description="Target format, or 'same' to keep each original's."
    )
    quality: int = Field(default=90, ge=1, le=100, description="For jpg and lossy webp.")
    webp_lossless: bool = Field(
        default=False, description="Encode webp losslessly, ignoring quality."
    )
    webp_effort: int = Field(
        default=4,
        ge=0,
        le=6,
        description="Webp encoder effort. Higher is smaller and slower.",
    )
    png_compression: int = Field(
        default=6,
        ge=0,
        le=9,
        description="PNG deflate level. It is lossless at every setting, and only size and time change.",
    )
    keep_alpha: bool = Field(
        default=True,
        description=(
            "Preserve transparency. Without it, every transparent image is flattened onto black."
        ),
    )
    keep_icc_profile: bool = Field(
        default=True,
        description="Carry the colour profile through, so colours do not shift.",
    )
    keep_animation: bool = Field(
        default=True, description="Preserve every frame of animated gif/webp."
    )
    jpeg_subsample: Literal["off", "auto"] = Field(
        default="off", description="'off' is 4:4:4, which keeps chroma detail."
    )
    on_no_work: Literal["passthrough", "reencode"] = Field(
        default="passthrough",
        description=(
            "What to do with a file that needs neither resizing nor conversion. "
            "'passthrough' copies it byte for byte, and 'reencode' normalises everything "
            "to the target format at the cost of a generation of quality."
        ),
    )
    linear_light: bool = Field(
        default=True,
        description=(
            "Resample in linear light rather than on gamma-encoded values, so fine "
            "bright detail on dark does not darken when downscaled. It is slower, so "
            "turn it off only for speed."
        ),
    )
    background: tuple[int, int, int] = Field(
        default=(255, 255, 255),
        description="Colour transparency is flattened onto when the format has no alpha.",
    )
    delete_original: bool = Field(
        default=False, description="Remove the source file once the output is written."
    )
    output_dir: str | None = Field(
        default=None,
        description=(
            "Where outputs go, mirroring the source layout. None means in place, which "
            "with the same format replaces the originals and so needs delete_original."
        ),
    )
    sidecars: Literal["copy", "move", "leave"] = Field(
        default="copy",
        description=(
            "What happens to a post's .txt tag file when its image is written "
            "elsewhere: copied, moved, or left. Moved whenever the original is "
            "deleted, so none is orphaned."
        ),
    )
    overwrite: bool = Field(
        default=False,
        description=(
            "Redo outputs that already exist. Off, an output newer than its source is "
            "kept, so changing the policy needs this, or a fresh output_dir."
        ),
    )
    fail_on_truncated: bool = Field(
        default=True,
        description=(
            "Treat a truncated image as a failure. libvips otherwise decodes what is "
            "there and fills the rest with grey, which would enter a collection unseen."
        ),
    )
    threads: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Files processed at once. None means four, and libvips also uses threads within each file."
        ),
    )
    handlers: tuple[dict[str, Any], ...] = Field(
        default=(),
        description=(
            "Other code that makes the output for some files (an extension's video "
            "resizer, another image library, the smallest of several formats). Each "
            "entry is a handler's name and settings, e.g. {'handler': 'ffmpeg_video', "
            "'crf': 28}. A file goes to the first handler that takes its extension, and "
            "the rest are resized with libvips or copied, as before (boorulab.file_handlers)."
        ),
    )

    @field_validator("handlers", mode="before")
    @classmethod
    def _handler_entries(cls, value: Any) -> Any:
        # Plain data, read when the save runs, so a profile loads without the extension.
        for item in value or ():
            if not isinstance(item, Mapping) or not isinstance(item.get("handler"), str):
                raise ValueError(
                    "a handler is its name and settings: {'handler': 'ffmpeg_video', ...}"
                )
        return tuple(dict(item) for item in value or ())

    @field_validator("ext", mode="before")
    @classmethod
    def _normalise_ext(cls, value: Any) -> Any:
        # Runs before the Literal check so "webp" and ".webp" are both accepted.
        if isinstance(value, str) and value != "same" and not value.startswith("."):
            return f".{value}"
        return value


__all__ = [
    "CdnLayout",
    "DownloadOptions",
    "ImagePolicy",
    "TagFileOptions",
]
