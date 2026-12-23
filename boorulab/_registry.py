"""Machinery shared by every registry in the library.

Filters, shapers, groupings, attributes and tag operations are one idea applied to
different things: a name maps to a stateless spec, the specs can be enumerated for a
UI, and each declares its parameters through :class:`FieldSpec`, so a pydantic model
and a JSON Schema fall out of a single declaration.

Written once here, so the registries cannot each grow a copy of the
FieldSpec-to-pydantic conversion, and the rules have one place to live rather than
several to drift apart in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Generic, Iterator, Mapping, Protocol, Sequence, TypeVar

from .errors import ConfigError, UsageError
from .i18n import msg


class _Named(Protocol):
    """What a registry holds: anything with a name."""

    @property
    def name(self) -> str: ...


T = TypeVar("T", bound=_Named)


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """Everything needed to make a pydantic field and a UI widget, in one place."""

    annotation: Any
    default: Any = None
    label: str = ""
    help: str = ""
    unit: str | None = None
    widget: str | None = None
    ge: float | None = None
    le: float | None = None
    gt: float | None = None
    lt: float | None = None
    examples: tuple[Any, ...] = ()
    #: The values a form offers to pick from, for a ``select`` widget. They are offered
    #: and not enforced: the annotation and the code say what is valid.
    choices: tuple[Any, ...] = ()

    def json_schema_extra(self) -> dict[str, Any]:
        """The field's extra JSON Schema keys for a form: ``x-unit`` and ``x-widget``."""
        extra: dict[str, Any] = {}
        if self.unit:
            extra["x-unit"] = self.unit
        if self.widget:
            extra["x-widget"] = self.widget
        return extra


class Registry(Generic[T]):
    """Stateless specs by name, optionally partitioned by entity.

    The two registries this replaced differed in exactly three respects, which are the
    three hooks here: the order specs enumerate in (filters by cost, everything else by
    name), the error a failed lookup raises and the field path it carries (a filter's
    field *is* its name; a grouping is chosen through a ``group`` parameter), and the
    wording of a duplicate registration.
    """

    def __init__(self, kind: str, *, by_entity: bool = False) -> None:
        self.kind = kind
        self.by_entity = by_entity
        self._items: dict[str | None, dict[str, T]] = {}
        self._loaders: list[Callable[[], None]] = []

    def on_first_read(self, load: Callable[[], None]) -> None:
        """Call ``load`` -- which registers specs, as importing a module of them does --
        before this registry is first read, rather than when it is made: so registering
        the built-in ones costs nothing until something asks for them."""
        self._loaders.append(load)

    def _ready(self) -> None:
        while self._loaders:  # taken off first: a loader may read the registry itself
            self._loaders.pop(0)()

    # -- registration -------------------------------------------------------------

    def add(self, spec: T) -> T:
        """Register a spec under its name; a second spec of the same name is refused."""
        name = getattr(spec, "name", "")
        if not name:
            raise UsageError(f"{type(spec).__name__} must set a 'name'")
        bucket = self._items.setdefault(self._bucket(spec), {})
        if name in bucket:
            raise UsageError(self._duplicate_message(spec, bucket[name]))
        bucket[name] = spec
        return spec

    def register(self, spec_cls: type[T]) -> type[T]:
        """Class decorator form: instantiate once and keep the singleton."""
        self.add(spec_cls())
        return spec_cls

    def discard(self, name: str, entity: str | None = None) -> None:
        """Remove a spec if present -- for replacing one, never during a lookup."""
        self._items.get(entity if self.by_entity else None, {}).pop(name, None)

    # -- lookup -------------------------------------------------------------------

    def lookup(self, name: str, entity: str | None = None) -> T:
        """The spec named ``name``, or a ConfigError that names the closest."""
        self._ready()
        try:
            return self._items[entity if self.by_entity else None][name]
        except KeyError:
            raise self._unknown(name, entity) from None

    def get(self, name: str, entity: str | None = None) -> T:
        """The spec named ``name``, as :meth:`lookup`."""
        return self.lookup(name, entity)

    def specs(self, entity: str | None = None) -> tuple[T, ...]:
        """Every spec registered, in order."""
        self._ready()
        bucket = self._items.get(entity if self.by_entity else None, {})
        return tuple(sorted(bucket.values(), key=self._order))

    def names(self, entity: str | None = None) -> list[str]:
        """The names of the specs registered, in order."""
        return [spec.name for spec in self.specs(entity)]

    def entities(self) -> tuple[str, ...]:
        """The entities specs are registered for."""
        self._ready()
        return tuple(sorted(key for key in self._items if key is not None))

    def __contains__(self, name: object) -> bool:
        self._ready()
        return any(name in bucket for bucket in self._items.values())

    def __iter__(self) -> Iterator[T]:
        if self.by_entity:
            for entity in self.entities():
                yield from self.specs(entity)
        else:
            yield from self.specs()

    def __len__(self) -> int:
        self._ready()
        return sum(len(bucket) for bucket in self._items.values())

    # -- hooks --------------------------------------------------------------------

    def _bucket(self, spec: T) -> str | None:
        return getattr(spec, "entity", None) if self.by_entity else None

    def _order(self, spec: T) -> tuple:
        return (spec.name,)

    def _unknown(self, name: str, entity: str | None) -> ConfigError:
        available = ", ".join(self.names(entity)) or "none"
        return ConfigError(
            msg(
                "unknown {kind} {name!r}; available: {available}",
                kind=self.kind,
                name=name,
                available=available,
            ),
            field_path=(self.kind,),
            input_value=name,
        )

    def _duplicate_message(self, spec: T, existing: T) -> str:
        return f"{self.kind} {spec.name!r} is already registered"


