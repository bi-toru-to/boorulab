"""The query models: :class:`QueryBase`, and ``Query`` / ``PoolQuery`` built from it.

``Query`` and ``PoolQuery`` are *generated from the filter registry*
(:func:`build_query_model`), so registering a filter adds a keyword with no edit here.
A query is plain, frozen data: its filter values, ``on_missing``, ``.when()`` blocks
(:class:`ScopedBlock`), shaping steps, and the ordering. ``steps()`` turns it into the
filter steps the engine and the cache key work from; ``explain()`` describes them.

Also here: reading a query from text -- ``"require=cat, solo; min_score=100"``
(:func:`parse_criteria`), as a command-line flag or a cell of a spreadsheet of batches
gives one -- and storing one as plain data (:func:`query_data`).
"""

from __future__ import annotations

import threading

from typing import TYPE_CHECKING, Any, ClassVar, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

from ..registry import POOL, POST, REGISTRY, FilterStep, MissingPolicy, steps_for
from ..shaping import SHAPERS, shape_from
from ..errors import ConfigError, UsageError
from .criteria import (  # noqa: F401 -- their home was here; imported from here
    coerce_text,
    criteria_text,
    parse_criteria,
    split_criteria,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..registry import FilterSpec


SortBy = Literal[
    "score_desc",
    "score_asc",
    "fav_count_desc",
    "fav_count_asc",
    "date_desc",
    "date_asc",
    "id_desc",
    "id_asc",
    "pool_order",
    "random",
]

#: Orderings for pools. A separate set because the columns differ: a pool has a post
#: count and a median score, not a score of its own.
PoolSortBy = Literal[
    "post_count_desc",
    "post_count_asc",
    "median_score_desc",
    "median_score_asc",
    "date_desc",
    "date_asc",
    "id_desc",
    "id_asc",
    "name_asc",
    "random",
]


class _ShapeStep:
    """The type of one ``Query.shape`` step: any registered shaper's model. Read against
    the registry when validated (``QueryBase._shape_steps``) and when a schema is made,
    so a shaper an extension registers after import is one too, with its own form."""

    if TYPE_CHECKING:  # pragma: no cover - what every shaper's model has
        op: str

        def model_dump(self, **kwargs: Any) -> dict[str, Any]: ...

    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
        from pydantic_core import core_schema

        return core_schema.any_schema()

    @classmethod
    def __get_pydantic_json_schema__(cls, schema: Any, handler: Any) -> Any:
        from pydantic_core import core_schema

        from ..shaping import build_shape_models

        models = list(build_shape_models().values())
        return handler(core_schema.union_schema([m.__pydantic_core_schema__ for m in models]))


class ScopedBlock(BaseModel):
    """An override for some rows: ``overrides`` apply only to the rows that match
    ``condition``.

    It compiles to ``~cond | (cond & overrides)``, so rows outside the condition pass
    through unchanged. This is how one query sets a threshold for each kind of media.
    "Images of at least 1 MP, videos of at least 720p" is two blocks over the same
    column.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    condition: dict[str, Any] = Field(
        default_factory=dict,
        description="The filters that pick the rows the overrides apply to, by filter name.",
    )
    overrides: dict[str, Any] = Field(
        default_factory=dict,
        description="The filters applied only to those rows, by filter name.",
    )

    def cache_key(self, entity: str) -> tuple:
        """The block's condition and overrides as a value that can be hashed, for the
        cache."""
        cond = steps_for(entity, self.condition, "keep")
        over = steps_for(entity, self.overrides, "keep")
        return ("when", cond, over)


class QueryBase(BaseModel):
    """What every query class shares.

    For example::

        query = Query(require="forest, river", exclude="night", min_score=50)
        best = query.sort("score_desc", top_n=200)
    """

    model_config = ConfigDict(frozen=True, extra="forbid", validate_assignment=False)

    #: The kind of thing the query searches: ``"post"`` or ``"pool"``. ``Query`` and
    #: ``PoolQuery`` each set it.
    entity: ClassVar[str] = POST

    on_missing: MissingPolicy | dict[str, MissingPolicy] = Field(
        default="keep",
        description=(
            "What to do with rows whose value is unknown. 'keep' (the default) means "
            "an unknown value is not grounds for exclusion. Override per filter with "
            "a mapping, e.g. {'min_area': 'drop'}."
        ),
    )
    scoped: tuple[ScopedBlock, ...] = Field(
        default=(),
        description="Conditional override blocks added by .when().",
    )
    shape: tuple[_ShapeStep, ...] = Field(
        default=(),
        description=(
            "Whole-selection shaping steps, applied in the order given, after every "
            "filter and before sorting. Never cached: their verdict on a row depends "
            "on the other rows, so they do not commute with subsetting. Each is "
            "{'op': name, ...}, with the parameters of a registered shaper."
        ),
    )
    sort_by: SortBy | None = Field(default=None, description="Ordering applied after filtering.")
    top_n: int | None = Field(
        default=None, gt=0, description="Keep only the first N rows after sorting."
    )
    seed: int | None = Field(
        default=None, description="Seed for sort_by='random', so a sample is repeatable."
    )

    # -- introspection ------------------------------------------------------------

    @field_validator("shape", mode="before")
    @classmethod
    def _shape_steps(cls, value: Any) -> Any:
        # Read against the shapers registered now, so an extension's is one too.
        if isinstance(value, (list, tuple)):
            return tuple(shape_from(op) for op in value)
        return value

    @field_validator("on_missing")
    @classmethod
    def _check_missing_policy(cls, value: Any) -> Any:
        allowed = {"keep", "drop"}
        if isinstance(value, str):
            if value not in allowed:
                raise ValueError(f"on_missing must be 'keep' or 'drop', got {value!r}")
            return value
        for name, policy in value.items():
            if policy not in allowed:
                raise ValueError(f"on_missing[{name!r}] must be 'keep' or 'drop', got {policy!r}")
            REGISTRY.get(cls.entity, name)  # raises UnknownFilterError with a field path
        return value

    def filter_values(self) -> dict[str, Any]:
        """The filter fields that were set. The query's own options, such as its order,
        are left out."""
        # Derived rather than hand-listed: a query-level field added later would
        # otherwise be silently treated as a filter and sent to the registry.
        reserved = set(QueryBase.model_fields)
        return {
            name: value
            for name, value in self.model_dump(exclude_none=True).items()
            if name not in reserved
        }

    def steps(self) -> tuple[FilterStep, ...]:
        """The filter steps, the cheapest first.

        This tuple is the cache key. The first few steps of it name a partly filtered
        frame that another query can reuse.
        """
        return steps_for(self.entity, self.filter_values(), self.on_missing)

    def cache_key(self) -> tuple:
        """The query's filter steps and ``when`` blocks as a value that can be hashed:
        what the cache keeps its frames by."""
        scoped = tuple(block.cache_key(self.entity) for block in self.scoped)
        return (self.entity, self.steps(), scoped)

    def identity(self) -> tuple:
        """Everything that decides which rows this query returns, as a value that can be
        hashed.

        It is ``cache_key`` with the shaping, the order and the limit. Those do not
        change a cached frame, but they do change the result: "the top 50" is not
        "all of them". A query inside another (the bridge between posts and pools) is
        identified by this, so the outer step's cache key changes whenever the inner
        result could.
        """
        return self.cache_key() + (
            tuple(repr(op) for op in self.shape),
            self.sort_by,
            self.top_n,
            self.seed,
        )

    def steps_describe_result(self) -> bool:
        """Whether this query's result is exactly the frame that ``steps()`` describes.

        Only then may a result be labelled with its steps, because that label is a
        cache key. It says "this frame is every row that matches these filters". A
        ``when`` block narrows further, and a sort or ``top_n`` reorders or cuts, so
        with any of them the label would be false. A later query with the same first
        steps would then get a frame with rows already missing.
        """
        return not (self.scoped or self.shape or self.sort_by or self.top_n)

    def explain(self) -> list[dict[str, Any]]:
        """What this query will do, step by step and in order, for ``--explain`` and for
        a UI."""
        rows = [
            {
                "order": i,
                "name": step.name,
                "cost": step.cost,
                "on_missing": step.on_missing,
                "media": sorted(step.spec.media) if step.spec.media else None,
                "description": step.describe(),
            }
            for i, step in enumerate(self.steps())
        ]
        for block in self.scoped:
            rows.append(
                {
                    "order": len(rows),
                    "name": "when",
                    "cost": 500,
                    "on_missing": "keep",
                    "media": None,
                    "description": f"when {block.condition} apply {block.overrides}",
                }
            )
        for op in self.shape:
            spec = SHAPERS.get(op.op)
            rows.append(
                {
                    "order": len(rows),
                    "name": op.op,
                    "cost": 900,
                    "on_missing": "keep",
                    "media": None,
                    "description": spec.describe(op),
                }
            )
        if self.sort_by:
            rows.append(
                {
                    "order": len(rows),
                    "name": "sort",
                    "cost": 1000,
                    "on_missing": "keep",
                    "media": None,
                    "description": f"sort by {self.sort_by}"
                    + (f", keep {self.top_n}" if self.top_n else ""),
                }
            )
        return rows

    # -- combinators --------------------------------------------------------------

    def where(self, name: str | None = None, /, **values: Any) -> QueryBase:
        """Return a copy with more filters set.

        For example::

            print(ws.count(Query().where(min_score=100)))  # 3

        It takes any registered filter by name, including one that a type checker
        does not yet know as a keyword argument. It is also how a UI builds a query
        one field at a time.

        The filters are keyword arguments, as in ``.where(min_score=300)``, and
        ``values`` holds them. ``name`` is not used: giving it raises a UsageError.
        """
        merged: dict[str, Any] = dict(values)
        if name is not None:
            raise UsageError("where() takes keyword arguments only, e.g. .where(min_score=300)")
        for key in merged:
            REGISTRY.get(self.entity, key)
        # Validated, not model_copy(update=...): that would keep a value unchecked, such
        # as the text "12" for min_score. And a filter registered after this query's
        # class was made has no field in it, so the query moves to the class made from
        # today's filters, which has it.
        return query_model(self.entity).model_validate({**query_data(self), **merged})

    def when(self, **kwargs: Any) -> QueryBase:
        """Apply overrides only to the rows that match a condition.

        The condition is made of the keys ``media``, ``ratings``, ``extensions``,
        ``min_date`` and ``max_date``, which select those rows. Every other key is an
        override applied to them.

        For example::

            videos = Query(min_area=640 * 480).when(media={"video"}, min_duration=5)
            print(len(videos.scoped))  # 1

        Here ``media`` is the condition, and ``min_duration`` the override.

        ``kwargs`` holds the condition and the overrides together.

        Without a condition it raises a ConfigError.
        """
        condition = {k: v for k, v in kwargs.items() if k in _CONDITION_FILTERS}
        overrides = {k: v for k, v in kwargs.items() if k not in _CONDITION_FILTERS}
        if not condition:
            raise ConfigError(
                msg(
                    "when() needs a condition; use one of {condition_filters}, e.g. .when(media={{'video'}}, ...)",
                    condition_filters=sorted(_CONDITION_FILTERS),
                )
            )
        if not overrides:
            raise ConfigError(msg("when() needs at least one override to apply"))
        for key in (*condition, *overrides):
            REGISTRY.get(self.entity, key)
        block = ScopedBlock(condition=condition, overrides=overrides)
        return self.model_copy(update={"scoped": (*self.scoped, block)})

    def shaped(self, op: str, **params: Any) -> QueryBase:
        """Add a shaping step.

        The steps run in the order they are added, and the order matters.
        ``.shaped("min_group_size", ...).shaped("limit_per", ...)`` drops the thin
        groups and then levels what is left. The reverse order gives a different
        result.

        ``op`` is the step's name, and ``params`` are its settings as keyword
        arguments.
        """
        built = shape_from({"op": op, **params})
        return self.model_copy(update={"shape": (*self.shape, built)})

    def top_percent(self, q: float, *, by: str = "score", within: str | None = None) -> QueryBase:
        """Keep the best ``q`` of the selection, or of each group.

        For example::

            print(len(ws.collect(Query(require="forest").top_percent(0.25))))  # 3

        ``q`` is a fraction, so 0.05 keeps the best 5%. ``by`` is what ranks the
        posts: ``score``, ``fav_count``, ``date``, ``id`` or ``file_size``.
        ``within`` names a grouping, such as ``"year"``, and the best ``q`` of each
        group is then kept.
        """
        return self.shaped("top_percent", q=q, by=by, within=within)

    def limit_per(self, group: str, n: int, **params: Any) -> QueryBase:
        """Keep at most ``n`` posts from any one group.

        For example::

            print(len(ws.collect(Query(require="forest").limit_per("artist", 2))))  # 4

        ``group`` names the grouping, and ``params`` are the step's other settings as
        keyword arguments.
        """
        return self.shaped("limit_per", group=group, n=n, **params)

    def min_group_size(self, group: str, n: int, **params: Any) -> QueryBase:
        """Drop groups with fewer than ``n`` posts.

        ``group`` names the grouping, and ``params`` are the step's other settings as
        keyword arguments.
        """
        return self.shaped("min_group_size", group=group, n=n, **params)

    def sort(self, by: str, *, top_n: int | None = None, seed: int | None = None) -> QueryBase:
        """A copy of the query sorted by ``by``, such as ``"score_desc"``. ``top_n``
        keeps only that many from the top, and ``seed`` fixes a random order.

        For example::

            best = ws.collect(query.sort("score_desc", top_n=2))
            print(best.df["id"].to_list())  # [9, 1]
        """
        return self.model_copy(update={"sort_by": by, "top_n": top_n, "seed": seed})

    def limit(self, n: int) -> QueryBase:
        """A copy of the query that keeps only the first ``n`` in its order."""
        return self.model_copy(update={"top_n": n})


#: Filters usable as a ``when()`` condition. Categorical or cheaply comparable, so a
#: scoped block stays a single pass rather than a nested query.
#:
#: The date bounds are here so that a threshold can vary with age --
#: ``q.when(max_date="2015", min_score=2000).when(min_date="2016", min_score=800)``
#: expresses "older posts have had longer to accumulate score, so ask more of them" as
#: a step function. That is the useful part of a "dynamic filter" whose value is an
#: arbitrary expression, without the parts that would break the cache key (no stable
#: hash for an expression) or the generated UI (no widget for arbitrary code).
_CONDITION_FILTERS = frozenset({"media", "ratings", "extensions", "min_date", "max_date"})


def _pydantic_field(spec: FilterSpec) -> tuple[Any, Any]:
    """A filter's query keyword: the shared FieldSpec conversion plus filter metadata.

    The conversion itself lives in :func:`boorulab._registry.field_info`, shared with the
    shaping registry; only the keys a UI reads to lay filters out -- cost, media scope,
    column -- are specific to filters and added here.
    """
    from .._registry import field_info

    extra: dict[str, Any] = {"x-cost": spec.cost}
    if spec.media:
        extra["x-media"] = sorted(spec.media)
    if spec.column:
        extra["x-column"] = spec.column
    if spec.bridges_to:
        extra["x-bridges-to"] = spec.bridges_to
    return field_info(spec.field, title=spec.name.replace("_", " ").title(), extra=extra)


class _Models:
    """The query class for each set of registered filters, and the latest per entity
    with the registry version it was checked at. Locked: the app asks from several
    threads, and an extension can register a filter while it runs."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.by_filters: dict[tuple, type[QueryBase]] = {}
        self.latest: dict[str, tuple[int, type[QueryBase]]] = {}


_MODELS = _Models()


def query_model(entity: str) -> Any:
    """The query class for an entity's registered filters, built once per set of them: a
    :class:`QueryBase` whose fields are made at run time, so typed as ``Any``.

    ``boorulab.Query`` and ``boorulab.PoolQuery`` are these, so a nested query validated
    by a bridge filter is an instance of the same class a caller writes. A filter
    registered later -- by an extension the app loads after import -- makes the next
    call build a class that includes it; when the filters are back to a set seen
    before, its class is reused, so queries keep comparing equal.
    """
    with _MODELS.lock:
        latest = _MODELS.latest.get(entity)
        if latest is not None and latest[0] == REGISTRY.version:
            return latest[1]
        signature = (entity,) + tuple((spec.name, id(spec)) for spec in REGISTRY.for_entity(entity))
        model = _MODELS.by_filters.get(signature)
        if model is None:
            name = "Query" if entity == POST else f"{entity.title()}Query"
            model = _MODELS.by_filters[signature] = build_query_model(entity, name)
        _MODELS.latest[entity] = (REGISTRY.version, model)
        return model


def as_query_dict(value: Any, entity: str) -> dict[str, Any] | None:
    """Normalise a nested query -- an instance, a mapping or a criteria string -- to
    the plain mapping a query stores, validating it on the way.

    Stored as plain data rather than as a model so the outer query still round-trips
    through JSON (contract R2). Defaults are left out, so two spellings of one query
    store identically.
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
        model = value
    elif isinstance(value, str):
        model = query_model(entity)(**parse_criteria(value, entity))
    elif isinstance(value, Mapping):
        model = query_model(entity).model_validate(dict(value))
    else:
        raise ConfigError(
            msg(
                "expected a {entity} query, a mapping or a criteria string, not {name}",
                entity=entity,
                name=type(value).__name__,
            )
        )
    return query_data(model)


def query_data(query: QueryBase) -> dict[str, Any]:
    """A query as plain data, leaving out what is at its default.

    Except a shaping op's ``op``: it is the tag the op is validated back by, and as a
    default it would be dropped like any other -- leaving ``{"q": 0.1, "within":
    "year"}``, which no longer says which operation it was.
    """
    data = query.model_dump(exclude_defaults=True)
    if query.shape:
        data["shape"] = [
            {"op": op.op, **op.model_dump(exclude_defaults=True)} for op in query.shape
        ]
    return data


def build_query_model(entity: str, class_name: str) -> type[QueryBase]:
    """Make a query class from every filter registered for an entity.

    This is the one place where a registered filter becomes a keyword argument, which
    is why adding a filter needs no edit here.
    """
    fields = {spec.name: _pydantic_field(spec) for spec in REGISTRY.for_entity(entity)}
    if entity == POOL:
        fields["sort_by"] = (
            PoolSortBy | None,
            Field(default=None, description="Ordering applied after filtering."),
        )
    # Fields made at run time from the registry, which no type checker can follow.
    model = create_model(class_name, __base__=QueryBase, **fields)  # type: ignore[call-overload]
    model.entity = entity
    model.__doc__ = (
        f"What a search for {entity}s asks for. It has one field for each {entity} filter, "
        f'made from the filter registry: ``REGISTRY.for_entity("{entity}")`` lists them.'
    )
    return model


__all__ = [
    "as_query_dict",
    "build_query_model",
    "coerce_text",
    "parse_criteria",
    "PoolSortBy",
    "query_data",
    "query_model",
    "QueryBase",
    "ScopedBlock",
    "SortBy",
]
