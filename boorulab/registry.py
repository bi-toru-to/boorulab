"""The filter registry.

One declarative registration per filter is the single source of truth. From it the
library derives the query keyword and its validation, the JSON Schema a UI renders a
widget from, the cache-key identity, the position in the cheap-to-expensive filter
order, null handling, the ``explain()`` row, and the CLI flag. Adding a filter is one
class; nothing else in the codebase changes.

``entity`` is what lets the registry filter more than one kind of thing. Posts are
one entity, pools another; a third costs a new value rather than a new system.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Hashable, Iterable, Mapping, Sequence

from ._registry import FieldSpec, Registry
from .errors import ConfigError, UnknownFilterError, UsageError
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    import polars as pl


POST = "post"
POOL = "pool"

# How a filter treats rows where the column it reads is null, and rows outside the
# media types it applies to. "keep" means an unknown or inapplicable value is not
# grounds for exclusion, which is the default everywhere.
MissingPolicy = str  # "keep" | "drop"


class FilterSpec:
    """The base class of a registered filter.

    A subclass sets the class attributes and writes :meth:`expr`. The registry holds
    one object of each subclass, and the object keeps no state. A :class:`FilterStep`
    pairs one with a value.
    """

    #: The kind of thing the filter is for: ``"post"`` or ``"pool"``.
    entity: ClassVar[str] = POST
    #: The filter's name, which is its field in a query.
    name: ClassVar[str] = ""
    #: How much work the filter is. Filters that cost less run first.
    cost: ClassVar[int] = 100
    #: The column the filter reads, when it reads one. The rule for unknown values
    #: applies to that column.
    column: ClassVar[str | None] = None
    #: The media types the filter means something for. ``None`` means all of them.
    media: ClassVar[frozenset[str] | None] = None
    #: What happens to rows of other media types. ``"keep"`` leaves them in.
    out_of_scope: ClassVar[MissingPolicy] = "keep"
    #: Whether the query's rule for unknown values applies to this filter's expression.
    honours_missing: ClassVar[bool] = True
    #: The other kind of thing the filter searches, for a filter that holds a query of
    #: its own (posts by their pools). The cache then counts that query as part of the
    #: filter's value.
    bridges_to: ClassVar[str | None] = None
    #: How the filter's results nest as its value changes. The cache uses it to answer a
    #: narrower query from a wider one it kept. ``"min"`` is a lower bound: ``>= 100``
    #: holds every ``>= 150`` row. ``"max"`` is an upper bound: ``<= 500`` holds every
    #: ``<= 200`` row. ``"superset"`` is membership: ``in {a, b}`` holds every ``in
    #: {a}`` row. ``None`` claims no order, and then only the same value is used again.
    #: A wrong value here gives wrong rows, so set it only where the rule always holds.
    monotone: ClassVar[str | None] = None
    #: The other filters whose values this filter's expression reads. Their values are
    #: given to ``expr`` as ``ctx.values``, and count as part of this filter's value in
    #: the cache. ``exclude`` names ``require``, because what an exclusion leaves out
    #: depends on what ``require`` asked for.
    depends_on: ClassVar[tuple[str, ...]] = ()
    field: ClassVar[FieldSpec]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.__dict__.get("name") and not cls.__dict__.get("field"):
            raise UsageError(f"{cls.__name__} sets a name but no 'field' spec")
        # The help a filter declares for its form field is its documentation; a class
        # with no docstring of its own gets it, so help() and the UI say the same thing.
        field_spec = cls.__dict__.get("field")
        if field_spec is not None and not (cls.__dict__.get("__doc__") or "").strip():
            cls.__doc__ = f"``{cls.name}`` ({cls.entity} filter): {field_spec.help}"

    def expr(self, value: Any, ctx: FilterContext) -> pl.Expr:
        """Return a true-or-false expression that selects the rows this filter keeps."""
        raise NotImplementedError

    def elsewhere(self, value: Any, home: FilterContext) -> Any:
        """``value`` as another database is asked it, in a search of several together
        (:meth:`boorulab.catalog.Catalog.translate`). The search is written for the
        home database, whose context is ``home``. A value that names something of the
        home database's own, such as one of its posts by id, means nothing on another
        database, or means something else. Return the value that means the same
        there. By default the value is returned unchanged."""
        return value

    def normalise(self, value: Any) -> Hashable:
        """Reduce a value to a fixed form that can be hashed, for the cache key.

        Two queries that mean the same must give the same form, and two that differ
        must not. Everything the cache reuses rests on this.
        """
        if isinstance(value, (list, tuple)):
            return ("seq", tuple(self.normalise(v) for v in value))
        if isinstance(value, (set, frozenset)):
            return ("set", tuple(sorted(repr(v) for v in value)))
        if isinstance(value, dict):
            return ("map", tuple(sorted((k, self.normalise(v)) for k, v in value.items())))
        return value

    def describe(self, value: Any) -> str:
        """One line for a person, for ``Query.explain()``."""
        if isinstance(value, (set, frozenset)):
            # A set's repr is "frozenset({'series'})", which is noise in a table.
            return msg("{name} = {value}", name=self.name, value=sorted(value, key=str))
        return msg("{name} = {value!r}", name=self.name, value=value)


@dataclass(frozen=True, slots=True)
class FilterContext:
    """What a filter needs, beyond its own value, to build its expression.

    It is given when the filter is applied and is not kept on the spec. Specs then
    hold no state, and one registry serves every workspace in the process.
    """

    #: The database's tags: a :class:`~boorulab.db.tags.TagVocab`.
    vocab: Any = None
    #: The database's pools: a :class:`~boorulab.db.pools.PoolIndex`.
    pools: Any = None
    #: The workspace, for a filter that searches something else through it.
    store: Any = None
    #: The query's rule for rows whose value is unknown.
    on_missing: MissingPolicy = "keep"
    extras: dict[str, Any] = field(default_factory=dict)
    #: The values of the filters a step named in ``depends_on``, set for each step by
    #: the engine. It is empty for a filter that depends on nothing.
    values: Mapping[str, Any] = field(default_factory=dict)
    #: The workspace's :class:`~boorulab.sites.Site`, for a filter whose values are the
    #: site's own words, such as rating names. ``None`` means the default site.
    site: Any = None


@dataclass(frozen=True, slots=True)
class FilterStep:
    """A filter with a value: what the cache keeps results by.

    Two steps are equal when they have the same filter, the same value in its normal
    form, and the same rule for unknown values. So ``min_score=300`` reached in two
    ways is one cache entry, and a different rule for unknown values is another. For
    a filter with ``depends_on``, different values of the filters it depends on are
    different entries too.
    """

    spec: FilterSpec
    value: Any
    key: Hashable
    on_missing: MissingPolicy = "keep"
    #: ``(name, value)`` for each filter in ``spec.depends_on``, as the query set them.
    deps: tuple[tuple[str, Any], ...] = ()
    #: The same, normalised, which is what identity compares.
    dep_key: Hashable = ()

    @classmethod
    def bind(
        cls,
        spec: FilterSpec,
        value: Any,
        on_missing: MissingPolicy = "keep",
        deps: tuple[tuple[str, Any], ...] = (),
    ) -> FilterStep:
        """A step of ``spec`` with ``value``, with its cache key and its rule for
        unknown values settled.

        ``on_missing`` is the query's rule for unknown values, and ``deps`` are the
        values of the filters the spec depends on.
        """
        policy = on_missing if spec.honours_missing else "keep"
        return cls(
            spec=spec,
            value=value,
            key=spec.normalise(value),
            on_missing=policy,
            deps=deps,
            dep_key=tuple((name, spec.normalise(dep)) for name, dep in deps),
        )

    @property
    def name(self) -> str:
        """The filter's name."""
        return self.spec.name

    @property
    def cost(self) -> int:
        """The filter's cost: cheaper steps run first."""
        return self.spec.cost

    def __hash__(self) -> int:
        return hash((self.spec.entity, self.spec.name, self.key, self.on_missing, self.dep_key))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FilterStep):
            return NotImplemented
        return (
            self.spec.entity == other.spec.entity
            and self.spec.name == other.spec.name
            and self.key == other.key
            and self.on_missing == other.on_missing
            and self.dep_key == other.dep_key
        )

    def describe(self) -> str:
        """The step in words, for an explanation."""
        return self.spec.describe(self.value)

    def subsumes(self, wanted: FilterStep) -> bool:
        """Whether a frame filtered by this step holds every row that ``wanted``
        selects.

        A batch that asks for ``min_score >= 150`` can then start from the frame
        already filtered to ``>= 100``, and need not read the table again. Batches
        often share a filter and seldom share its exact value.

        The answer is False unless it is certain, because a wrong True would give
        wrong rows.
        """
        if self.spec.entity != wanted.spec.entity or self.spec.name != wanted.spec.name:
            return False
        # A step whose meaning depends on another filter's value only says anything
        # about a query in which that other value is the same.
        if self.dep_key != wanted.dep_key:
            return False
        # A cached frame that kept unknown values is a superset of one that dropped
        # them, but not the other way round.
        if self.on_missing != wanted.on_missing and self.on_missing != "keep":
            return False
        if self.key == wanted.key:
            return True

        kind = self.spec.monotone
        if kind is None:
            return False
        try:
            if kind == "min":
                return self.value <= wanted.value
            if kind == "max":
                return self.value >= wanted.value
            if kind == "superset":
                return set(self.value) >= set(wanted.value)
            if kind == "subset":
                # For an *exclusion* set the containment runs the other way: excluding
                # {gif} keeps every row that excluding {gif, swf} keeps, so the smaller
                # exclusion is the looser frame.
                return set(self.value) <= set(wanted.value)
        except TypeError:
            return False
        return False


