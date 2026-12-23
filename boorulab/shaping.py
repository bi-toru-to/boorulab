"""Shaping a result set, as opposed to filtering rows out of it.

The distinction is not stylistic, and it is worth stating precisely because it decides
where every operation belongs:

    A **filter's** verdict on a row depends only on that row.
    A **shaper's** verdict depends on the other rows.

That is exactly the cacheability test. ``FilterCache`` reuses a prefix frame because
applying ``min_score >= 100`` to a subset gives the same answer as applying it to the
whole table and then subsetting -- row-local predicates commute with subsetting, window
operations do not. So the property that makes an operation non-cacheable is the same one
that makes it shaping. One rule, two consequences.

Hence a second registry rather than a flag on ``FilterSpec``. ``REGISTRY.for_entity()``
is consumed in seven places that all assume every member is a row predicate, and the
cost of one missed guard would be a shaped frame stored under a pure-filter cache key --
silently wrong rows for every later query sharing that prefix. Separation by type is
enforced by the interpreter; separation by discriminator is enforced by remembering.

Shapers are applied **in the order the caller wrote them**, and deliberately have no
``cost``. Filters carry one because a conjunction commutes, so reordering is
semantically free. Shapers do not commute -- "cap 50 per artist, then take the top 5%"
and "take the top 5%, then cap 50 per artist" are different questions -- so the list
order *is* the meaning. Do not add a cost field for symmetry; it would be a lie that
invites a sort.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Literal, Mapping

import polars as pl

from ._registry import Registry, field_info, field_rows
from .errors import ConfigError
from .registry import POST, FieldSpec, FilterContext
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .sites.base import Site

# --------------------------------------------------------------------------- groups


class GroupingSpec:
    """How rows are partitioned for a group-wise operation.

    Two kinds, and the difference is the whole difficulty. A **single-valued** grouping
    (year, rating, parent) is a genuine partition: one row, one group. A
    **multi-label** grouping (artist, character) is not -- a post carries about forty
    tags, so it is an instance of many groups at once and the quotas interact.
    """

    name: ClassVar[str] = ""
    label: ClassVar[str] = ""
    help: ClassVar[str] = ""
    #: True when a row can belong to more than one group.
    multi: ClassVar[bool] = False
    #: Tag category this grouping draws from, for multi-label groupings.
    category: ClassVar[str] = ""

    def key(self, ctx: FilterContext) -> pl.Expr:
        """The group a row belongs to. Single-valued groupings only."""
        raise NotImplementedError

    def tag_ids(self, ctx: FilterContext) -> list[int]:
        """The tag ids that form groups. Multi-label groupings only."""
        from .sites import site_of

        if not self.category:
            raise NotImplementedError
        vocab = ctx.vocab
        if vocab is None:
            raise ConfigError(
                msg(
                    "grouping {name!r} needs the tag vocabulary; load the database", name=self.name
                ),
                field_path=("group",),
            )
        code = site_of(ctx.site).category_code(self.category, field_path=("group",))
        return sorted(vocab.ids_in_categories({code}))


# The shared registry, with its defaults: enumerated by name, and a failed lookup is a
# ConfigError whose field path is the kind ("grouping", "shaper"), because these are
# chosen through a parameter rather than being a keyword of their own.
GROUPINGS: Registry[GroupingSpec] = Registry("grouping")
SHAPERS: Registry[Any] = Registry("shaper")


def register_grouping(cls: type) -> type:
    """Class decorator: make a :class:`GroupingSpec` available to every shaper by name."""
    GROUPINGS.add(cls())
    return cls


def register_shaper(cls: type) -> type:
    """Class decorator: make a :class:`ShapeSpec` a query's ``shaped(...)`` operation."""
    SHAPERS.add(cls())
    return cls


def _register_simple(name: str, expr: Callable, label: str, help_text: str = "") -> None:
    """Single-valued groupings are one expression each, so they are made not written."""
    spec = type(
        f"{name.title()}Grouping",
        (GroupingSpec,),
        {
            "name": name,
            "label": label,
            "help": help_text,
            "key": lambda self, ctx, _e=expr: _e(),
        },
    )
    register_grouping(spec)


