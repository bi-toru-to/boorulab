"""Scalar threshold filters over post columns.

Every one of these is a four-line registration. The shared null-policy wrapper in
``registry.apply_missing_policy`` and the media scoping in ``apply_media_scope`` are
applied by the engine, so a spec's ``expr`` only states the comparison itself.

Costs are ordered cheap-and-selective first. ``score`` leads because the posts
parquet is written sorted by score with row-group statistics, so a ``min_score``
predicate is pushed into the scan and skips most of the file without decoding it.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import polars as pl

from ..registry import POST, FieldSpec, FilterContext, FilterSpec, register_filter
from ..errors import ConfigError
from ..i18n import msg


@register_filter
class MinScore(FilterSpec):
    """Minimum score: skip posts scoring below this. Scores can be negative."""

    monotone = "min"
    entity = POST
    name = "min_score"
    column = "score"
    cost = 10
    field = FieldSpec(
        annotation=int,
        label="Minimum score",
        help="Skip posts scoring below this. Scores can be negative.",
        widget="number",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("score") >= value


@register_filter
class MaxScore(FilterSpec):
    """Maximum score: skip posts scoring above this. With a minimum, this makes a band."""

    monotone = "max"
    entity = POST
    name = "max_score"
    column = "score"
    cost = 11
    field = FieldSpec(
        annotation=int,
        label="Maximum score",
        widget="number",
        help="Skip posts scoring above this. With a minimum, this makes a band.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("score") <= value


@register_filter
class MinFavCount(FilterSpec):
    """Minimum favourites: skip posts favourited by fewer people than this."""

    monotone = "min"
    entity = POST
    name = "min_fav_count"
    column = "fav_count"
    cost = 20
    field = FieldSpec(
        annotation=int,
        ge=0,
        label="Minimum favourites",
        widget="number",
        help="Skip posts favourited by fewer people than this.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("fav_count") >= value


@register_filter
class MaxFavCount(FilterSpec):
    """Maximum favourites: skip posts favourited more than this."""

    monotone = "max"
    entity = POST
    name = "max_fav_count"
    column = "fav_count"
    cost = 21
    field = FieldSpec(
        annotation=int,
        ge=0,
        label="Maximum favourites",
        widget="number",
        help="Skip posts favourited more than this.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("fav_count") <= value


@register_filter
class MinUpRatio(FilterSpec):
    """Upvote share, which discriminates better than raw score on popular posts.

    ``down_score`` is stored negative in the export -- measured over a sample of the
    real data, 64,331 rows are negative, 57,404 are zero and only 18 are positive.
    Those 18 are almost certainly data errors, so the denominator uses ``abs`` rather
    than subtraction: the ratio then stays within 0..1 whichever sign a row carries.

    Do not assume ``score == up_score + down_score``. That identity holds for only
    about three quarters of posts; many older ones carry a score with no up/down
    breakdown at all. Where the breakdown is missing the ratio is null, and the
    query's missing-value policy decides what happens to the row.
    """

    monotone = "min"

    entity = POST
    name = "min_up_ratio"
    column = "up_score"
    cost = 25
    field = FieldSpec(
        annotation=float,
        ge=0.0,
        le=1.0,
        label="Minimum upvote ratio",
        help="up / (up + |down|). 0.9 keeps posts where 90% of votes were positive. "
        "Posts with no recorded votes have no ratio and are governed by on_missing.",
        widget="slider",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        up = pl.col("up_score").cast(pl.Float64)
        total = up + pl.col("down_score").cast(pl.Float64).abs()
        # A post with no recorded votes has no ratio; that is a null, not a zero, so
        # the shared missing-value policy decides its fate rather than this expression.
        return pl.when(total > 0).then(up / total).otherwise(None) >= value


@register_filter
class MaxUpRatio(FilterSpec):
    """Upper bound on the upvote share.

    Not merely the mirror of :class:`MinUpRatio`. A *ceiling* selects contested posts --
    ones people disagreed about -- which is a different and useful thing to look for
    rather than a worse version of finding popular ones. As with the minimum, a post
    with no recorded votes has no ratio and is governed by the missing-value policy.
    """

    monotone = "max"
    entity = POST
    name = "max_up_ratio"
    column = "up_score"
    cost = 27
    field = FieldSpec(
        annotation=float,
        ge=0.0,
        le=1.0,
        label="Maximum upvote ratio",
        help="up / (up + |down|). 0.7 keeps only posts a third of voters disliked.",
        widget="slider",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        up = pl.col("up_score").cast(pl.Float64)
        total = up + pl.col("down_score").cast(pl.Float64).abs()
        return pl.when(total > 0).then(up / total).otherwise(None) <= value


@register_filter
class MinFileSize(FilterSpec):
    """Minimum file size: skip files smaller than this, as the site reports their size."""

    monotone = "min"
    entity = POST
    name = "min_file_size"
    column = "file_size"
    cost = 30
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="bytes",
        label="Minimum file size",
        widget="number",
        help="Skip files smaller than this, as the site reports their size.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("file_size") >= value


@register_filter
class MaxFileSize(FilterSpec):
    """Maximum file size: skip files larger than this, as the site reports their size."""

    monotone = "max"
    entity = POST
    name = "max_file_size"
    column = "file_size"
    cost = 31
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="bytes",
        label="Maximum file size",
        widget="number",
        help="Skip files larger than this, as the site reports their size.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("file_size") <= value


@register_filter
class MinDuration(FilterSpec):
    """Video length. Scoped to video, so it narrows clips and ignores stills."""

    monotone = "min"

    entity = POST
    name = "min_duration"
    column = "duration"
    cost = 40
    media = frozenset({"video"})
    field = FieldSpec(
        annotation=float,
        ge=0.0,
        unit="s",
        label="Minimum duration",
        help="Skip clips shorter than this. Only applies to video posts.",
        widget="number",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        return pl.col("duration") >= value


@register_filter
class MaxDuration(FilterSpec):
    """Maximum duration: skip clips longer than this. Only applies to video posts."""

    monotone = "max"
    entity = POST
    name = "max_duration"
    column = "duration"
    cost = 41
    media = frozenset({"video"})
    field = FieldSpec(
        annotation=float,
        ge=0.0,
        unit="s",
        label="Maximum duration",
        widget="number",
        help="Skip clips longer than this. Only applies to video posts.",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        return pl.col("duration") <= value


@register_filter
class MinDate(FilterSpec):
    """Earliest upload time.

    Accepts ``YYYY``, ``YYYY-MM`` or a full date/datetime; partial values widen to the
    start of the period so ``min_date="2020"`` means the whole of 2020 onwards.
    """

    monotone = "min"

    entity = POST
    name = "min_date"
    column = "created_at"
    cost = 50
    field = FieldSpec(
        annotation=str,
        label="Earliest date",
        help="YYYY, YYYY-MM or YYYY-MM-DD.",
        widget="date",
    )

    def expr(self, value: str | date | datetime, ctx: FilterContext) -> pl.Expr:
        return pl.col("created_at") >= _as_datetime(value, end=False)


@register_filter
class MaxDate(FilterSpec):
    """Latest date: YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period."""

    monotone = "max"
    entity = POST
    name = "max_date"
    column = "created_at"
    cost = 51
    field = FieldSpec(
        annotation=str,
        label="Latest date",
        help="YYYY, YYYY-MM or YYYY-MM-DD, widened to the end of the period.",
        widget="date",
    )

    def expr(self, value: str | date | datetime, ctx: FilterContext) -> pl.Expr:
        return pl.col("created_at") <= _as_datetime(value, end=True)


@register_filter
class MinArea(FilterSpec):
    """Pixel area. Applies to anything with dimensions, video included."""

    monotone = "min"

    entity = POST
    name = "min_area"
    column = "image_width"
    cost = 60
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Minimum area",
        help="width * height. 921600 is 1280x720, and 1000000 is roughly 1 megapixel.",
        widget="number",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return (
            pl.col("image_width").cast(pl.Int64) * pl.col("image_height").cast(pl.Int64)
        ) >= value


@register_filter
class MaxArea(FilterSpec):
    """Maximum area: width * height at most this. 2073600 is 1920x1080."""

    monotone = "max"
    entity = POST
    name = "max_area"
    column = "image_width"
    cost = 61
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Maximum area",
        widget="number",
        help="width * height at most this. 2073600 is 1920x1080.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return (
            pl.col("image_width").cast(pl.Int64) * pl.col("image_height").cast(pl.Int64)
        ) <= value


# Width and height are their own filters rather than a convenience over the two above,
# because they genuinely cannot be expressed through them: area is w*h and aspect is
# w/h, and bounding both of those does not bound either side on its own. "At least 1920
# across, whatever the shape" had no spelling before these.


@register_filter
class MinWidth(FilterSpec):
    """Minimum width: skip anything narrower than this, whatever its height."""

    monotone = "min"
    entity = POST
    name = "min_width"
    column = "image_width"
    cost = 64
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Minimum width",
        widget="number",
        help="Skip anything narrower than this, whatever its height.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("image_width") >= value


@register_filter
class MaxWidth(FilterSpec):
    """Maximum width: skip anything wider than this, whatever its height."""

    monotone = "max"
    entity = POST
    name = "max_width"
    column = "image_width"
    cost = 65
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Maximum width",
        widget="number",
        help="Skip anything wider than this, whatever its height.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("image_width") <= value


@register_filter
class MinHeight(FilterSpec):
    """Minimum height: skip anything shorter than this, whatever its width."""

    monotone = "min"
    entity = POST
    name = "min_height"
    column = "image_height"
    cost = 66
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Minimum height",
        widget="number",
        help="Skip anything shorter than this, whatever its width.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("image_height") >= value


@register_filter
class MaxHeight(FilterSpec):
    """Maximum height: skip anything taller than this, whatever its width."""

    monotone = "max"
    entity = POST
    name = "max_height"
    column = "image_height"
    cost = 67
    field = FieldSpec(
        annotation=int,
        ge=0,
        unit="px",
        label="Maximum height",
        widget="number",
        help="Skip anything taller than this, whatever its width.",
    )

    def expr(self, value: int, ctx: FilterContext) -> pl.Expr:
        return pl.col("image_height") <= value


@register_filter
class MinAspectRatio(FilterSpec):
    """Minimum aspect ratio: width / height. 1.0 keeps landscape and square only."""

    monotone = "min"
    entity = POST
    name = "min_aspect_ratio"
    column = "image_width"
    cost = 62
    field = FieldSpec(
        annotation=float,
        gt=0.0,
        label="Minimum aspect ratio",
        help="width / height. 1.0 keeps landscape and square only.",
        widget="number",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        height = pl.col("image_height").cast(pl.Float64)
        ratio = (
            pl.when(height > 0)
            .then(pl.col("image_width").cast(pl.Float64) / height)
            .otherwise(None)
        )
        return ratio >= value


@register_filter
class MaxAspectRatio(FilterSpec):
    """Maximum aspect ratio: width / height at most this. 1.0 keeps portrait and square only."""

    monotone = "max"
    entity = POST
    name = "max_aspect_ratio"
    column = "image_width"
    cost = 63
    field = FieldSpec(
        annotation=float,
        gt=0.0,
        label="Maximum aspect ratio",
        widget="number",
        help="width / height at most this. 1.0 keeps portrait and square only.",
    )

    def expr(self, value: float, ctx: FilterContext) -> pl.Expr:
        height = pl.col("image_height").cast(pl.Float64)
        ratio = (
            pl.when(height > 0)
            .then(pl.col("image_width").cast(pl.Float64) / height)
            .otherwise(None)
        )
        return ratio <= value


#: The smallest step of time, which ends a period just before the next begins.
_TICK = timedelta(microseconds=1)
_MONTHS = 12


def _as_datetime(value: str | date | datetime, *, end: bool) -> datetime:
    """Widen a partial date to a datetime at the start or end of its period."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.max if end else time.min)

    text = str(value).strip()
    parts = text.split("-")
    try:
        if len(parts) == 1:  # YYYY
            year = int(parts[0])
            return datetime(year + 1, 1, 1) - _TICK if end else datetime(year, 1, 1)
        if len(parts) == 2:  # YYYY-MM
            year, month = int(parts[0]), int(parts[1])
            if not end:
                return datetime(year, month, 1)
            if month == _MONTHS:
                nxt = datetime(year + 1, 1, 1)
            else:
                nxt = datetime(year, month + 1, 1)
            return nxt - _TICK
        parsed = datetime.fromisoformat(text)
    except (ValueError, IndexError) as exc:
        raise ConfigError(
            msg("could not read {value!r} as a date; use YYYY, YYYY-MM or YYYY-MM-DD", value=value)
        ) from exc
    if end and parsed.time() == datetime.min.time():
        return datetime.combine(parsed.date(), time.max, parsed.tzinfo)
    return parsed