class FilterRegistry(Registry[FilterSpec]):
    """Holds every registered filter, grouped by entity.

    The shared :class:`~boorulab._registry.Registry` with the three filter-specific
    choices: specs enumerate in cost order, because that is the order they are applied
    in; a missing name raises :class:`UnknownFilterError` whose field path is the name
    itself, because a filter's field *is* its keyword; and ``get`` takes the entity
    first, which is how every caller has always spelled it.
    """

    def __init__(self) -> None:
        super().__init__("filter", by_entity=True)
        #: Bumped on every change, so models built from the filters (the query
        #: classes) know to rebuild when an extension adds one after import.
        self.version = 0

    def add(self, spec: FilterSpec) -> FilterSpec:
        """Register a filter; the version changes, so cached query models are rebuilt."""
        added = super().add(spec)
        self.version += 1
        return added

    def discard(self, name: str, entity: str | None = None) -> None:
        """Remove a filter, as an extension that failed to load is rolled back."""
        super().discard(name, entity)
        self.version += 1

    def get(self, entity: str, name: str) -> FilterSpec:  # type: ignore[override]
        """The filter named ``name`` for ``entity``, or a ConfigError naming the closest."""
        return self.lookup(name, entity)

    def for_entity(self, entity: str) -> tuple[FilterSpec, ...]:
        """All specs for an entity, in the canonical cheap-to-expensive order."""
        return self.specs(entity)

    def names(self, entity: str) -> tuple[str, ...]:  # type: ignore[override]
        """The names of ``entity``'s filters, in order."""
        return tuple(spec.name for spec in self.specs(entity))

    def _order(self, spec: FilterSpec) -> tuple:
        return (spec.cost, spec.name)

    def _unknown(self, name: str, entity: str | None) -> ConfigError:
        known = ", ".join(sorted(s.name for s in self.specs(entity))) or "none"
        return UnknownFilterError(
            msg(
                "no filter named {name!r} for entity {entity!r}; known: {known}",
                name=name,
                entity=entity,
                known=known,
            ),
            field_path=(name,),
            input_value=name,
        )

    def _duplicate_message(self, spec: FilterSpec, existing: FilterSpec) -> str:
        return f"filter {spec.entity}.{spec.name} already registered by {type(existing).__name__}"