_register_simple(
    "year",
    lambda: pl.col("created_at").dt.year(),
    "Upload year",
    "Groups by the year a post was uploaded.",
)
_register_simple("month", lambda: pl.col("created_at").dt.truncate("1mo"), "Upload month")
_register_simple("rating", lambda: pl.col("rating"), "Content rating")
_register_simple("media", lambda: pl.col("media_type"), "Media type")
_register_simple("ext", lambda: pl.col("file_ext"), "File extension")
_register_simple(
    "parent",
    lambda: pl.col("parent_id"),
    "Parent post",
    "Groups variants of the same image. limit_per(parent=1) keeps one of each.",
)


def tag_grouping(category: str, *, name: str | None = None) -> GroupingSpec:
    """A multi-label grouping over one tag category: a post is in a group per tag."""
    name = name or category
    cls = type(
        f"{name.title().replace('_', '')}Grouping",
        (GroupingSpec,),
        {
            "name": name,
            "category": category,
            "multi": True,
            "label": category.replace("_", " ").capitalize(),
            "help": f"Groups by {category} tag. A post may carry more than one.",
        },
    )
    return cls()


def site_groupings(site: Site | None = None) -> dict[str, GroupingSpec]:
    """The tag groupings a site has: one per category its tag attributes read from --
    on e621 artist, character, copyright, species and contributor."""
    from .sites import site_of

    categories = dict.fromkeys(a.category for a in site_of(site).tag_attributes)
    return {c: tag_grouping(c) for c in categories}


def find_grouping(name: str, site: Site | None = None) -> GroupingSpec:
    """A grouping by name: the registered ones (year, rating, ...) first, then the
    site's tag categories. Unknown is a ConfigError listing what this site has."""
    if name in GROUPINGS:
        return GROUPINGS.get(name)
    found = site_groupings(site).get(name)
    if found is not None:
        return found
    from .sites import site_of

    known = ", ".join([*GROUPINGS.names(), *site_groupings(site)])
    raise ConfigError(
        msg(
            "unknown grouping {name!r} for {name2}; available: {known}",
            name=name,
            name2=site_of(site).name,
            known=known,
        ),
        field_path=("grouping",),
        input_value=name,
    )


# --------------------------------------------------------------------------- shapers


class ShapeSpec:
    """One shaping operation.

    ``fields`` is plural where ``FilterSpec.field`` is singular, because a shaper takes
    a parameter *set* -- how many, grouped by what, ordered by what -- and because a
    shaper is repeatable: "50 per artist and 200 per character" is two instances of one
    operation, which a single keyword per name could not express.
    """

    name: ClassVar[str] = ""
    label: ClassVar[str] = ""
    help: ClassVar[str] = ""
    entity: ClassVar[str] = POST
    fields: ClassVar[Mapping[str, FieldSpec]] = {}
    #: What a database must have for this to mean anything -- ``"pools"`` -- so the app
    #: offers it only where it has them.
    needs: ClassVar[frozenset[str]] = frozenset()

    def apply(self, frame: pl.LazyFrame, params: Any, ctx: FilterContext) -> pl.LazyFrame:
        """The frame shaped by ``params``: the step, the model :func:`shape_model` makes,
        its settings as attributes (``params.n``)."""
        raise NotImplementedError

    def check(self, params: Any, ctx: FilterContext) -> None:
        """Raise a :class:`ConfigError` if ``params`` cannot mean anything here. Called
        before any filtering runs, so a run says so before it fetches anything."""

    def describe(self, params: Any) -> str:
        return self.name


#: Column to order by within a group or partition. Kept small on purpose: these are the
#: measures where "the best N" means something.
BY_COLUMNS = {
    "score": "score",
    "fav_count": "fav_count",
    "date": "created_at",
    "id": "id",
    "file_size": "file_size",
}


def _by_expr(name: str) -> pl.Expr:
    if name not in BY_COLUMNS:
        raise ConfigError(
            msg(
                "cannot order by {name!r}; available: {by_columns}",
                name=name,
                by_columns=", ".join(sorted(BY_COLUMNS)),
            ),
            field_path=("by",),
            input_value=name,
        )
    return pl.col(BY_COLUMNS[name])


