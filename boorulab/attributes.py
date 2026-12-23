"""What a post has: the vocabulary templates, tag files and a GUI picker share.

A filter answers "keep this post?"; an attribute answers "what is this post's X?" --
its score, its upload year, its artist. Filenames (``{artist}/{id}``), tag-file lines
(``prepend("{rating}")``) and anything a later phase names from a post all draw on
this one registry, so an attribute added here appears in all of them at once and in
the list a UI offers, the same single-source-of-truth rule as the filter registry.

Named *attribute* because ``FieldSpec`` already means a form field.

Every attribute is a polars expression, so resolving one for a hundred thousand posts
is a column operation, not a Python call per post. Three sources:

* **columns** -- a direct read, or arithmetic over one (``area``, ``year``);
* **tags** -- derived from a post's tags in one category (``artist``, ``characters``).
  These need the vocabulary, and are computed together from a single explode of the
  tag lists however many of them a template asks for;
* **the set** -- ``index`` and ``total``, a post's position in the selection;
* **pools** -- ``pools``, the pools a post is in, from the database's pool tables, joined
  as tags are. An attribute of an extension's reads them through ``ctx.pools``.

Tag attributes are the site's: e621 declares ``artist`` and ``contributor``, another
booru its own (:attr:`boorulab.sites.Site.tag_attributes`). Every lookup takes the site,
and without one uses the default site's.

Two ways to add one. :func:`register_attribute` makes it permanent and visible in
pickers; ``extra={...}`` at render time adds a constant, a polars expression, or --
at a measured per-post cost -- a Python function of the post's row.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

import polars as pl

from ._registry import Registry
from .errors import ConfigError, UsageError
from .registry import POST
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab
    from .sites.base import Site
    from .sites.naming import TagAttribute

#: How a value is rendered and which format specs make sense for it.
DTYPES = ("int", "float", "str", "date", "bool", "list")


@dataclass(frozen=True, slots=True)
class AttributeSpec:
    """One thing a post has.

    ``columns`` are the frame columns the expression reads, checked before rendering so
    a missing one is a clear error naming the attribute rather than a polars
    ``ColumnNotFoundError`` from deep inside a concatenation.

    ``missing`` is the text a null renders as. Most attributes leave it empty; the tag
    attributes say ``unknown`` so ``{artist}/{id}`` puts uncredited posts in a folder
    of their own rather than at the top level.
    """

    name: str
    build: Callable[[AttributeContext], pl.Expr] = field(repr=False)
    dtype: str = "str"
    label: str = ""
    help: str = ""
    entity: str = POST
    source: str = "column"
    columns: tuple[str, ...] = ()
    default_spec: str = ""
    missing: str = ""
    example: Any = None
    #: Tag category, for attributes derived from tags.
    category: str = ""
    #: False for a value that changes as a matter of course -- votes and favourites
    #: move daily, and a post's position in a selection moves with the selection. A
    #: file named from one is renamed by the next export, so the download check no
    #: longer recognises it and fetches it again. Values that change only when someone
    #: edits the post (its rating, its artist tag, its pool position) count as stable:
    #: warning about every ``{artist}/`` folder would teach people to ignore the warning.
    stable: bool = True
    #: For a tag attribute: ``"rarest"`` (one name) or ``"all"`` (a list).
    pick: str = ""
    #: For a tag attribute: tag names in its category that it should not report.
    exclude_tags: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.dtype not in DTYPES:
            raise UsageError(f"attribute {self.name!r}: dtype must be one of {DTYPES}")

    def expr(self, ctx: AttributeContext) -> pl.Expr:
        if self.source == "tag":
            # Derived from the spec's own name rather than captured by ``build``, so
            # a variant made with dataclasses.replace -- a different exclusion list,
            # say -- reads its own column and not the original's.
            return pl.col(f"__tag_{self.name}")
        return self.build(ctx)

    def row(self) -> dict[str, Any]:
        """Plain-data description, for a UI's attribute picker."""
        return {
            "name": self.name,
            "label": self.label or self.name.replace("_", " ").capitalize(),
            "help": self.help,
            "dtype": self.dtype,
            "source": self.source,
            "entity": self.entity,
            "example": self.example,
            "stable": self.stable,
        }


@dataclass(frozen=True, slots=True)
class AttributeContext:
    """What an attribute expression may consult besides the post's own columns."""

    vocab: Any = None
    #: The extension the file is actually saved with, which the CDN variant changes.
    ext: pl.Expr | None = None
    #: The site the posts come from; None means the default site.
    site: Any = None
    #: The database's pools (:class:`~boorulab.db.pools.PoolIndex`), where it has them.
    pools: Any = None