REGISTRY = FilterRegistry()


def register_filter(spec_cls: type[FilterSpec]) -> type[FilterSpec]:
    """A decorator that registers a filter class. A filter needs nothing else to be
    added.

    For example::

        import polars as pl


        @register_filter
        class WiderThan(FilterSpec):
            # Skips pictures that are this wide or narrower.

            entity = POST
            name = "wider_than"
            column = "image_width"
            field = FieldSpec(annotation=int, label="Wider than", help="Skip narrower pictures.")

            def expr(self, value, ctx):
                return pl.col("image_width") > value


        print(ws.count(Query().where(wider_than=5000)))  # 0
    """
    return REGISTRY.register(spec_cls)


def cli_flag(name: str) -> str:
    """Derive the command-line flag for a filter, e.g. min_score -> --min-score."""
    return "--" + name.replace("_", "-")


def apply_missing_policy(expr: pl.Expr, column: str | None, policy: MissingPolicy) -> pl.Expr:
    """Wrap a comparison so nulls are an explicit decision rather than an accident.

    Under three-valued logic ``null >= x`` is null and the row silently disappears --
    every post with a blank date would leave any date-filtered batch. Here "keep" is
    the default: an unknown value is not grounds
    for exclusion.

    ``column`` is accepted, as filters written for it pass one, and not read: the test
    is on the *predicate's* own nullity rather than on some named column's.
    Checking a column only works for a filter that reads exactly one, and several do
    not: ``min_area`` multiplies two columns, and ``min_up_ratio`` yields null when a
    post has no recorded votes even though ``up_score`` is a perfectly good zero.
    Filling the predicate covers every one of those uniformly, and every future filter
    inherits it without having to declare anything.
    """
    return expr.fill_null(policy == "keep")