# ------------------------------------------------------------------------ pydantic


def term_groups(value: Any) -> tuple[tuple[Any, ...], ...]:
    """A membership filter's value as groups: a post in some member of every group.

    ``list:a,b`` is one group (in a or in b); ``list:a list:b`` is two (in a and in b),
    as two tags are both required -- and ``pool:`` the same. A plain sequence of names
    is one group, as searches and collections saved before groups existed hold it, so
    they mean what they did.
    """
    items = tuple(value or ())
    if not any(isinstance(item, (tuple, list)) for item in items):
        return (items,) if items else ()
    return tuple(tuple(item) if isinstance(item, (tuple, list)) else (item,) for item in items)


def describe_groups(label: str, groups: tuple[tuple[Any, ...], ...]) -> str:
    """Groups in words for a funnel step: ``in_lists (a or b) and c``. The words that
    join them are the request's language's (the funnel is made to be read at once)."""
    from .i18n import translate

    either, both = translate(msg(" or ")), translate(msg(" and "))
    if len(groups) == 1:
        return msg("{label} {groups}", label=label, groups=either.join(map(str, groups[0])))
    return msg(
        "{label} {groups}",
        label=label,
        groups=both.join(
            f"({either.join(map(str, group))})" if len(group) > 1 else str(group[0])
            for group in groups
        ),
    )


def plain_annotation(annotation: Any) -> Any:
    """``tuple[...]`` as ``tuple``, ``frozenset[...]`` as ``frozenset``: the kind a form, a
    flag or a search reads a value as, whatever its items may be."""
    from typing import get_origin

    return get_origin(annotation) or annotation


def field_info(
    field: FieldSpec, *, title: str, extra: Mapping[str, Any] | None = None
) -> tuple[Any, Any]:
    """The ``(annotation, FieldInfo)`` pair ``create_model`` wants, from a FieldSpec.

    ``title`` is the fallback used when the spec has no label; ``extra`` adds
    registry-specific schema keys, such as a filter's cost, for a UI to read.
    """
    from pydantic import Field

    annotation = field.annotation
    if annotation is frozenset:
        annotation = frozenset[str]
    elif annotation is tuple:
        # int | str because id lists are the only tuple-valued parameters, and post
        # ids are integers everywhere else in the library. Requiring str would make
        # Query(skip_ids=history.obtained()) a validation error -- the most natural
        # thing a caller could write.
        annotation = tuple[int | str, ...]

    constraints = {
        key: getattr(field, key)
        for key in ("ge", "le", "gt", "lt")
        if getattr(field, key) is not None
    }
    schema_extra = field.json_schema_extra()
    if extra:
        schema_extra.update(extra)
    info = Field(
        default=field.default,
        title=field.label or title,
        description=field.help or None,
        examples=list(field.examples) or None,
        json_schema_extra=schema_extra,
        **constraints,
    )
    return (annotation | None, info)


def discriminated_union(models: Sequence[type], discriminator: str = "op") -> Any:
    """A tagged union of models, so a list of heterogeneous ops validates by its tag."""
    from typing import Annotated, Union

    from pydantic import Field

    members = tuple(models)
    if not members:
        raise UsageError("a union needs at least one member")
    if len(members) == 1:
        return members[0]
    return Annotated[Union[members], Field(discriminator=discriminator)]


def field_rows(fields: Mapping[str, FieldSpec]) -> dict[str, dict[str, Any]]:
    """Plain-data description of a parameter set, for a UI that renders a form."""
    return {
        key: {
            "type": getattr(plain_annotation(field.annotation), "__name__", str(field.annotation)),
            "default": field.default,
            "label": field.label,
            "help": field.help,
            "widget": field.widget,
            "unit": field.unit,
        }
        for key, field in fields.items()
    }


__all__ = [
    "FieldSpec",
    "Registry",
    "discriminated_union",
    "field_info",
    "field_rows",
]
