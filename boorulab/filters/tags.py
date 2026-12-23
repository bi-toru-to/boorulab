"""Tag filters, expressed as integer set membership rather than regex.

Matching tags with a regex over one long space-joined string --
``str.contains(r'(^|\\s)tag($|\\s)')`` -- is slow, and breaks on tags containing regex
metacharacters: the sample export has ``16:9`` and ``3d_(artwork)``.

Here ``tags`` is a ``List[UInt32]`` of dense local tag ids, so a tag test is exact
list membership. Wildcards are expanded once against the vocabulary into a concrete
id list and then tested with a set intersection, so no per-row pattern matching
happens at all.

Query syntax:
  "a, b"      -> a AND b
  "a | b"     -> a OR b
  "a, b | c"  -> (a AND b) OR c
  "art*"      -> any tag starting with "art"
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence, TYPE_CHECKING

import polars as pl

from ..errors import UnknownTagError
from ..registry import POST, FieldSpec, FilterContext, FilterSpec, register_filter
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db.tags import TagVocab


#: Whitespace a query may leave around a tag term. Deliberately not the default
#: str.strip() set, which also removes U+3000 -- a character that is part of 76
#: real tag names rather than padding around them. Built from ordinals so that no
#: escape sequence appears here to be mangled in transit.
QUERY_PADDING = " " + chr(9) + chr(13) + chr(10)


def parse_tag_groups(text: str) -> tuple[tuple[str, ...], ...]:
    """Split a query string into OR-ed groups of AND-ed tags."""
    groups: list[tuple[str, ...]] = []
    for chunk in str(text).split("|"):
        # Strip only the ASCII whitespace the query syntax puts around terms.
        # A bare str.strip() also removes U+3000, which is *part of* 76 real tag
        # names -- the same trap that made the vocabulary build collapse 'blush'
        # and its U+3000-suffixed twin into a single Enum category.
        tags = tuple(
            t.strip(QUERY_PADDING).lower() for t in chunk.split(",") if t.strip(QUERY_PADDING)
        )
        if tags:
            groups.append(tags)
    return tuple(groups)


def unknown_tag(term: str, vocab: TagVocab, field: str) -> UnknownTagError:
    """The error for a term that matches nothing, naming the closest real tags."""
    close = [] if "*" in term or "?" in term else vocab.suggest(term, 3)
    text = (
        msg(
            "tag {term!r} matches nothing in the tag vocabulary; did you mean {tags}?",
            term=term,
            tags=", ".join(repr(c["name"]) for c in close),
        )
        if close
        else msg("tag {term!r} matches nothing in the tag vocabulary", term=term)
    )
    return UnknownTagError(text, field_path=(field,), input_value=term)


def _group_expr(tags: Sequence[str], vocab: TagVocab, *, field: str) -> pl.Expr:
    """AND together the tags of one group, expanding any wildcards."""
    expr: pl.Expr | None = None
    for tag in tags:
        ids = vocab.resolve(tag)
        if not ids:
            raise unknown_tag(tag, vocab, field)
        if len(ids) == 1:
            term = pl.col("tags").list.contains(ids[0])
        else:
            # A wildcard: keep the post if it carries any tag the pattern expanded to.
            term = pl.col("tags").list.set_intersection(list(ids)).list.len() > 0
        expr = term if expr is None else (expr & term)
    assert expr is not None  # noqa: S101 -- parse_tag_groups never yields an empty group
    return expr


def _any_group_expr(text: str, vocab: TagVocab, *, field: str) -> pl.Expr | None:
    groups = parse_tag_groups(text)
    if not groups:
        return None
    expr: pl.Expr | None = None
    for tags in groups:
        sub = _group_expr(tags, vocab, field=field)
        expr = sub if expr is None else (expr | sub)
    return expr


# ----------------------------------------------------- required versus excluded tags


@dataclass(frozen=True)
class TagConflict:
    """An exclusion group that would remove every post a require branch selects.

    ``implied_by`` pairs each excluded term with the required term that implies it, so
    a message can say exactly why -- which matters once wildcards are involved, where
    the connection is not visible from the strings alone.
    """

    exclude_index: int
    require_index: int
    exclude_group: tuple[str, ...]
    require_group: tuple[str, ...]
    implied_by: tuple[tuple[str, str], ...]

    @property
    def message(self) -> str:
        excluded = ", ".join(self.exclude_group)
        required = ", ".join(self.require_group)
        return (
            f"exclude {excluded!r} would remove every post required by "
            f"{required!r}; require wins, so that exclusion is not applied to posts "
            f"matching {required!r}"
        )


def find_conflicts(require: str | None, exclude: str | None, vocab: TagVocab) -> list[TagConflict]:
    """Every (exclusion group, require branch) pair where the exclusion annihilates.

    An exclusion group annihilates a branch when every post the branch selects must
    also match the exclusion. That holds when each excluded term is *implied* by some
    required term: the required term's resolved tag ids are a subset of the excluded
    term's. For literal tags that is a subset test -- the excluded group's tags are a
    subset of the branch's -- and resolving through the vocabulary extends it to
    wildcards, so ``require="artist_alpha"`` with ``exclude="artist_*"`` is caught,
    which comparing the strings would miss.

    Sufficient rather than necessary, deliberately: it never reports a conflict that
    is not one. Two tags that merely always co-occur in the data are not a conflict in
    the query's meaning, and treating them as one would make results depend on the
    current export's contents.
    """
    if not require or not exclude or vocab is None:
        return []
    required = parse_tag_groups(require)
    excluded = parse_tag_groups(exclude)
    if not required or not excluded:
        return []

    resolved: dict[str, frozenset[int]] = {}

    def ids(term: str) -> frozenset[int]:
        if term not in resolved:
            resolved[term] = frozenset(vocab.resolve(term))
        return resolved[term]

    conflicts: list[TagConflict] = []
    for i, e_group in enumerate(excluded):
        for j, r_group in enumerate(required):
            implied_by: list[tuple[str, str]] = []
            for e_term in e_group:
                e_ids = ids(e_term)
                witness = next((r for r in r_group if ids(r) and ids(r) <= e_ids), None)
                if witness is None:
                    break
                implied_by.append((e_term, witness))
            else:
                conflicts.append(TagConflict(i, j, e_group, r_group, tuple(implied_by)))
    return conflicts


@register_filter
class MinTags(FilterSpec):
    """How many tags a post carries at all.

    An under-tagged post says little about itself -- its tag file describes almost
    nothing -- and this is the way to drop one. Cheap
    despite reading the largest column: ``list.len()`` is offset arithmetic, not a
    per-row scan of the tag ids themselves.
    """

    monotone = "min"
    entity = POST
    name = "min_tags"
    column = "tags"
    cost = 190
    honours_missing = False
    field = FieldSpec(
        annotation=int,
        ge=0,
        label="Minimum tag count",
        help="Skip thinly-tagged posts. The export averages about 40 tags per post.",
        widget="number",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("tags").list.len() >= value

    def describe(self, value: Any) -> str:
        return msg("at least {value} tags", value=value)


@register_filter
class MaxTags(FilterSpec):
    """Maximum tag count: skip tag-spammed posts, where the tag list has stopped being descriptive."""

    monotone = "max"
    entity = POST
    name = "max_tags"
    column = "tags"
    cost = 191
    honours_missing = False
    field = FieldSpec(
        annotation=int,
        ge=0,
        label="Maximum tag count",
        help="Skip tag-spammed posts, where the tag list has stopped being descriptive.",
        widget="number",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("tags").list.len() <= value

    def describe(self, value: Any) -> str:
        return msg("at most {value} tags", value=value)


@register_filter
class RequireTags(FilterSpec):
    """Required tags: comma-separated tags are ANDed, '|' separates alternatives, '*' is a wildcard.
    Example: 'cat, solo | dog, solo'."""

    entity = POST
    name = "require"
    column = "tags"
    cost = 200
    honours_missing = False
    field = FieldSpec(
        annotation=str,
        label="Required tags",
        help="Comma-separated tags are ANDed, '|' separates alternatives, '*' is a "
        "wildcard. Example: 'cat, solo | dog, solo'.",
        widget="tags",
    )

    def expr(self, value: str, ctx: FilterContext) -> pl.Expr:
        found = _any_group_expr(value, ctx.vocab, field=self.name)
        return pl.lit(True) if found is None else found

    def describe(self, value: Any) -> str:
        return msg("tags require {value!r}", value=value)


@register_filter
class ExcludeTags(FilterSpec):
    """Tags to drop -- except where that would contradict what ``require`` asked for.

    An exclusion that removes every post a require branch selects cannot be what the
    query meant: the branch is intentional, and the exclusion is usually a standing
    blacklist. So ``require`` wins, **per branch**. The exclusion is lifted for exactly
    the posts matching a branch it annihilates, and applied everywhere else::

        result = R1 | ... | Rm   &   ~OR_i( E_i & ~OR{ R_j : E_i annihilates R_j } )

    Measured on the real export (safe, score >= 100), ``require="domestic_cat, solo |
    domestic_dog"`` with ``exclude="domestic_cat"`` was 7,998 before -- the cat branch
    silently emptied. It is now 12,206: every solo cat the first branch asked for, and
    dogs without cats from the second. Dropping the exclusion globally instead would give
    13,513, readmitting 1,307 dogs photographed with a cat that no branch asked for.

    The conflict is also reported, through ``Workspace.diagnose`` and a
    ``TagConflictWarning`` -- resolving it quietly would change the meaning of a query
    without saying so.
    """

    entity = POST
    name = "exclude"
    column = "tags"
    cost = 210
    honours_missing = False
    depends_on = ("require",)
    field = FieldSpec(
        annotation=str,
        label="Excluded tags",
        help="Same syntax as required tags. A post matching any group is dropped, "
        "unless that would empty a required branch. Then the requirement wins for "
        "that branch, and a warning is raised.",
        widget="tags",
    )

    def expr(self, value: str, ctx: FilterContext) -> pl.Expr:
        excluded = parse_tag_groups(value)
        if not excluded:
            return pl.lit(True)
        require = ctx.values.get("require") if ctx.values else None
        required = parse_tag_groups(require) if require else ()

        lifted: dict[int, list[int]] = {}
        for conflict in find_conflicts(require, value, ctx.vocab):
            lifted.setdefault(conflict.exclude_index, []).append(conflict.require_index)

        removed: pl.Expr | None = None
        for i, group in enumerate(excluded):
            term = _group_expr(group, ctx.vocab, field=self.name)
            if i in lifted:
                protected: pl.Expr | None = None
                for j in lifted[i]:
                    branch = _group_expr(required[j], ctx.vocab, field="require")
                    protected = branch if protected is None else (protected | branch)
                if protected is not None:
                    term = term & ~protected
            removed = term if removed is None else (removed | term)
        return ~removed if removed is not None else pl.lit(True)

    def describe(self, value: Any) -> str:
        return msg("tags exclude {value!r}", value=value)