def _rank_over(by: str, partition: str) -> pl.Expr:
    """Deterministic 1-based rank within a partition, best first.

    ``id`` is negated so that ties fall to the *older* post: with ``descending=True``
    applied to both keys, a smaller id sorts first. Without a tie-break the order of
    equal scores would depend on row order, and this data is full of ties.
    """
    return (
        pl.int_range(pl.len()).over(
            partition,
            order_by=[_by_expr(by), -pl.col("id").cast(pl.Int64)],
            descending=True,
        )
        + 1
    )


@register_shaper
class TopPercent(ShapeSpec):
    """Keep the best fraction of the selection, optionally within each group.

    This is the answer to "old posts have had years to accumulate score, so one
    absolute threshold is unfair across time". ``top_percent(0.05, within="year")``
    adapts to whatever the real distribution is, needs no constant to tune, and stays
    meaningful when the site's scoring habits drift -- where a formula such as
    ``min_score = (2026 - year) * 1000`` is a hand-tuned guess at exactly that
    distribution, and one that cannot be cached because its value is an expression.
    """

    name = "top_percent"
    label = "Top percentage"
    help = "Keep the best q of the selection, or of each group."
    fields = {
        "q": FieldSpec(
            annotation=float,
            gt=0.0,
            le=1.0,
            default=0.05,
            label="Fraction",
            widget="slider",
            help="0.05 keeps the top 5%.",
        ),
        "by": FieldSpec(
            annotation=str,
            default="score",
            label="Ranked by",
            widget="select",
            help="score, fav_count, date, id, file_size.",
            choices=tuple(BY_COLUMNS),
        ),
        "within": FieldSpec(
            annotation=str,
            default=None,
            label="Within group",
            widget="grouping",
            help="Compute the fraction per group, e.g. 'year'.",
        ),
    }

    def apply(self, frame: pl.LazyFrame, params: Any, ctx: FilterContext) -> pl.LazyFrame:
        """The best share of the posts, overall or within each group."""
        if params.within:
            grouping = find_grouping(params.within, ctx.site)
            if grouping.multi:
                raise ConfigError(
                    msg(
                        "top_percent needs a partition, and {within!r} is multi-label, so a post would fall in several at once",
                        within=params.within,
                    ),
                    field_path=("within",),
                    input_value=params.within,
                )
            frame = frame.with_columns(grouping.key(ctx).alias("_part"))
            partition = "_part"
        else:
            frame = frame.with_columns(pl.lit(0).alias("_part"))
            partition = "_part"

        # ceil, so a small partition still yields one row rather than none.
        keep = (pl.len().over(partition) * params.q).ceil()
        return frame.filter(_rank_over(params.by, partition) <= keep).drop("_part")

    def describe(self, params: Any) -> str:
        scope = f" within each {params.within}" if params.within else ""
        return msg("keep top {q:.1%} by {by}{scope}", q=params.q, by=params.by, scope=scope)


def _pairs(frame: pl.LazyFrame, tag_ids: list[int], by: str) -> pl.LazyFrame:
    """(id, group) for a multi-label grouping, narrow by construction.

    Only three columns are exploded, never the whole frame: on a 200k-post selection
    that is ~8M rows of a few bytes rather than a copy of every column. Shaping runs
    after filtering for exactly this reason -- exploding the whole 5.9M-row table would
    be ~236M rows.
    """
    from . import tagframe

    return tagframe.pairs(frame, keep=("id", _by_expr(by).alias("_by")), name="_g").filter(
        pl.col("_g").is_in(tag_ids)
    )