def apply_media_scope(
    expr: pl.Expr, media: Iterable[str] | None, out_of_scope: MissingPolicy
) -> pl.Expr:
    """Restrict a filter to the media types it is meaningful for.

    ``min_duration`` narrows the videos and leaves the images alone, rather than
    excluding everything that has no duration.
    """
    if not media:
        return expr
    import polars as pl_

    in_scope = pl_.col("media_type").cast(pl_.String).is_in(sorted(media))
    if out_of_scope == "keep":
        return ~in_scope | (in_scope & expr)
    return in_scope & expr


def steps_for(
    entity: str,
    values: dict[str, Any],
    on_missing: MissingPolicy | dict[str, MissingPolicy],
) -> tuple[FilterStep, ...]:
    """Bind a mapping of filter name to value into ordered, hashable steps."""
    steps: list[FilterStep] = []
    for name, value in values.items():
        if value is None:
            continue
        spec = REGISTRY.get(entity, name)
        policy = on_missing.get(name, "keep") if isinstance(on_missing, dict) else on_missing
        deps = tuple((dep, values.get(dep)) for dep in spec.depends_on)
        steps.append(FilterStep.bind(spec, value, policy, deps))
    steps.sort(key=lambda s: (s.cost, s.name))
    return tuple(steps)


def schema_rows(entity: str) -> Sequence[dict[str, Any]]:
    """A flat description of an entity's filters, for CLI help and UI form building."""
    rows = []
    for spec in REGISTRY.for_entity(entity):
        f = spec.field
        rows.append(
            {
                "name": spec.name,
                "flag": cli_flag(spec.name),
                "label": f.label or spec.name.replace("_", " "),
                "help": f.help,
                "unit": f.unit,
                "widget": f.widget,
                "cost": spec.cost,
                "column": spec.column,
                "media": sorted(spec.media) if spec.media else None,
                "bridges_to": spec.bridges_to,
            }
        )
    return rows
