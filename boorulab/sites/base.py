"""The :class:`Site` model: one imageboard's exports, vocabulary and CDN, as data.

A site profile is everything the library would otherwise have to assume about a
booru: what its export headers are called and how each is written, what its ratings
and tag categories are named, which tags name an artist, how a file's URL is built.
The core reads the canonical schema (:mod:`boorulab.schema`) and asks the workspace's
site for the rest, so supporting a new booru -- or the same one after it renames a
header -- is a profile, not a library edit.

A profile is a frozen pydantic model, so it round-trips through JSON and has a schema a
GUI can edit. Four optional hooks take Python callables for what data cannot say; a site
that uses them is code-only, as a callback tag op is.

The rule models are in :mod:`.tables` (exports), :mod:`.naming` (ratings and
categories) and :mod:`.cdn` (file URLs); their checks in :mod:`.checks`, and
recognising an export's site in :mod:`.detect`.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

import polars as pl
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from .. import schema
from ..errors import ConfigError
from .api import ApiSpec
from .tables import (
    Column,
    ExportList,
    Exports,
    ExtraTable,
    HeaderMap,
    RowRule,
    TABLE_NAMES,
    TableSpec,
    column,
)
from .naming import Category, Rating, SiteNaming, TagAttribute
from .cdn import Cdn, MediaUrl, UrlRule
from .checks import (
    _api_columns,
    _check_api,
    _check_table,
    _check_template,
    _unique,
)
from .detect import detect_site, header_fit
from ..i18n import msg

#: The site fields a database build reads -- how exports are parsed, ratings and
#: categories coded, media types assigned, md5s checked, blank dates estimated and pool
#: top tags chosen. :meth:`Site.fingerprint` hashes these and nothing else.
BUILD_FIELDS = (
    "exports",
    "ratings",
    "tag_categories",
    "media_by_ext",
    "md5_pattern",
    "ids_follow_time",
    "non_topical",
)

#: The fields that hold Python callables. A site with one is code, and is not saved.
HOOKS = ("transform_posts", "url_expr", "api_request", "file_address")


class Site(SiteNaming, BaseModel):
    """One imageboard, as data. :mod:`boorulab.sites` says how to add one."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    name: str = Field(
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Short identifier, recorded in the database it builds.",
    )
    title: str = ""
    description: str = ""
    exports: Exports | None = Field(
        default=None,
        description="How the site's bulk exports are written; None for a site that "
        "publishes none, which is reached through its API instead.",
    )
    api: ApiSpec | None = Field(
        default=None, description="How the site's API is asked and read, if it has one."
    )
    export_list: ExportList | None = Field(
        default=None,
        description="Where the site lists its export files, for 'boorulab db download'; "
        "None for a site whose exports are downloaded by hand, or that has none.",
    )
    ratings: tuple[Rating, ...] = Field(
        min_length=1, description="(code, name) pairs, in the order a UI lists them."
    )
    rating_levels: dict[str, str] = Field(
        default_factory=dict,
        description="What each rating means on the scale general, sensitive, questionable, "
        "explicit, by the rating's name, where the name alone does not say: e621's "
        "{'safe': 'general'}. How a query moves between sites (boorulab.catalog).",
    )
    search_aliases: dict[str, str | None] = Field(
        default_factory=dict,
        description="Search aliases this site's searches read: a word, or a metatag value "
        "such as rating:general, and the search text it stands for. They add to the "
        "aliases its ratings give (rating_aliases), replace one of them, or drop one "
        "(null). The app's settings switch each off, and the user's own aliases win.",
    )
    rating_aliases: bool = Field(
        default=True,
        description="Give aliases from the ratings' meanings (rating_levels): the shared "
        "scale's words, and other sites' names for a rating, stand for this site's rating "
        "that means the same, e.g. rating:general for a site whose general is called safe.",
    )
    tag_categories: tuple[Category, ...] = Field(
        min_length=1, description="(code, name) pairs, as the tags export numbers them."
    )
    tag_attributes: tuple[TagAttribute, ...] = ()
    tag_order: tuple[str, ...] = Field(
        default=(),
        description="Categories a default tag file writes, in order. Empty: all of them.",
    )
    non_topical: tuple[str, ...] = Field(
        default=(),
        description="Categories that describe the file rather than its subject; left "
        "out of a pool's top tags.",
    )
    media_by_ext: dict[str, str] = Field(
        default_factory=dict,
        description="file_ext -> media type; anything unlisted is 'other'.",
    )
    ids_follow_time: bool = Field(
        default=True,
        description="Ids increase with upload time, so a blank date can be estimated "
        "from the posts either side.",
    )
    md5_pattern: str | None = Field(
        default=r"^[0-9a-f]{32}$",
        description="What an md5 looks like; rows that do not match mean a row "
        "boundary went wrong. None turns the check off.",
    )
    alias_statuses: tuple[str, ...] = Field(
        default=("active",),
        description="The tag-alias statuses under which an alias applies; pending, "
        "deleted and retired ones do not.",
    )
    cdn: Cdn
    post_page: str | None = Field(
        default=None,
        description="A post's page on the site, as a template over its columns: e621's "
        "is 'https://e621.net/posts/{id}'. Galleries link each post to it.",
    )
    #: Hooks, for what data cannot say. Left out of JSON.
    transform_posts: SkipJsonSchema[Any] = Field(default=None, exclude=True)
    url_expr: SkipJsonSchema[Any] = Field(default=None, exclude=True)
    #: ``async (client, endpoint, params) -> answer``: asks the site for one request of
    #: its API in place of the client's own GET, for a site whose posts are listed on a
    #: web page or a feed, or whose API reads its question from a request's body. It
    #: asks through ``client.request`` and returns what the API's JSON would have been:
    #: the endpoint's ``items`` and ``columns`` read it as they read any answer.
    api_request: SkipJsonSchema[Any] = Field(default=None, exclude=True)
    #: ``async (client, ask) -> address``: where one post's file is, asked as the file
    #: is about to be fetched, for a site whose addresses cannot be built from a post's
    #: columns: one that gives each on request, or whose addresses stop working. ``ask``
    #: is a :class:`~boorulab.download.address.FileAsk` (the post, the variant wanted,
    #: the database's extra tables). None leaves the address the CDN rule builds.
    file_address: SkipJsonSchema[Any] = Field(default=None, exclude=True)

    # -- validation ---------------------------------------------------------------

    @field_validator("ratings", mode="before")
    @classmethod
    def _rating_pairs(cls, value: Any) -> tuple:
        return tuple(
            {"code": v[0], "name": v[1]} if isinstance(v, (tuple, list)) else v for v in value
        )

    @field_validator("tag_categories", mode="before")
    @classmethod
    def _category_pairs(cls, value: Any) -> tuple:
        return tuple(
            {"code": v[0], "name": v[1]} if isinstance(v, (tuple, list)) else v for v in value
        )

    @field_validator("search_aliases")
    @classmethod
    def _alias_keys(cls, value: dict[str, str | None]) -> dict[str, str | None]:
        from ..aliases import alias_key

        return {
            alias_key(key): (text.strip() if isinstance(text, str) else None)
            for key, text in value.items()
        }

    @model_validator(mode="after")
    def _consistent(self) -> Site:
        _check_vocabulary(self)
        bad_media = {e: m for e, m in self.media_by_ext.items() if m not in schema.MEDIA_TYPES}
        if bad_media:
            raise ValueError(
                f"media_by_ext: {bad_media} -- media types are {', '.join(schema.MEDIA_TYPES)}"
            )
        if self.exports is None and self.api is None:
            raise ValueError(
                "a site needs exports, an api, or both: nothing else says where its posts come from"
            )
        for table in TABLE_NAMES:
            spec = self.table_spec(table)
            if spec is not None:
                _check_table(table, spec)
        if self.api is not None:
            _check_api(self)
        elif self.api_request is not None:
            raise ValueError(
                "api_request asks a site's API, and this site declares none: give it an api "
                "part, which says how fast it may be asked and where each column is"
            )
        elif self.file_address is not None:
            raise ValueError(
                "file_address asks a site's API, and this site declares none: give it an api "
                "part, which says how fast it may be asked"
            )
        if self.export_list is not None and (self.api is None or self.exports is None):
            raise ValueError(
                "export_list lists a site's export files: it needs an exports part, which "
                "says which tables are read, and an api part, which says where the site is "
                "and how fast it may be asked"
            )
        _check_cdn(self.cdn)
        if self.post_page is not None:
            # Written into a gallery's links, so nothing but a web page: a template
            # starting "javascript:" would otherwise be a link that runs code.
            if not self.post_page.startswith(("http://", "https://")):
                raise ValueError(
                    f"post_page must be an http(s) URL template, got {self.post_page!r}"
                )
            _check_template(self.post_page, ("post_page",))
        return self

    # -- media and columns --------------------------------------------------------

    def api_spec(self) -> ApiSpec:
        """The site's API. A ConfigError says so when the site declares none."""
        if self.api is None:
            raise ConfigError(
                msg("{title} declares no API to fetch from", title=self.title or self.name),
                field_path=("site",),
                input_value=self.name,
            )
        return self.api

    def media_expr(self) -> pl.Expr:
        """A polars expression that gives each post's media type from its file
        extension, as a column named ``media_type``."""
        return (
            pl.col("file_ext")
            .replace_strict(self.media_by_ext, default="other", return_dtype=pl.String)
            .alias("media_type")
        )

    def export_spec(self) -> Exports:
        """How the site's exports are written. When the site publishes none, a
        ConfigError says what to do instead."""
        if self.exports is None:
            raise ConfigError(
                msg(
                    "{name} publishes no exports to build from; fetch the tags and details of a search's posts through its API with 'boorulab api fetch --site {name}', or build from a BooruLab export with 'boorulab db build --from DIR'",
                    name=self.name,
                ),
                field_path=("site",),
                input_value=self.name,
            )
        return self.exports

    def table_spec(self, table: str) -> TableSpec | None:
        """How the site's export of ``table`` is written, or None if it has no such
        export."""
        return None if self.exports is None else self.exports.table(table)

    def extra_tables(self) -> dict[str, ExtraTable]:
        """The further exports a database of this site builds, by table name: those its
        profile declares, then those extensions add (:func:`register_extra_table`)."""
        from .tables import EXTRA_TABLES

        added = {t.name: t.table for t in EXTRA_TABLES.specs(self.name)}
        return {**added, **(self.exports.extra if self.exports else {})}

    def has_table(self, table: str) -> bool:
        """Whether the site supplies ``table`` at all, by export or through its API."""
        if self.table_spec(table) is not None:
            return True
        if self.api is None:
            return False
        return {
            "posts": True,
            "tags": True,
            "pools": self.api.pools is not None,
            "tag_aliases": self.api.aliases is not None,
        }.get(table, False)

    def absent(self, table: str = "posts") -> tuple[str, ...]:
        """The optional columns this site does not provide at all. Its export does not
        declare them or, for a site with no export, its API does not supply them.

        ``table`` names the table, and is the posts table by default.
        """
        spec = self.table_spec(table)
        if spec is not None:
            return tuple(n for n in schema.optional(table) if n not in spec.columns)
        mapped = _api_columns(self, table)
        if mapped is None:
            return tuple(schema.TABLES[table])
        return tuple(n for n in schema.optional(table) if n not in mapped)

    # -- the CDN ------------------------------------------------------------------

    def url_rule(self, variant: str, *, field_path: tuple = ("cdn", "variant")) -> UrlRule:
        """How the site's CDN addresses one variant of a file, such as ``"original"``.
        A ConfigError names the variants the site has when ``variant`` is not one."""
        if variant not in self.cdn.variants:
            raise ConfigError(
                msg(
                    "{name} has no {variant!r} files; its CDN variants are {cdn}",
                    name=self.name,
                    variant=variant,
                    cdn=", ".join(self.cdn.variants),
                ),
                field_path=field_path,
                input_value=variant,
            )
        return self.cdn.variants[variant]

    # -- describing and deriving --------------------------------------------------

    def fingerprint(self) -> str:
        """A short hash of what the build reads, recorded with a database built from it.

        Only the declarations that shape the tables count (:data:`BUILD_FIELDS`). A
        CDN rule, a tag attribute or the post page is read when a query runs, so
        editing one does not make a database look out of date. Nor does the ``kept`` of a
        row rule count: it can refuse an export, and changes no table built from one.
        Values left at their defaults are left out, so a new optional setting in the
        library does not change every site's hash.
        """
        text = json.dumps(
            self.model_dump(
                mode="json",
                include=set(BUILD_FIELDS),
                exclude={"exports": {t: {"drop_rows": {"kept"}} for t in TABLE_NAMES}},
                exclude_defaults=True,
            ),
            sort_keys=True,
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

    def hooks(self) -> list[str]:
        """The names of the Python hooks this site sets, which a JSON profile cannot
        hold."""
        return [name for name in HOOKS if getattr(self, name) is not None]

    def describe(self) -> dict[str, Any]:
        """The site as plain data, for ``boorulab site`` and a GUI's site panel."""
        exports = {}
        for table in TABLE_NAMES:
            spec = self.table_spec(table)
            exports[table] = (
                None
                if spec is None
                else {
                    "stem": spec.stem,
                    "columns": {
                        name: {"from": list(col.sources), "parse": col.parse.describe()}
                        for name, col in spec.columns.items()
                    },
                    "absent": list(self.absent(table)),
                    "drop_rows": None
                    if spec.drop_rows is None
                    else {
                        "from": list(spec.drop_rows.sources),
                        "values": list(spec.drop_rows.values),
                    },
                }
            )
        return {
            "name": self.name,
            "title": self.title or self.name,
            "description": self.description,
            "ratings": [{"code": r.code, "name": r.name} for r in self.ratings],
            "tag_categories": [{"code": c.code, "name": c.name} for c in self.tag_categories],
            "tag_attributes": [
                {"name": a.name, "category": a.category, "pick": a.pick, "help": a.describe()}
                for a in self.tag_attributes
            ],
            "tag_order": list(self.default_tag_order()),
            "media_by_ext": dict(self.media_by_ext),
            "exports": exports,
            "cdn": {
                "base_url": self.cdn.base_url,
                "variants": list(self.cdn.variants),
                "thumbnail": self.cdn.thumbnail,
                "embedding": self.cdn.embedding,
                "headers": sorted(self.cdn.headers),
            },
            "api": None if self.api is None else self.api.describe(),
            "export_list": None
            if self.export_list is None
            else {"path": self.export_list.path, "hosts": list(self.export_list.hosts)},
            "post_page": self.post_page,
            "hooks": self.hooks(),
            "fingerprint": self.fingerprint(),
        }

    def replace(self, **changes: Any) -> Site:
        """A checked copy with some fields changed. The hooks carry over.

        ``changes`` are the fields, as keyword arguments.
        """
        data = self.model_dump()  # the hooks are excluded from a dump...
        data.update(changes)
        for hook in HOOKS:
            data.setdefault(hook, getattr(self, hook))  # ...so carry them over
        return type(self).model_validate(data)

    def with_columns(self, table: str = "posts", /, **sources: str | Iterable[str]) -> Site:
        """The same site, reading some columns from other headers.

        ``E621.with_columns(tags=("tag_string", "tags"))`` reads the tag list from
        whichever of the two headers the export has. Each key is a column as BooruLab
        names it. Each value is a header, or the headers that may hold it, the
        preferred one first. A column the site did not declare needs a parser, so
        give it with :meth:`replace` instead.

        ``table`` names the export table whose columns these are, and ``sources`` are
        the keyword arguments.

        A table the site has no export of, or a column the export does not declare,
        raises a ConfigError.
        """
        spec = self.table_spec(table)
        if spec is None:
            raise ConfigError(
                msg("{name} has no {table} export", name=self.name, table=table),
                field_path=("exports", table),
            )
        columns = dict(spec.columns)
        for name, headers in sources.items():
            if name not in columns:
                raise ConfigError(
                    msg(
                        "{name}'s {table} export declares no {name2!r}; declare it with replace(), giving its parser",
                        name=self.name,
                        table=table,
                        name2=name,
                    ),
                    field_path=("exports", table, name),
                    input_value=name,
                )
            wanted = (headers,) if isinstance(headers, str) else tuple(headers)
            columns[name] = columns[name].model_copy(update={"sources": wanted})
        exports = self.export_spec().model_copy(
            update={table: spec.model_copy(update={"columns": columns})}
        )
        return self.replace(exports=exports)

    def to_json(self, *, indent: int = 2) -> str:
        """The site as the JSON text of a site profile. A site that sets Python hooks
        cannot be saved, and a ConfigError says which hooks.

        ``indent`` is how many spaces the JSON is indented by.
        """
        hooks = self.hooks()
        if hooks:
            raise ConfigError(
                msg(
                    "site {name!r} uses Python hooks ({hooks}), which cannot be saved; keep it in a module that registers it",
                    name=self.name,
                    hooks=", ".join(hooks),
                ),
                field_path=(hooks[0],),
                input_value=hooks,
            )
        return json.dumps(self.model_dump(mode="json"), indent=indent, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> Site:
        """The site that ``text``, a site profile's JSON, describes."""
        return cls.model_validate(json.loads(text))


def _check_vocabulary(site: Site) -> None:
    """Ratings, tag categories and tag attributes: unique, and naming each other."""
    _unique("rating code", [r.code for r in site.ratings])
    _unique("rating name", [r.name.lower() for r in site.ratings])
    _unique("tag category code", [c.code for c in site.tag_categories])
    _unique("tag category name", [c.name for c in site.tag_categories])
    if any(c.name == schema.RATING_CATEGORY_NAME for c in site.tag_categories):
        raise ValueError(
            f"the tag category name {schema.RATING_CATEGORY_NAME!r} is reserved for "
            "a post's rating written as a tag; call the site's own one something else"
        )
    names = {c.name for c in site.tag_categories}
    for attr in site.tag_attributes:
        if attr.category not in names:
            raise ValueError(
                f"tag attribute {attr.name!r}: no tag category "
                f"{attr.category!r}; this site has {sorted(names)}"
            )
    _unique("tag attribute", [a.name for a in site.tag_attributes])
    with_rating = names | {schema.RATING_CATEGORY_NAME}
    for label, chosen in (("tag_order", site.tag_order), ("non_topical", site.non_topical)):
        unknown = [c for c in chosen if c not in with_rating]
        if unknown:
            raise ValueError(
                f"{label}: unknown tag categories {unknown}; this site has {sorted(names)}"
            )


def _check_cdn(cdn: Cdn) -> None:
    """Each variant's media types are known and its templates well formed."""
    for variant, rule in cdn.variants.items():
        for media in (*rule.media, *rule.unavailable):
            if media not in schema.MEDIA_TYPES:
                raise ValueError(f"cdn variant {variant!r}: unknown media type {media!r}")
        for text in (
            rule.url,
            rule.ext,
            *(m.url for m in rule.media.values()),
            *(m.ext for m in rule.media.values()),
        ):
            _check_template(text, ("cdn", "variants", variant))


__all__ = [
    "BUILD_FIELDS",
    "TABLE_NAMES",
    "Category",
    "Cdn",
    "Column",
    "Exports",
    "HeaderMap",
    "MediaUrl",
    "Rating",
    "RowRule",
    "Site",
    "TableSpec",
    "TagAttribute",
    "UrlRule",
    "column",
    "detect_site",
    "header_fit",
]