def _assign_one(pairs: pl.LazyFrame, prefer: str) -> pl.LazyFrame:
    """Reduce a multi-label pairing to one group per post.

    ``prefer="rarest"`` credits a post to its *smallest* group, ``"commonest"`` to its
    largest; ties break on the smaller tag id either way, so the choice is
    deterministic.

    Rarest is the default, and the reason is measured rather than argued -- the
    plausible argument actually points the other way. Capping is meant to stop a
    prolific contributor dominating, so crediting a collaboration to the prolific one
    should make the cap bind where the risk is. That reasoning assumes every group is a
    real class, and in this export it is not: the artist category carries policy tags,
    and ``conditional_dnp`` sits on 2,267 posts of a 26,476-post selection against 475
    for the busiest actual artist.

    Capping that selection to 10 per artist, counting only genuine artist tags:

    ==============  ==========  ==============  ==============
    rule            posts kept  artists kept    artists over 10
    ==============  ==========  ==============  ==============
    (uncapped)      26,476      7,167           424
    ``rarest``      16,447      **7,167**       76
    ``commonest``   15,491      6,928           6
    ==============  ==========  ==============  ==============

    Commonest caps far more tightly and **loses 239 artists entirely**: every post they
    made also carried a policy tag, so all of it was credited to that tag and capped
    away. That is a silent coverage failure caused by a data artifact, and it is the
    worse error -- a balanced set is first of all one where nobody is missing. Rarest
    keeps every artist, at the cost of 76 exceeding the cap through co-credit spill.

    No single-assignment rule can bound raw tag *occurrence*, because a post credited to
    artist B still carries artist A; that is what ``assign="all"`` is for.
    ``prefer="commonest"`` remains available for groupings known to be clean.
    """
    return (
        pairs.with_columns(pl.len().over("_g").alias("_size"))
        .sort(["id", "_size", "_g"], descending=[False, prefer == "commonest", False])
        .group_by("id", maintain_order=True)
        .first()
    )


class _GroupOp(ShapeSpec):
    """Shared plumbing for the two group-wise operations."""

    def _resolve(self, frame: pl.LazyFrame, params: Any, ctx: FilterContext) -> tuple:
        grouping = find_grouping(params.group, ctx.site)
        if grouping.multi:
            pairs = _pairs(frame, grouping.tag_ids(ctx), getattr(params, "by", "score"))
            return grouping, pairs
        return grouping, None