ATTRIBUTES: Registry[AttributeSpec] = Registry("attribute", by_entity=True)


def register_attribute(spec: AttributeSpec) -> AttributeSpec:
    """Add an attribute for every template, tag pipeline and picker to use."""
    return ATTRIBUTES.add(spec)


def attribute_rows(entity: str = POST, *, site: Site | None = None) -> list[dict[str, Any]]:
    """Every attribute a post of this site has, for a UI's picker."""
    specs = {s.name: s for s in ATTRIBUTES.specs(entity)}
    if entity == POST:
        specs.update(site_attributes(site))
    return [specs[name].row() for name in sorted(specs)]


# --------------------------------------------------------------------- the built-ins


def _column(
    name: str,
    column: str | None = None,
    *,
    dtype: str,
    label: str = "",
    help: str = "",
    example: int | str | None = None,
    transform: Callable | None = None,
    missing: str = "",
    default_spec: str = "",
    needs: tuple | None = None,
    stable: bool = True,
) -> None:
    column = column or name
    read: Callable[[], pl.Expr] = transform or (lambda: pl.col(column))

    def build(ctx: AttributeContext) -> pl.Expr:
        return read()

    register_attribute(
        AttributeSpec(
            name=name,
            build=build,
            dtype=dtype,
            label=label,
            help=help,
            columns=tuple(needs) if needs else (column,),
            example=example,
            missing=missing,
            default_spec=default_spec,
            stable=stable,
        )
    )


def _rating_name(ctx: AttributeContext) -> pl.Expr:
    from .sites import site_of

    names = site_of(ctx.site).rating_names()
    return pl.col("rating").replace_strict(names, default=pl.col("rating"), return_dtype=pl.String)


_column("id", dtype="int", example=1234567, help="The post's id on the site.")
_column("md5", dtype="str", help="Content hash. The same image always has the same md5.")
_column("score", dtype="int", example=312, stable=False)
_column("up_score", dtype="int", stable=False)
_column("down_score", dtype="int", help="Stored negative, as the export has it.", stable=False)
_column("fav_count", dtype="int", label="Favourites", stable=False)
register_attribute(
    AttributeSpec(
        name="rating",
        build=_rating_name,
        dtype="str",
        columns=("rating",),
        example="safe",
        help="The rating's name on the site: safe, questionable or explicit on e621.",
    )
)
_column("rating_code", "rating", dtype="str", example="s", help="The code the export stores.")


def _site_name(ctx: AttributeContext) -> pl.Expr:
    from .sites import site_of

    # One value a post, as every attribute is: a bare literal is one row, which a tag
    # step evaluating it alone can't line up with the posts.
    return pl.repeat(site_of(ctx.site).name, pl.len(), dtype=pl.String)


register_attribute(
    AttributeSpec(
        name="site",
        build=_site_name,
        dtype="str",
        example="e621",
        help=(
            "The site the post is from, such as e621. This is the site's own name, not "
            "the name you gave its database. A save from several sites into one folder "
            "can keep them apart with it, e.g. {site}/{id}."
        ),
    )
)
_column(
    "file_ext",
    dtype="str",
    missing="other",
    example="png",
    help="The extension the site holds. See 'ext' for the one saved to disk.",
)
_column(
    "media",
    "media_type",
    dtype="str",
    missing="other",
    example="image",
    help="image, animation, video, flash or other.",
)
_column("width", "image_width", dtype="int")
_column("height", "image_height", dtype="int")
_column(
    "area",
    dtype="int",
    needs=("image_width", "image_height"),
    transform=lambda: pl.col("image_width").cast(pl.UInt64) * pl.col("image_height"),
    help="Width times height, in pixels.",
)
_column(
    "aspect",
    dtype="float",
    needs=("image_width", "image_height"),
    transform=lambda: (pl.col("image_width").cast(pl.Float64) / pl.col("image_height")).round(4),
    help="Width divided by height.",
)
_column("duration", dtype="float", help="Seconds, for video. Empty for stills.")
_column("file_size", dtype="int", help="Bytes, as the site reports it.")
_column(
    "file_path",
    dtype="str",
    help="Where the site keeps the file, for a site whose paths are not built from the "
    "md5 (Safebooru's <folder>/<name>); blank elsewhere.",
)
_column(
    "date",
    "created_at",
    dtype="date",
    default_spec="%Y-%m-%d",
    help="Upload time. Takes a strftime spec: {date:%Y-%m}.",
)
_column(
    "year", dtype="int", needs=("created_at",), transform=lambda: pl.col("created_at").dt.year()
)
_column(
    "month", dtype="int", needs=("created_at",), transform=lambda: pl.col("created_at").dt.month()
)
_column("day", dtype="int", needs=("created_at",), transform=lambda: pl.col("created_at").dt.day())
_column("parent_id", dtype="int")
_column(
    "tag_count",
    dtype="int",
    needs=("tags",),
    stable=False,
    transform=lambda: pl.col("tags").list.len(),
)
_column(
    "estimated_date",
    "created_at_estimated",
    dtype="bool",
    help="True when the upload date was blank and has been interpolated.",
)
_column(
    "pool",
    "pool",
    dtype="str",
    help="Name of the pool the post was selected through (pools=[...]).",
)
_column(
    "pool_position", dtype="int", help="Position within the pool the post was selected through."
)

