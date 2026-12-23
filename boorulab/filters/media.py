"""Categorical filters: rating, file extension, media type, moderation flags.

Nothing here is hardcoded to one site. Ratings are the workspace site's -- its codes,
or its names in any case (``explicit`` or ``e`` on e621) -- and a rating the site does
not have is an error naming the ones it does, rather than an empty result.
Extensions are whatever the export holds: a format a site adds is absorbed with no
code change.
"""

from __future__ import annotations

from typing import Any, Sequence

import polars as pl

from ..registry import POST, FieldSpec, FilterContext, FilterSpec, register_filter
from ..i18n import msg


@register_filter
class Ratings(FilterSpec):
    """Ratings: which content ratings to keep, by the site's names or codes: on e621 'safe',
    'questionable' and 'explicit', or 's', 'q' and 'e'."""

    monotone = "superset"
    entity = POST
    name = "ratings"
    column = "rating"
    cost = 15
    field = FieldSpec(
        annotation=frozenset,
        label="Ratings",
        help="Which content ratings to keep, by the site's names or codes: on e621 "
        "'safe', 'questionable' and 'explicit', or 's', 'q' and 'e'.",
        widget="multiselect",
    )

    def expr(self, value: Sequence[str], ctx: FilterContext) -> pl.Expr:
        return pl.col("rating").cast(pl.String).is_in(rating_codes(value, ctx))

    def describe(self, value: Any) -> str:
        return msg("rating in {value}", value=sorted(value))


def rating_codes(
    value: Sequence[str], ctx: FilterContext, field_path: tuple = ("ratings",)
) -> list[str]:
    """The site's codes for ratings given by code or by name, or a ConfigError."""
    from ..sites import site_of

    site = site_of(ctx.site)
    return sorted({site.rating_code(v, field_path=field_path) for v in value})


@register_filter
class Extensions(FilterSpec):
    """File types: file extensions to keep, e.g. {'png', 'jpg'}. Validated against the extensions
    your export actually contains."""

    monotone = "superset"
    entity = POST
    name = "extensions"
    column = "file_ext"
    cost = 16
    field = FieldSpec(
        annotation=frozenset,
        label="File types",
        help="File extensions to keep, e.g. {'png', 'jpg'}. Validated against the "
        "extensions your export actually contains.",
        widget="multiselect",
    )

    def expr(self, value: Sequence[str], ctx: FilterContext) -> pl.Expr:
        wanted = sorted({str(v).lower().lstrip(".") for v in value})
        return pl.col("file_ext").cast(pl.String).is_in(wanted)

    def describe(self, value: Any) -> str:
        return msg("file_ext in {value}", value=sorted(value))


@register_filter
class ExcludeExtensions(FilterSpec):
    """File extensions to drop, as opposed to the ones to keep.

    Not the mirror of :class:`Extensions` -- the two differ in what happens when the
    site adds a format, and the extension domain is genuinely open: e621's export
    gained ``mp4`` and ``webp`` over the years. Naming what you want
    silently drops a newly-added format; naming what you do not want silently admits
    it. Both are legitimate, and neither substitutes for the other.
    """

    monotone = "subset"
    entity = POST
    name = "exclude_extensions"
    column = "file_ext"
    cost = 16
    field = FieldSpec(
        annotation=frozenset,
        label="Excluded file types",
        help="Extensions to drop, e.g. {'swf'}. Anything not named is kept, including "
        "formats the export gains later.",
        widget="multiselect",
    )

    def expr(self, value: Sequence[str], ctx: FilterContext) -> pl.Expr:
        unwanted = sorted({str(v).lower().lstrip(".") for v in value})
        return ~pl.col("file_ext").cast(pl.String).is_in(unwanted)

    def describe(self, value: Any) -> str:
        return msg("file_ext not in {value}", value=sorted(value))