@register_shaper
class LimitPerGroup(_GroupOp):
    """Cap how much any one group contributes -- the oversaturation guard.

    Multi-label grouping needs its rule stated rather than assumed, because a post
    carrying forty tags is an instance of forty groups at once:

    ``assign="rarest"`` (the default) credits each post to one group -- see
    :func:`_assign_one` -- so every group holds at most ``n`` posts *credited to it*,
    and the result size is exactly bounded. It is not a bound on raw tag occurrence,
    since a post credited to artist X still carries artist Y, but it is the bound that
    matters for balance and it is arithmetically exact.

    ``assign="all"`` keeps a post if it ranks within the top ``n`` of *any* group it
    belongs to, so every group with at least ``n`` members contributes its own best
    ``n`` and none is under-represented. Group counts may then exceed ``n``. Apply it
    once: re-running re-ranks against the smaller selection and can drop more rows.

    A true simultaneous quota -- every group at or under ``n`` at the same time, with
    the largest such set kept -- is deliberately not offered. It is a degree-constrained
    subgraph problem on a hypergraph, and the greedy approximation is inherently
    sequential, which is the one thing a 5.9-million-row table cannot afford.
    """

    name = "limit_per"
    label = "Limit per group"
    help = "Keep at most n posts from any one group."
    fields = {
        "group": FieldSpec(
            annotation=str,
            default="artist",
            label="Group by",
            widget="grouping",
            help="artist, character, year, parent, ...",
        ),
        "n": FieldSpec(
            annotation=int, ge=1, default=50, label="Maximum per group", widget="number"
        ),
        "by": FieldSpec(
            annotation=str,
            default="score",
            label="Keep the best by",
            widget="select",
            choices=tuple(BY_COLUMNS),
        ),
        "assign": FieldSpec(
            annotation=str,
            default="rarest",
            label="Multi-label rule",
            widget="select",
            choices=("rarest", "commonest", "all"),
            help="'rarest' credits each post to its most specific "
            "group, 'commonest' to its largest, and 'all' lets "
            "every group keep its own best n.",
        ),
        "ungrouped": FieldSpec(
            annotation=str,
            default="keep",
            label="Posts in no group",
            widget="select",
            choices=("keep", "drop"),
            help="Belonging to no group is not grounds for exclusion.",
        ),
    }

    def apply(self, frame: pl.LazyFrame, params: Any, ctx: FilterContext) -> pl.LazyFrame:
        """At most ``n`` posts from any one group."""
        grouping, pairs = self._resolve(frame, params, ctx)

        if pairs is None:  # a genuine partition; no explode needed
            key = grouping.key(ctx).alias("_g")
            marked = frame.with_columns(key)
            kept = marked.filter(_rank_over(params.by, "_g") <= params.n).drop("_g")
            if params.ungrouped == "drop":
                kept = kept.filter(grouping.key(ctx).is_not_null())
            return kept

        if params.assign not in ("rarest", "commonest", "all"):
            raise ConfigError(
                msg(
                    "assign must be 'rarest', 'commonest' or 'all', got {assign!r}",
                    assign=params.assign,
                ),
                field_path=("assign",),
                input_value=params.assign,
            )
        if params.assign != "all":
            pairs = _assign_one(pairs, params.assign)

        ranked = pairs.with_columns(
            pl.int_range(pl.len())
            .over("_g", order_by=[pl.col("_by"), -pl.col("id").cast(pl.Int64)], descending=True)
            .alias("_r")
        )
        keep_ids = ranked.filter(pl.col("_r") < params.n).select("id").unique()
        kept = frame.join(keep_ids, on="id", how="semi")

        if params.ungrouped == "keep":
            in_any = pairs.select("id").unique()
            kept = pl.concat([kept, frame.join(in_any, on="id", how="anti")])
        return kept

    def describe(self, params: Any) -> str:
        rule = f", {params.assign}" if _is_multi(params.group) else ""
        return msg(
            "at most {n} per {group} by {by}{rule}",
            n=params.n,
            group=params.group,
            by=params.by,
            rule=rule,
        )


@register_shaper
class MinGroupSize(_GroupOp):
    """Drop groups too small to be worth including -- the coverage floor.

    The complement of the cap, and the other half of "at least 50 per artist": composed
    floor-then-cap, that reads as "classes with at least 50 examples, levelled to at
    most 50 each". A post survives when **at least one** of its groups is large enough,
    which is the reading that matches the intent -- discard thin classes, but keep a
    post that still belongs to a healthy one.
    """

    name = "min_group_size"
    label = "Minimum group size"
    help = "Drop groups with fewer than n posts."
    fields = {
        "group": FieldSpec(annotation=str, default="artist", label="Group by", widget="grouping"),
        "n": FieldSpec(
            annotation=int, ge=1, default=50, label="Minimum per group", widget="number"
        ),
        "ungrouped": FieldSpec(
            annotation=str,
            default="keep",
            label="Posts in no group",
            widget="select",
            choices=("keep", "drop"),
        ),
    }

    def apply(self, frame: pl.LazyFrame, params: Any, ctx: FilterContext) -> pl.LazyFrame:
        """The posts of groups with at least ``n`` posts."""
        grouping, pairs = self._resolve(frame, params, ctx)

        if pairs is None:
            key = grouping.key(ctx).alias("_g")
            marked = frame.with_columns(key)
            big = pl.len().over("_g") >= params.n
            missing = pl.col("_g").is_null()
            keep = big | (missing if params.ungrouped == "keep" else pl.lit(False))
            return marked.filter(keep).drop("_g")

        big_groups = pairs.group_by("_g").len().filter(pl.col("len") >= params.n).select("_g")
        keep_ids = pairs.join(big_groups, on="_g", how="semi").select("id").unique()
        kept = frame.join(keep_ids, on="id", how="semi")
        if params.ungrouped == "keep":
            kept = pl.concat([kept, frame.join(pairs.select("id").unique(), on="id", how="anti")])
        return kept

    def describe(self, params: Any) -> str:
        return msg("drop {group} groups smaller than {n}", group=params.group, n=params.n)