register_attribute(
    AttributeSpec(
        name="ext",
        build=lambda ctx: ctx.ext if ctx.ext is not None else pl.col("file_ext"),
        dtype="str",
        columns=("file_ext",),
        missing="other",
        help=(
            "The extension the file is saved with. Differs from file_ext for the "
            "sample variant, and for a post recovered from an alternative source."
        ),
    )
)

register_attribute(
    AttributeSpec(
        name="index",
        source="set",
        dtype="int",
        stable=False,
        build=lambda ctx: pl.col("__index"),
        help="1-based position in the selection, in its current order.",
    )
)
register_attribute(
    AttributeSpec(
        name="total",
        source="set",
        dtype="int",
        stable=False,
        build=lambda ctx: pl.col("__total"),
        help="How many posts the selection holds.",
    )
)


register_attribute(
    AttributeSpec(
        name="pools",
        source="pools",
        dtype="list",
        label="Pools",
        build=lambda ctx: pl.col("__pools"),
        help="The names of the pools the post is in, by pool id, or empty for none. Needs "
        "the database's pools.",
    )
)


def _computed_by_resolve(ctx: AttributeContext) -> pl.Expr:
    raise AssertionError("tag attributes are computed in resolve(), not by build")


def tag_attribute_spec(declared: TagAttribute) -> AttributeSpec:
    """The attribute a site's :class:`~boorulab.sites.TagAttribute` declares.

    Rarest by site-wide count, not within the selection: a post's name must not depend
    on which batch fetched it. Rarest rather than commonest for a reason that was
    measured: a category's commonest members are often not credits at all.
    """
    return AttributeSpec(
        name=declared.name,
        build=_computed_by_resolve,
        dtype="list" if declared.pick == "all" else "str",
        source="tag",
        columns=("id", "tags"),
        category=declared.category,
        pick=declared.pick,
        exclude_tags=frozenset(declared.skip),
        missing="unknown",
        help=declared.describe(),
    )


def site_attributes(site: Site | None = None) -> dict[str, AttributeSpec]:
    """The tag attributes a site declares, by name. Cheap: a handful of dataclasses."""
    from .sites import site_of

    return {a.name: tag_attribute_spec(a) for a in site_of(site).tag_attributes}


# ---------------------------------------------------------------------- resolution


def lookup(name: str, entity: str = POST, *, site: Site | None = None) -> AttributeSpec:
    """An attribute by name: the site's tag attributes first, then the registry."""
    if entity == POST:
        found = site_attributes(site).get(name)
        if found is not None:
            return found
    return ATTRIBUTES.lookup(name, entity)


def attribute_names(entity: str = POST, *, site: Site | None = None) -> list[str]:
    """Every attribute name a post of this site has, registered and the site's own."""
    names = set(ATTRIBUTES.names(entity))
    if entity == POST:
        names |= set(site_attributes(site))
    return sorted(names)


def _extra_expr(name: str, value: Any, frame: pl.DataFrame) -> pl.Expr:
    if isinstance(value, pl.Expr):
        return value.alias(name)
    if callable(value):
        # A Python call per post: measured at about 1.5 us each, so a million posts
        # cost a couple of seconds. The row is the post's own columns, tags excluded
        # (they are integer ids, which no callback wants).
        columns = [c for c in frame.columns if c != "tags" and not c.startswith("__")]
        return (
            pl.struct(columns)
            .map_elements(value, return_dtype=pl.String, skip_nulls=False)
            .alias(name)
        )
    if isinstance(value, (str, int, float, bool)) or value is None:
        return pl.lit(value).alias(name)
    raise ConfigError(
        msg(
            "extra attribute {name!r} must be a constant, a polars expression or a function of the post's row, not {name2}",
            name=name,
            name2=type(value).__name__,
        ),
        field_path=("extra", name),
    )


