"""Text columns read as typed values: the expressions every export parser is built from.

Every column of an export is read as text and cast deliberately (see
:mod:`boorulab.db.common`); these are the casts, each with its policy for a value that
does not fit -- it becomes null, never an error in the middle of a build.
"""

from __future__ import annotations

from typing import Mapping, Sequence

import polars as pl

#: Booleans in the export are 't' / 'f', with blanks in older records. Polars will not
#: read those as boolean, and a blank must stay null rather than becoming False --
#: "not known to be deleted" is a different claim from "not deleted".
BOOL_MAP = {"t": True, "f": False, "T": True, "F": False}

#: Timestamps are 'YYYY-MM-DD HH:MM:SS.ffffff' with a space separator, and the
#: fractional part varies in width. Measured across 121,753 real rows: 6 digits
#: 109,437 times, 5 digits 11,154, 4 digits 1,050, 3 digits 100, 2 digits 12. A fixed
#: width would fail 12,316 of them, so %.f (variable) is required.
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S%.f"


def to_bool(column: str, mapping: Mapping[str, bool] = BOOL_MAP) -> pl.Expr:
    """Parse a 't'/'f'/blank column into a nullable Boolean.

    ``mapping`` is the site's spelling (:class:`~boorulab.sites.parsers.BoolParser`);
    anything it does not list, a blank included, stays null.
    """
    return (
        pl.col(column)
        .str.strip_chars()
        .replace_strict(dict(mapping), default=None, return_dtype=pl.Boolean)
    )


def to_datetime(
    column: str,
    formats: Sequence[str] = (TIMESTAMP_FORMAT,),
    *,
    t_separator: bool = True,
    utc: bool = False,
) -> pl.Expr:
    """Parse an export timestamp, leaving unparseable values null rather than raising.

    The exports separate date and time with a space; an ISO ``T`` is accepted as well,
    because a format change there would otherwise turn every date into a null that the
    build then quietly estimates. Anything still unparseable is counted by the posts
    build (``unparseable created_at``), so a new format announces itself. With several
    ``formats`` -- a site's -- the first that reads a value wins.
    """
    text = pl.col(column).str.strip_chars()
    if t_separator:
        text = text.str.replace("T", " ", literal=True)
    parsed = [text.str.to_datetime(f, strict=False, time_unit="us") for f in formats]
    if utc:
        # Offsets parse to UTC-zoned values; stored times are UTC without a zone.
        parsed = [p.dt.convert_time_zone("UTC").dt.replace_time_zone(None) for p in parsed]
    return parsed[0] if len(parsed) == 1 else pl.coalesce(parsed)


def to_int(column: str, dtype: pl.DataType | type[pl.DataType] = pl.Int64) -> pl.Expr:
    return pl.col(column).str.strip_chars().cast(dtype, strict=False)


def to_float(column: str, dtype: pl.DataType | type[pl.DataType] = pl.Float64) -> pl.Expr:
    return pl.col(column).str.strip_chars().cast(dtype, strict=False)


def split_newlines(column: str) -> pl.Expr:
    """Turn a newline-separated text column into a list, normalising line endings.

    After this, no column in the parquet contains a newline, so nothing downstream can
    trip over one.
    """
    return (
        pl.col(column)
        .fill_null("")
        .str.replace_all(r"\r\n?", "\n")
        .str.split("\n")
        .list.eval(pl.element().str.strip_chars().filter(pl.element().str.len_chars() > 0))
    )


__all__ = [
    "BOOL_MAP",
    "TIMESTAMP_FORMAT",
    "split_newlines",
    "to_bool",
    "to_datetime",
    "to_float",
    "to_int",
]