# ---------------------------------------------------------------- the query surface


class _ShapeModels:
    """The pydantic model of each registered shaper, made when first asked for and kept
    per spec -- so a shaper an extension registers after import is a usable query step,
    and one registered again (a reload) gets a model of its own."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.by_spec: dict[int, tuple[Any, Any]] = {}

    def get(self, spec: Any) -> Any:
        with self.lock:
            found = self.by_spec.get(id(spec))
            if found is None or found[0] is not spec:
                found = self.by_spec[id(spec)] = (spec, _shape_model(spec))
            return found[1]


def _shape_model(spec: Any) -> Any:
    """One shaper's model, discriminated by ``op``: generated from the same ``fields``
    declaration that supplies the UI schema, so a new shaper needs no edit here."""
    from pydantic import ConfigDict, Field, create_model

    fields: dict[str, Any] = {"op": (Literal[spec.name], Field(default=spec.name))}
    for key, field in spec.fields.items():
        fields[key] = field_info(field, title=key)
    model = create_model(
        f"{spec.name.title().replace('_', '')}Op",
        __config__=ConfigDict(frozen=True, extra="forbid"),
        **fields,
    )
    model.__doc__ = spec.help or spec.label or spec.name
    return model


_MODELS = _ShapeModels()


def shape_model(name: str | None) -> Any:
    """The model of the shaper registered as ``name``. Unknown is a ConfigError
    listing the ones there are."""
    if name not in SHAPERS:
        raise ConfigError(
            msg(
                "unknown shaping operation {name!r}; available: {shapers}",
                name=name,
                shapers=", ".join(SHAPERS.names()),
            ),
            field_path=("shape",),
            input_value=name,
        )
    return _MODELS.get(SHAPERS.get(name))  # type: ignore[arg-type]  # checked in SHAPERS above


def build_shape_models() -> dict[str, Any]:
    """Every registered shaper's model, by name, as they are now."""
    return {spec.name: _MODELS.get(spec) for spec in SHAPERS}


def shape_from(value: Any) -> Any:
    """A shaping step -- a mapping with ``op``, or a model -- as its shaper's model,
    validated. What ``Query.shape`` holds, and ``.shaped()`` appends."""
    from pydantic import BaseModel

    if isinstance(value, BaseModel):
        name = getattr(value, "op", None)
        model = shape_model(name)
        return value if type(value) is model else model(**value.model_dump())
    if isinstance(value, Mapping):
        return shape_model(value.get("op"))(**value)
    raise ConfigError(
        msg("a shaping step is a mapping with 'op', not {name}", name=type(value).__name__),
        field_path=("shape",),
    )


# ------------------------------------------------------------------- introspection


def shape_schema_rows(entity: str = POST) -> list[dict[str, Any]]:
    """What a UI enumerates to offer the available shaping operations."""
    rows = []
    for spec in SHAPERS:
        if spec.entity != entity:
            continue
        rows.append(
            {
                "name": spec.name,
                "label": spec.label,
                "help": spec.help,
                "params": field_rows(spec.fields),
            }
        )
    return rows


def _is_multi(name: str) -> bool:
    """For a description, which has no site: whether a grouping is multi-label."""
    try:
        return find_grouping(name).multi
    except ConfigError:
        return name not in GROUPINGS  # a tag category of some other site


def grouping_rows(site: Site | None = None) -> list[dict[str, Any]]:
    """The groupings a site's posts can be grouped by, for a UI's picker."""
    groupings = [*GROUPINGS, *site_groupings(site).values()]
    return [
        {"name": g.name, "label": g.label, "help": g.help, "multi_label": g.multi}
        for g in groupings
    ]


__all__ = [
    "GROUPINGS",
    "shape_from",
    "shape_model",
    "build_shape_models",
    "SHAPERS",
    "GroupingSpec",
    "ShapeSpec",
    "register_grouping",
    "register_shaper",
    "shape_schema_rows",
    "grouping_rows",
    "find_grouping",
    "site_groupings",
    "tag_grouping",
    "BY_COLUMNS",
]