def resolve(
    frame: pl.DataFrame,
    names: Iterable[str],
    *,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    ext: pl.Expr | None = None,
    offset: int = 0,
    total: int | None = None,
    field_path: tuple[str | int, ...] = (),
    pools: Any = None,
) -> pl.DataFrame:
    """A frame with one column per requested attribute, row-aligned with ``frame``.

    ``offset`` and ``total`` let a caller that works in chunks keep ``index`` and
    ``total`` describing the whole selection rather than the chunk. ``pools`` is the
    database's pool index, for ``pools`` and an extension's attributes that read it.
    """
    from .attribute_joins import pool_names, tag_columns
    from .sites import site_of

    extra = dict(extra or {})
    site = site_of(vocab)
    wanted = list(dict.fromkeys(names))
    specs: dict[str, AttributeSpec] = {}
    for name in wanted:
        if name in extra:
            continue
        specs[name] = lookup_or_suggest(name, extra, field_path=field_path, site=site)

    present = set(frame.columns)
    for spec in specs.values():
        absent = [c for c in spec.columns if c not in present]
        if absent:
            hint = (
                " (select posts through a pool to get positions)"
                if spec.name in ("pool", "pool_position")
                else ""
            )
            raise ConfigError(
                msg(
                    "attribute {name!r} needs column(s) {absent}, which this post set does not carry{hint}",
                    name=spec.name,
                    absent=absent,
                    hint=hint,
                ),
                field_path=field_path,
                input_value=spec.name,
            )

    tag_specs = [s for s in specs.values() if s.source == "tag"]
    if tag_specs and vocab is None:
        raise ConfigError(
            msg(
                "attribute(s) {name} need the tag vocabulary; pass a PostSet from a loaded workspace, or vocab=",
                name=[s.name for s in tag_specs],
            ),
            field_path=field_path,
        )

    if any(s.source == "pools" for s in specs.values()) and not getattr(pools, "built", False):
        raise ConfigError(
            msg(
                "attribute 'pools' needs the database's pools, which it has not got: build it with the site's pools export"
            ),
            field_path=field_path,
            input_value="pools",
        )

    height = frame.height
    lazy = frame.lazy().with_columns(
        (pl.int_range(1, height + 1, dtype=pl.UInt32) + offset).alias("__index"),
        pl.lit(total if total is not None else height, dtype=pl.UInt32).alias("__total"),
    )
    if tag_specs and vocab is not None:  # checked above: there is one for them
        lazy = lazy.join(
            tag_columns(frame, tag_specs, vocab),
            on="id",
            how="left",
            maintain_order="left",
        )

    if any(s.source == "pools" for s in specs.values()):
        lazy = lazy.join(
            pool_names(frame, pools), on="id", how="left", maintain_order="left"
        ).with_columns(pl.col("__pools").fill_null(pl.lit([], dtype=pl.List(pl.String))))

    ctx = AttributeContext(vocab=vocab, ext=ext, site=site, pools=pools)
    exprs = []
    for name in wanted:
        if name in extra:
            exprs.append(_extra_expr(name, extra[name], frame))
        else:
            exprs.append(specs[name].expr(ctx).alias(name))
    return lazy.select(exprs).collect()


def lookup_or_suggest(
    name: str,
    extra: Mapping[str, Any] | None = None,
    *,
    field_path: tuple[str | int, ...] = (),
    entity: str = POST,
    site: Site | None = None,
) -> AttributeSpec:
    """Look an attribute up, and on failure say which name was probably meant."""
    try:
        return lookup(name, entity, site=site)
    except ConfigError:
        import difflib

        from .sites import site_of

        known = attribute_names(entity, site=site) + list(extra or ())
        close = difflib.get_close_matches(name, known, n=1)
        hint = f"; did you mean {close[0]!r}?" if close else ""
        owner = site_of(site)
        absent = (
            f"; {owner.name} has no such tag attribute"
            if any(name == a.name for s in _other_sites(owner) for a in s.tag_attributes)
            else ""
        )
        raise ConfigError(
            msg(
                "unknown attribute {name!r}{hint}{absent} (see 'boorulab attributes' for the full list)",
                name=name,
                hint=hint,
                absent=absent,
            ),
            field_path=field_path,
            input_value=name,
        ) from None


def _other_sites(site: Site) -> list:
    from .sites import SITES

    return [s for s in SITES if s.name != site.name]


__all__ = [
    "ATTRIBUTES",
    "AttributeContext",
    "AttributeSpec",
    "attribute_names",
    "attribute_rows",
    "lookup",
    "register_attribute",
    "resolve",
    "site_attributes",
    "tag_attribute_spec",
]
