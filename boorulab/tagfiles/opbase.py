"""What a tag-file op is: the base class, the registry an op is added to, and the
context ops share while a post's tags are turned into a line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Iterable, Mapping, Sequence
import polars as pl
from pydantic import BaseModel, ConfigDict, Field
from .._registry import Registry
from ..field_titles import written_title
from ..i18n import msg, translate

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab
    from ..sites.base import Site


#: In ``rating_tag``, every rating the site has.
ALL_RATINGS = "*"

#: The category setting ops share: one of the site's category names, several, or
#: none for every tag. A form offers the site's categories for it; an extension's
#: op can use it too.
Category = Annotated[
    tuple[str, ...] | str | None,
    Field(
        description="Only the tags of these categories, by the site's names. None means every tag.",
        json_schema_extra={"x-choices-from": "site.tag_categories"},
    ),
]


class TagOp(BaseModel):
    """One step of a pipeline.

    ``tier`` decides when it runs: ``"tag"`` ops transform the table of distinct tags;
    ``"source"`` ops add tags to posts; ``"post"`` ops transform each post's list --
    ``(id, slot, order, text, category, tag)``, ``tag`` the entry's tag id in the
    vocabulary, null for an entry an op added;
    ``"each"`` ops transform every entry of the final list, added ones included;
    ``"join"`` sets the separator; ``"line"`` ops transform the joined line.

    Declarative ops are plain data, so a pipeline of them saves to JSON and renders as a
    form. Callback ops hold Python code; they work everywhere except in a saved profile,
    and :meth:`TagPipeline.to_json` refuses them by name rather than dropping them.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
        field_title_generator=written_title,
    )

    op: str
    tier: ClassVar[str] = "tag"
    callback: ClassVar[bool] = False
    #: Says what a tag *is* -- its name, its category -- so, as one of
    #: :class:`~boorulab.options.TagFileOptions`' steps, it runs before the form's own
    #: choices (the categories kept, the text before them), which then apply to it.
    first: ClassVar[bool] = False
    #: What the app calls the step: a few words, translated like any label. Without
    #: one, its name with spaces for underscores.
    label: ClassVar[str] = ""

    def describe(self) -> str:
        fields = {
            k: v for k, v in self.model_dump(exclude={"op"}).items() if v not in ((), {}, None, "")
        }
        args = ", ".join(f"{k}={v!r}" for k, v in fields.items())
        return f"{self.op}({args})"

    def check(self, site: Site, field_path: tuple = ()) -> None:
        """Raise a ConfigError if ``site`` lacks a name this op uses.

        The base checks a ``category`` field, which several ops share; an op holding
        other site words overrides this.
        """
        category = getattr(self, "category", None)
        if category is not None and "category" in type(self).model_fields:
            _category_codes(site, _cats(category) or (), (*field_path, "category"))

    # Hooks; each tier implements the one it needs.
    def tags(self, table: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return table

    def post(self, elements: pl.DataFrame, ctx: _Context) -> pl.DataFrame:
        return elements

    def each(self, text: pl.Expr) -> pl.Expr:
        return text

    def line(self, text: pl.Expr) -> pl.Expr:
        return text


OPS: Registry[_Named] = Registry("tag op")


def register_op(cls: type[TagOp]) -> type[TagOp]:
    """Make an op available to pipelines loaded from JSON, by its ``op`` name."""
    name = cls.model_fields["op"].default
    OPS.add(_Named(name, cls))
    return cls


@dataclass(frozen=True)
class _Named:
    name: str
    cls: type[TagOp]


def _op_class(name: str) -> type[TagOp]:
    return OPS.lookup(name).cls


def left_empty(op: type[TagOp], error: Mapping[str, Any]) -> str | None:
    """What to do about a step refused for a setting left empty that cannot be, as a new
    step's first is until it is typed, by the names a form shows; None where that is not
    why."""
    short = error["type"] in ("string_too_short", "too_short") and error["ctx"]["min_length"] == 1
    if not error.get("loc") or not (short or error["type"] == "missing"):
        return None
    name = str(error["loc"][0])
    field = op.model_fields.get(name)
    return msg(
        '{step}: fill in "{setting}"',
        step=translate(op_label(op)),
        setting=translate((field and field.title) or written_title(name)),
    )


def op_label(op: type[TagOp]) -> str:
    """What the app calls a step, in English: its label, else its name as words."""
    return op.label or str(op.model_fields["op"].default).replace("_", " ").capitalize()


def _plain(doc: str | None) -> str:
    """A docstring's first paragraph as plain text: ``code`` and :class:`X` roles
    lose their marks."""
    text = " ".join((doc or "").strip().split("\n\n")[0].split())
    text = re.sub(r":\w+:`~?([^`]+)`", lambda m: m.group(1).split(".")[-1], text)
    return text.replace("``", "")


def tag_op_rows() -> list[dict[str, Any]]:
    """The ops a saved pipeline can hold -- every registered one but those holding
    code -- for a form's "add a step": name, tier, help, and the JSON Schema of its
    settings. An extension's op is listed as soon as it is registered."""
    rows = []
    for named in OPS:
        if named.cls.callback:
            continue
        schema = named.cls.model_json_schema()
        schema.get("properties", {}).pop("op", None)
        for key in ("title", "description"):  # the help says it, once
            schema.pop(key, None)
        schema["required"] = [r for r in schema.get("required", ()) if r != "op"]
        rows.append(
            {
                "name": named.name,
                "label": op_label(named.cls),
                "tier": named.cls.tier,
                "help": _plain(named.cls.__doc__),
                "schema": schema,
            }
        )
    return rows


def _category_codes(
    site: Site, names: Iterable[str], field_path: tuple[str | int, ...] = ("categories",)
) -> list[int]:
    """The site's codes for category names, or a ConfigError naming the bad one."""
    return [site.category_code(name, field_path=field_path) for name in names]


def _as_named(name: str) -> list[str]:
    """A tag's name as given and as a site spells it: a tag file shows ``red_car`` as
    "red car", and that is how people type it back. No site has a space in a name."""
    spelled = name.strip(" ").replace(" ", "_")
    return list(dict.fromkeys((name, spelled, spelled.lower())))


def tag_matches(names: Sequence[str], *, wildcards: bool = True) -> pl.Expr:
    """Whether a tag is one of ``names``, as an expression over an op's tag table:
    for an op that takes names. A name is the site's (``red_car``) or as a tag file
    shows it (``Red car``), and ``*`` in one matches any run of characters."""
    spelled = [s for n in names for s in _as_named(n)]
    if not wildcards:
        return pl.col("name").is_in(spelled)
    exact = [n for n in spelled if "*" not in n]
    patterns = [n for n in spelled if "*" in n]
    expr = pl.col("name").is_in(exact) if exact else pl.lit(False)
    if patterns:
        regex = "|".join("^" + re.escape(p).replace(r"\*", ".*") + "$" for p in patterns)
        expr = expr | pl.col("name").str.contains(regex)
    return expr


def _in_category(category: str | Sequence[str] | None, ctx: _Context) -> pl.Expr:
    if category is None:
        return pl.lit(True)
    names = [category] if isinstance(category, str) else list(category)
    return pl.col("category").is_in(_category_codes(ctx.site, names, ("category",)))


def _retext(
    table: pl.DataFrame, text: pl.Expr, category: str | tuple | None, ctx: _Context
) -> pl.DataFrame:
    return table.with_columns(
        pl.when(_in_category(category, ctx)).then(text).otherwise(pl.col("text")).alias("text")
    )


def _cats(category: str | Sequence[str] | None) -> tuple | None:
    if category is None or isinstance(category, tuple):
        return category
    return (category,) if isinstance(category, str) else tuple(category)


@dataclass(frozen=True)
class _Context:
    vocab: Any = None
    #: The site whose category and rating names the ops use.
    site: Any = None
    #: The database's extra tables (:class:`~boorulab.db.extra.ExtraTables`): what an
    #: op reads beyond the tags -- ``ctx.tables.get("tag_implications")``. None for a
    #: vocabulary not loaded from a database.
    tables: Any = None

    @classmethod
    def of(cls, vocab: TagVocab) -> _Context:
        from ..sites import site_of

        return cls(vocab=vocab, site=site_of(vocab), tables=getattr(vocab, "tables", None))