@register_filter
class HasSource(FilterSpec):
    """Whether the post records where it came from.

    Load-bearing rather than cosmetic: a post with no source URL cannot be recovered
    when the CDN loses it. That has happened -- post 6404607 is gone from the
    CDN and survived only because one of its sources was a direct file link.
    """

    entity = POST
    name = "has_source"
    column = "source"
    cost = 27
    honours_missing = False
    field = FieldSpec(
        annotation=bool,
        default=None,
        label="Has a source",
        help="True keeps only posts that record an origin URL, and False keeps only those that do not.",
        widget="toggle",
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        has_any = pl.col("source").list.len().fill_null(0) > 0
        return has_any if value else ~has_any

    def describe(self, value: Any) -> str:
        return msg("has a source") if value else msg("has no source")


@register_filter
class Media(FilterSpec):
    """Coarse media class, derived at ingest from the file extension.

    Coarser than ``extensions`` on purpose: a query saying "video" keeps working when
    a new video container appears in the export.
    """

    monotone = "superset"

    entity = POST
    name = "media"
    column = "media_type"
    cost = 17
    field = FieldSpec(
        annotation=frozenset,
        label="Media types",
        help="image, animation, video, flash, or other.",
        widget="multiselect",
    )

    def expr(self, value: Sequence[str], ctx: FilterContext) -> pl.Expr:
        return pl.col("media_type").cast(pl.String).is_in(sorted({str(v) for v in value}))

    def describe(self, value: Any) -> str:
        return msg("media_type in {value}", value=sorted(value))


@register_filter
class AllowEstimatedDates(FilterSpec):
    """Whether posts whose blank ``created_at`` was interpolated are acceptable.

    Defaults to True: the estimate is derived from the ids of the posts either side,
    which is good enough for almost every purpose. Set False when an exact upload date
    actually matters.
    """

    entity = POST
    name = "allow_estimated_dates"
    column = "created_at_estimated"
    cost = 52
    honours_missing = False
    field = FieldSpec(
        annotation=bool,
        default=None,
        label="Allow estimated dates",
        help="Posts with a blank date get one interpolated from neighbouring ids. "
        "Set False to exclude them.",
        widget="toggle",
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        if value:
            return pl.lit(True)
        return ~pl.col("created_at_estimated").fill_null(False)

    def describe(self, value: Any) -> str:
        return msg("estimated dates allowed") if value else msg("estimated dates excluded")


@register_filter
class ExcludePending(FilterSpec):
    """Exclude pending: drop posts still awaiting approval."""

    entity = POST
    name = "exclude_pending"
    column = "is_pending"
    cost = 18
    honours_missing = False
    field = FieldSpec(
        annotation=bool,
        label="Exclude pending",
        help="Drop posts still awaiting approval.",
        widget="toggle",
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        if not value:
            return pl.lit(True)
        # A null flag means "not known to be pending", so it stays.
        return ~pl.col("is_pending").fill_null(False)


@register_filter
class ExcludeFlagged(FilterSpec):
    """Exclude flagged: drop posts flagged for moderation."""

    entity = POST
    name = "exclude_flagged"
    column = "is_flagged"
    cost = 19
    honours_missing = False
    field = FieldSpec(
        annotation=bool,
        label="Exclude flagged",
        help="Drop posts flagged for moderation.",
        widget="toggle",
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        if not value:
            return pl.lit(True)
        return ~pl.col("is_flagged").fill_null(False)


@register_filter
class HasParent(FilterSpec):
    """Has a parent post: True keeps only child posts, and False keeps only posts with no parent."""

    entity = POST
    name = "has_parent"
    column = "parent_id"
    cost = 26
    honours_missing = False
    field = FieldSpec(
        annotation=bool,
        label="Has a parent post",
        help="True keeps only child posts, and False keeps only posts with no parent.",
        widget="toggle",
    )

    def expr(self, value: bool, ctx: FilterContext) -> pl.Expr:
        return pl.col("parent_id").is_not_null() if value else pl.col("parent_id").is_null()
