"""The pipeline: ops composed, checked, and rendered into lines.

Two tiers, because the work divides that way and the costs differ by a hundredfold:

**Per tag** -- the ops on the *distinct* tags of a selection
(:meth:`TagPipeline.tag_table`). A selection of 90,000 posts has about 90,000 distinct
tags against 4.7 million post-tag pairs, so this tier runs once per tag rather than once
per occurrence, and even a Python callback here (``map_tag``) is cheap.

**Per post** -- assembling each post's list from the kept tags and the added ones, then
the per-post, per-entry and whole-line ops (:meth:`TagPipeline.render`).

Measured on the real export (91,158 safe images scoring 100 or more): the per-tag tier
takes 0.03 s, or 0.12 s with a Python ``map_tag`` called on all 92,631 distinct tags;
rendering every line takes 1.1 s. Rendering them all at once would hold about +470 MB,
so the writer (:mod:`boorulab.tag_writer`) renders in chunks.

Nothing here touches the disk: ``pipeline.lines(posts)`` is a preview a UI can show as
settings change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping, Sequence

import polars as pl
from pydantic import BaseModel, ConfigDict, field_validator

from ..errors import ConfigError
from ..schema import RATING_CATEGORY
from .opbase import _Context, _op_class
from .text_ops import _Spelling
from .ops import (
    Dedupe,
    Join,
    MapPost,
    Prepend,
    RatingTag,
    TagOp,
    categories,
    dedupe,
    escape,
    join,
    underscores_to_spaces,
)
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab
    from ..sites.base import Site
    from ..collect import PostSet


# ----------------------------------------------------------------- the pipeline


class TagPipeline(BaseModel):
    """The steps that turn a post's tags into its line of text, in order. A pipeline is
    never changed: adding or removing steps gives a new one.

    Add steps with ``TagPipeline.default().then(prefix("@", category="artist"))``,
    and remove them by name with ``.without("underscores_to_spaces")``. A pipeline
    whose steps are all plain data can be saved with :meth:`to_json` and read back.
    :meth:`steps` describes it for a UI.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    ops: tuple[Any, ...] = ()

    @field_validator("ops", mode="before")
    @classmethod
    def _ops(cls, value: Any) -> tuple:
        out = []
        for item in value or ():
            if isinstance(item, TagOp):
                out.append(item)
            elif isinstance(item, Mapping) and "op" in item:
                out.append(_op_class(item["op"]).model_validate(dict(item)))
            else:
                raise ConfigError(
                    msg("not a tag op: {item!r}", item=item), field_path=("ops",), input_value=item
                )
        return tuple(out)

    # -- presets ------------------------------------------------------------------

    @classmethod
    def default(cls) -> TagPipeline:
        """The recommended output.

        It keeps the site's content categories in the site's own order (on e621,
        artists first). Underscores become spaces tag by tag, so a separator is never
        rewritten. A tag that repeats is written once, and ``", "`` goes between
        tags.
        """
        return cls(
            ops=(
                categories(),
                underscores_to_spaces(),
                dedupe(),
                join(", "),
            )
        )

    @classmethod
    def prompt(cls, syntax: str = "comfyui") -> TagPipeline:
        """A post's tags as a text-to-image prompt.

        It is the default output without the tags that describe the file and not its
        subject (on e621 the ``meta`` and ``invalid`` categories: ``hi_res``,
        ``2024`` and the like). Every character the prompt syntax reads as syntax is
        escaped, so ``3d \\(artwork\\)`` stays a tag and does not become a weight.

        ``syntax`` is ``"comfyui"``, ``"a1111"``, ``"prompt_control"``, or the
        characters to escape. ``"comfyui"`` is also right for a folder that ComfyUI's
        Load Image-Text node reads, because that node parses tag files the same way.
        """
        return cls(
            ops=(
                categories(topical=True),
                underscores_to_spaces(),
                escape(syntax),
                dedupe(),
                join(", "),
            )
        )

    # -- composition --------------------------------------------------------------

    def then(self, *ops: TagOp) -> TagPipeline:
        """This pipeline with ``ops`` added. A ``join`` replaces the separator the
        pipeline has, and does not add a second one."""
        current = list(self.ops)
        for op in ops:
            if isinstance(op, Join):
                current = [o for o in current if not isinstance(o, Join)]
            current.append(op)
        return TagPipeline(ops=tuple(current))

    def without(self, *names: str) -> TagPipeline:
        """This pipeline without the steps named.

        ``names`` are the steps' names.
        """
        return TagPipeline(ops=tuple(o for o in self.ops if o.op not in names))

    @property
    def separator(self) -> str:
        """The text the pipeline puts between tags: its last ``join`` step's, or ``",
        "``."""
        joins = [o for o in self.ops if isinstance(o, Join)]
        return joins[-1].sep if joins else ", "

    def steps(self) -> list[dict[str, Any]]:
        """The pipeline as rows for a UI: each step's name, its tier, and whether it can
        be saved."""
        return [
            {"op": o.op, "tier": o.tier, "callback": o.callback, "describe": o.describe()}
            for o in self.ops
        ]

    def check(
        self, site: Site | None = None, *, field_path: tuple = (), key: str | None = "ops"
    ) -> TagPipeline:
        """Raise a ConfigError if ``site`` lacks a category or a rating that a step
        names.

        Making a pipeline checks only its shape, because a pipeline is plain data
        that can be saved for one site and loaded for another. This is the check
        against a site, and a run makes it before anything starts. The error's field
        path points at the step, as in ``("ops", 2, "category")``. ``key=None``
        leaves out ``"ops"``, for steps held in a field of their own. Templates are
        checked too, against the site's attributes.
        """
        from ..sites import site_of
        from ..template import Template

        site = site_of(site)
        for index, op in enumerate(self.ops):
            where = (*field_path, *((key,) if key else ()), index)
            op.check(site, where)
            for number, text in enumerate(getattr(op, "templates", ())):
                Template(text, field_path=(*where, "templates", number), path=False).check(
                    site=site
                )
        return self

    def to_json(self) -> str:
        """The pipeline as JSON text. A pipeline with a step that holds Python code
        cannot be saved: a ConfigError names the step."""
        code_only = [o.op for o in self.ops if o.callback]
        if code_only:
            raise ConfigError(
                msg(
                    "this pipeline contains Python code ({code_only}), which cannot be saved; keep those ops in a recipe, or replace them with declarative ones",
                    code_only=", ".join(code_only),
                ),
                field_path=("ops",),
                input_value=code_only,
            )
        import json

        return json.dumps({"ops": [o.model_dump(mode="json") for o in self.ops]})

    @classmethod
    def from_json(cls, text: str) -> TagPipeline:
        """The pipeline that :meth:`to_json` wrote as ``text``."""
        import json

        return cls(ops=json.loads(text)["ops"])

    # -- rendering ----------------------------------------------------------------

    def tag_table(self, tag_ids: pl.Series, vocab: TagVocab) -> pl.DataFrame:
        """The first tier: the steps that work tag by tag, applied to a set of distinct
        tag ids.

        An id past the end of the vocabulary is a rating tag that a rating step adds,
        named from the site.
        """
        ctx = _Context.of(vocab)
        ids = tag_ids.cast(pl.UInt32).unique().sort()
        size = len(vocab)
        real = ids.filter(ids < size)
        table = pl.DataFrame(
            {
                "tag": real,
                "name": vocab.names.gather(real),
                "category": vocab.categories.gather(real).cast(pl.Int16),
                "global_count": vocab.post_counts.gather(real).cast(pl.UInt32),
            }
        )
        added = ids.filter(ids >= size)
        if added.len():
            names = _rating_tag_names(ctx.site, size)
            table = pl.concat(
                [
                    table,
                    pl.DataFrame(
                        {
                            "tag": added,
                            "name": added.replace_strict(names, return_dtype=pl.String),
                            "category": pl.Series([RATING_CATEGORY] * added.len(), dtype=pl.Int16),
                            "global_count": pl.Series([0] * added.len(), dtype=pl.UInt32),
                        }
                    ),
                ]
            )
        table = table.with_columns(
            pl.lit(True).alias("keep"),
            pl.col("name").alias("text"),
            pl.lit(0, dtype=pl.Int16).alias("rank"),
        )
        category_names = ctx.site.category_names()
        for op in self.ops:
            if op.tier in ("tag", "source"):
                table = table.with_columns(
                    pl.col("category")
                    .replace_strict(category_names, default="?", return_dtype=pl.String)
                    .alias("category_name")
                )
                table = op.tags(table, ctx)
        return table.with_columns(
            pl.col("keep") & pl.col("text").is_not_null() & (pl.col("text") != "")
        )

    def render(
        self,
        frame: pl.DataFrame,
        table: pl.DataFrame,
        vocab: TagVocab,
        *,
        extra: Mapping[str, Any] | None = None,
        offset: int = 0,
        total: int | None = None,
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        """The second tier, for one chunk of posts: ``(id, line)`` for every post, and
        the entries.

        The entries frame ``(id, text, category)`` is what the lines are made of,
        before any step that changes a whole line. Tag counts taken from it therefore
        agree with the files.

        ``frame`` holds the chunk's posts, and ``table`` is what :meth:`tag_table`
        gave. ``extra`` adds attributes that a template can use. ``offset`` and
        ``total`` say where the chunk is in the whole selection, for a template that
        reads a post's place in it.
        """
        ctx = _Context.of(vocab)
        pairs = _pairs_with_sources(frame, self.ops, vocab)
        kept = table.filter(pl.col("keep")).select("tag", "text", "category", "rank")
        body = (
            pairs.join(kept, on="tag", how="inner")
            .sort(["id", "rank", "position"])
            .select(
                "id",
                pl.lit(1, dtype=pl.UInt8).alias("slot"),
                pl.int_range(pl.len(), dtype=pl.UInt32).over("id").alias("order"),
                "text",
                "category",
                pl.col("tag").cast(pl.UInt32),  # which tag it is, for a post op to look up
            )
        )

        # How the tags are spelled, whatever their category: so is a name in an added tag.
        spelling = [op for op in self.ops if isinstance(op, _Spelling) and op.category is None]
        added = []
        written = 0  # by the steps before: numbered on, so no two entries tie
        for op in self.ops:
            if isinstance(op, Prepend):
                added += _render_added(
                    op, frame, vocab, extra, offset, total, first=written, spelling=spelling
                )
                written += len(op.templates)
        if added:
            extra_rows = pl.concat(added)
            body = body.join(extra_rows.select("id", "text"), on=["id", "text"], how="anti")
            elements = pl.concat([body, extra_rows])
        else:
            elements = body
        elements = elements.sort(["id", "slot", "order"])

        for op in self.ops:
            if op.tier != "post" or isinstance(op, Prepend):
                continue
            if isinstance(op, MapPost):
                elements = _apply_map_post(op, elements, frame)
            else:
                elements = op.post(elements, ctx)

        each = [op for op in self.ops if op.tier == "each"]
        if each:
            text = pl.col("text")
            for op in each:
                elements = elements.with_columns(op.each(text).alias("text"))
            elements = elements.filter(pl.col("text").is_not_null() & (pl.col("text") != ""))
            for op in self.ops:  # two entries may read the same only now
                if isinstance(op, Dedupe):
                    elements = op.post(elements, ctx)

        sep = self.separator
        lines = elements.group_by("id", maintain_order=True).agg(
            pl.col("text").str.join(sep).alias("line")
        )
        lines = (
            frame.select(pl.col("id").cast(pl.UInt32))
            .join(lines, on="id", how="left", maintain_order="left")
            .with_columns(pl.col("line").fill_null(""))
        )
        line_ops = [op for op in self.ops if op.tier == "line"]
        if line_ops:
            text = pl.col("line")
            for op in line_ops:
                lines = lines.with_columns(op.line(text).alias("line"))
        return lines, elements.select("id", "text", "category")

    def lines(
        self,
        posts: pl.DataFrame | PostSet,
        vocab: TagVocab | None = None,
        *,
        extra: Mapping[str, Any] | None = None,
    ) -> pl.DataFrame:
        """``(id, line)`` for a small selection, all at once. Use the tag file writer
        for a large one.

        ``vocab`` is taken from a PostSet's workspace when not given, and ``extra``
        adds attributes that a template can use.

        Without a vocabulary it raises a ConfigError.
        """
        frame = posts.df if hasattr(posts, "df") else posts
        vocab = vocab or getattr(getattr(posts, "workspace", None), "vocab", None)
        if vocab is None:
            raise ConfigError(msg("rendering tags needs the tag vocabulary"), field_path=())
        table = self.tag_table(distinct_tags(frame, self.ops, vocab), vocab)
        return self.render(frame, table, vocab, extra=extra)[0]


def _rating_tag_names(site: Site, size: int) -> dict[int, str]:
    """Tag id -> name for the rating tags: one id per rating, past the vocabulary.

    Not looked up in the vocabulary, which may hold a real tag spelled like a rating;
    ids of their own make the tag the site's word whatever the vocabulary says, and
    leave a real tag
    of the same name what it is.
    """
    return {size + i: rating.name for i, rating in enumerate(site.ratings)}


def _rating_ids(ops: tuple, vocab: TagVocab) -> dict[str, int]:
    """Rating code -> tag id, for every rating a RatingTag op in the pipeline adds."""
    from ..sites import site_of

    site = site_of(vocab)
    ids = {r.code: len(vocab) + i for i, r in enumerate(site.ratings)}
    out = {}
    for op in ops:
        if isinstance(op, RatingTag):
            for code in op.selected(site):
                out[code] = ids[code]
    return out


def distinct_tags(frame: pl.DataFrame, ops: tuple, vocab: TagVocab) -> pl.Series:
    """Every tag id the selection uses, plus any a source op will add.

    Streamed, so a whole-site selection does not materialise its ~235 million pairs.
    """
    used = (
        frame.lazy()
        .select(pl.col("tags").explode(empty_as_null=False).drop_nulls().alias("tag"))
        .unique()
        .collect(engine="streaming")["tag"]
    )
    extra = list(_rating_ids(ops, vocab).values())
    if extra:
        used = pl.concat([used, pl.Series("tag", extra, dtype=used.dtype)]).unique()
    return used


def _pairs_with_sources(frame: pl.DataFrame, ops: tuple, vocab: TagVocab) -> pl.DataFrame:
    from .. import tagframe

    pairs = (
        tagframe.pairs(
            frame.select(pl.col("id").cast(pl.UInt32), "tags"), keep=("id",), position=True
        )
        .drop_nulls("tag")
        .with_columns(pl.col("position").cast(pl.Int32))
        .collect()
    )
    rating_ids = _rating_ids(ops, vocab)
    if rating_ids and "rating" in frame.columns:
        injected = frame.select(
            pl.col("id").cast(pl.UInt32),
            pl.col("rating")
            .replace_strict(rating_ids, default=None, return_dtype=pl.UInt32)
            .alias("tag"),
            pl.lit(-1, dtype=pl.Int32).alias("position"),
        ).drop_nulls("tag")
        pairs = pl.concat([injected, pairs.select(injected.columns)])
    return pairs


def _render_added(
    op: Prepend,
    frame: pl.DataFrame,
    vocab: TagVocab,
    extra: Mapping[str, Any] | None,
    offset: int,
    total: int | None,
    *,
    first: int = 0,
    spelling: Sequence[_Spelling] = (),
) -> list[pl.DataFrame]:
    """One frame a template of ``op``, its place in the line counted from ``first``,
    the tags named in it spelled by ``spelling``."""
    from ..template import Template

    def spelled(names: pl.Expr) -> pl.Expr:
        for step in spelling:
            names = step.spelled(names)
        return names

    parts = []
    for i, text in enumerate(op.templates, start=first):
        template = Template(text, field_path=("templates",), path=False)
        if template.names:
            values = template.render_text(
                frame, vocab=vocab, extra=extra, offset=offset, total=total, tag_text=spelled
            )
        else:
            # A literal: no attribute lookup, no per-row work. Escaped braces arrive as
            # several literal pieces ("{{x}}" parses to "{" and "x}"), hence the join.
            literal = "".join(p for p in template.components[0] if isinstance(p, str))
            values = pl.Series("text", [literal], dtype=pl.String).new_from_index(0, frame.height)
        parts.append(
            pl.DataFrame(
                {
                    "id": frame["id"].cast(pl.UInt32),
                    "slot": pl.Series([op.slot], dtype=pl.UInt8).new_from_index(0, frame.height),
                    "order": pl.Series([i], dtype=pl.UInt32).new_from_index(0, frame.height),
                    "text": values,
                    "category": pl.Series([None], dtype=pl.Int16).new_from_index(0, frame.height),
                    "tag": pl.Series([None], dtype=pl.UInt32).new_from_index(0, frame.height),
                }
            ).filter(pl.col("text").is_not_null() & (pl.col("text") != ""))
        )
    return parts


def _apply_map_post(op: MapPost, elements: pl.DataFrame, frame: pl.DataFrame) -> pl.DataFrame:
    lists = elements.group_by("id", maintain_order=True).agg(pl.col("text"))
    rows = (
        frame.select([c for c in frame.columns if c != "tags"])
        .with_columns(pl.col("id").cast(pl.UInt32))
        .join(lists, on="id", how="left", maintain_order="left")
    )

    out_ids, out_text = [], []
    for row in rows.iter_rows(named=True):
        tags = row.pop("text") or []
        result = op.fn(list(tags), row)
        if result is None:
            result = tags
        elif isinstance(result, str):
            result = [result]
        out_ids += [row["id"]] * len(result)
        out_text += [str(t) for t in result]

    new = pl.DataFrame(
        {"id": out_ids, "text": out_text}, schema={"id": pl.UInt32, "text": pl.String}
    )
    known = elements.unique(subset=["id", "text"], keep="first").select(
        "id", "text", "category", "slot", "tag"
    )
    return new.join(known, on=["id", "text"], how="left", maintain_order="left").select(
        "id",
        pl.col("slot").fill_null(1),
        pl.int_range(pl.len(), dtype=pl.UInt32).over("id").alias("order"),
        "text",
        "category",
        "tag",
    )


__all__ = [
    "TagPipeline",
]
