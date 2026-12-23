---
type: reference
version: 0.1.0
owner: bi-toru-to
---

# Filters

Every filter a query takes is an entry in a registry. An extension adds one with `register_filter`, and the query classes gain its field. Import each name from `boorulab`, as in `from boorulab import REGISTRY`. [Writing an extension](../../extending.md) shows them in use. This page is part of the [Python library reference](index.md).

<!-- Written by scripts/docs_reference.py from the code: change the code, then run it. -->

## REGISTRY {#REGISTRY}

Every filter, by what it filters. `REGISTRY.for_entity(POST)` lists the post filters, and `register_filter` adds one.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## FilterSpec {#FilterSpec}

```python
FilterSpec()
```

The base class of a registered filter.

A subclass sets the class attributes and writes [`expr`](#FilterSpec-expr). The registry holds
one object of each subclass, and the object keeps no state. A [`FilterStep`](more.md#FilterStep)
pairs one with a value.

Attributes of the class:

- `entity: ClassVar[str] = "post"`: The kind of thing the filter is for: `"post"` or `"pool"`.
- `name: ClassVar[str] = ""`: The filter's name, which is its field in a query.
- `cost: ClassVar[int] = 100`: How much work the filter is. Filters that cost less run first.
- `column: ClassVar[str | None] = None`: The column the filter reads, when it reads one. The rule for unknown values applies to that column.
- `media: ClassVar[frozenset[str] | None] = None`: The media types the filter means something for. `None` means all of them.
- `out_of_scope: ClassVar[MissingPolicy] = "keep"`: What happens to rows of other media types. `"keep"` leaves them in.
- `honours_missing: ClassVar[bool] = True`: Whether the query's rule for unknown values applies to this filter's expression.
- `bridges_to: ClassVar[str | None] = None`: The other kind of thing the filter searches, for a filter that holds a query of its own (posts by their pools). The cache then counts that query as part of the filter's value.
- `monotone: ClassVar[str | None] = None`: How the filter's results nest as its value changes. The cache uses it to answer a narrower query from a wider one it kept. `"min"` is a lower bound: `>= 100` holds every `>= 150` row. `"max"` is an upper bound: `<= 500` holds every `<= 200` row. `"superset"` is membership: `in {a, b}` holds every `in {a}` row. `None` claims no order, and then only the same value is used again. A wrong value here gives wrong rows, so set it only where the rule always holds.
- `depends_on: ClassVar[tuple[str, ...]] = ()`: The other filters whose values this filter's expression reads. Their values are given to `expr` as `ctx.values`, and count as part of this filter's value in the cache. `exclude` names `require`, because what an exclusion leaves out depends on what `require` asked for.

### FilterSpec.expr {#FilterSpec-expr}

```python
FilterSpec.expr(value: Any, ctx: FilterContext) -> pl.Expr
```

Return a true-or-false expression that selects the rows this filter keeps.

### FilterSpec.elsewhere {#FilterSpec-elsewhere}

```python
FilterSpec.elsewhere(value: Any, home: FilterContext) -> Any
```

`value` as another database is asked it, in a search of several together
(`boorulab.catalog.Catalog.translate`). The search is written for the
home database, whose context is `home`. A value that names something of the
home database's own, such as one of its posts by id, means nothing on another
database, or means something else. Return the value that means the same
there. By default the value is returned unchanged.

### FilterSpec.normalise {#FilterSpec-normalise}

```python
FilterSpec.normalise(value: Any) -> Hashable
```

Reduce a value to a fixed form that can be hashed, for the cache key.

Two queries that mean the same must give the same form, and two that differ
must not. Everything the cache reuses rests on this.

### FilterSpec.describe {#FilterSpec-describe}

```python
FilterSpec.describe(value: Any) -> str
```

One line for a person, for `Query.explain()`.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## FieldSpec {#FieldSpec}

```python
FieldSpec(
    annotation: Any,
    default: Any = None,
    label: str = "",
    help: str = "",
    unit: str | None = None,
    widget: str | None = None,
    ge: float | None = None,
    le: float | None = None,
    gt: float | None = None,
    lt: float | None = None,
    examples: tuple[Any, ...] = (),
    choices: tuple[Any, ...] = (),
)
```

Everything needed to make a pydantic field and a UI widget, in one place.

More about some of its fields:

- `choices`: The values a form offers to pick from, for a `select` widget. They are offered and not enforced: the annotation and the code say what is valid.

### FieldSpec.json_schema_extra {#FieldSpec-json_schema_extra}

```python
FieldSpec.json_schema_extra() -> dict[str, Any]
```

The field's extra JSON Schema keys for a form: `x-unit` and `x-widget`.

Source: [`boorulab/_registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/_registry.py)

## register_filter {#register_filter}

```python
register_filter(spec_cls: type[FilterSpec]) -> type[FilterSpec]
```

A decorator that registers a filter class. A filter needs nothing else to be
added.

For example:

```python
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
```

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## POST {#POST}

`"post"`: what a post filter and `Query` work on.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)

## POOL {#POOL}

`"pool"`: what a pool filter and `PoolQuery` work on.

Source: [`boorulab/registry.py`](https://github.com/bi-toru-to/boorulab/blob/main/boorulab/registry.py)
