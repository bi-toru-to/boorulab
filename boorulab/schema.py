"""The canonical schema: the columns the library reads, whatever site they came from.

Everything above the database -- filters, attributes, the downloader, tag files -- reads
these names and nothing else. A site's export may call a column something different
(``tag_string``, ``tags``, ``tag_list``), split it differently or leave it out; its
:class:`~boorulab.sites.Site` profile says how each header becomes one of these columns,
and the build writes them under these names. The names are the ones the parquet has
always used, so a database built before sites existed needs no rebuild.

**Required** columns are the ones nothing works without: a post with no id, md5, rating,
tags, extension or score cannot be filtered, ordered or fetched. A site must declare
them.

**Optional** columns may be missing from a site, or from one particular export. They
are written as typed nulls, so every filter keeps working under the library's null
policy -- an unknown value is not grounds for exclusion -- with no special case
anywhere downstream, and a query that filters on one is told so
(:func:`boorulab.diagnostics.diagnose`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import polars as pl


@dataclass(frozen=True, slots=True)
class CanonicalColumn:
    """One column the library reads.

    ``family`` is what a parser must produce for it -- ``int``, ``float``, ``text``,
    ``bool``, ``datetime`` or ``list`` -- so a site that declares a tag list as an
    integer is refused when the site is defined, not halfway through a build.

    ``site_specific`` marks a column only some sites need -- one their file paths are
    built from: it is blank wherever a site does not declare it, and never reported
    as missing there.
    """

    name: str
    dtype: pl.DataType
    family: str
    required: bool = False
    help: str = ""
    site_specific: bool = False


def _table(*columns: CanonicalColumn) -> Mapping[str, CanonicalColumn]:
    return {c.name: c for c in columns}


#: The posts table, in the order the parquet stores it. ``tags`` is read as a list of
#: names and stored as ids into the tag vocabulary; the build does that encoding, so a
#: site only says how to split the list.
POSTS = _table(
    CanonicalColumn("id", pl.UInt32(), "int", True, "the post's id on the site"),
    CanonicalColumn("created_at", pl.Datetime("us"), "datetime", help="upload time"),
    CanonicalColumn(
        "md5", pl.String(), "text", True, "content hash; the CDN path is built from it"
    ),
    CanonicalColumn("source", pl.List(pl.String()), "list", help="where the post came from"),
    CanonicalColumn(
        "rating", pl.String(), "text", True, "the rating's code, as the site's profile lists it"
    ),
    CanonicalColumn("image_width", pl.UInt32(), "int"),
    CanonicalColumn("image_height", pl.UInt32(), "int"),
    CanonicalColumn(
        "tags",
        pl.List(pl.String()),
        "list",
        True,
        "tag names, encoded against the vocabulary when stored",
    ),
    CanonicalColumn("fav_count", pl.UInt32(), "int"),
    CanonicalColumn("file_ext", pl.String(), "text", True, "the extension the site holds"),
    CanonicalColumn("file_size", pl.UInt32(), "int", help="bytes; verifies a download"),
    CanonicalColumn(
        "file_path",
        pl.String(),
        "text",
        help="where the site keeps the file, for a site whose paths are not built from "
        "the md5: Safebooru's <folder>/<name>",
        site_specific=True,
    ),
    CanonicalColumn(
        "score",
        pl.Int32(),
        "int",
        True,
        "the parquet is written in score order, so this one is required",
    ),
    CanonicalColumn("up_score", pl.Int32(), "int"),
    CanonicalColumn("down_score", pl.Int32(), "int"),
    CanonicalColumn("duration", pl.Float32(), "float", help="seconds, for video"),
    CanonicalColumn("parent_id", pl.UInt32(), "int"),
    CanonicalColumn("is_pending", pl.Boolean(), "bool"),
    CanonicalColumn("is_flagged", pl.Boolean(), "bool"),
)

#: Columns the build derives rather than reads: no site declares these.
DERIVED_POSTS = _table(
    CanonicalColumn(
        "media_type",
        pl.String(),
        "text",
        help="image, animation, video, flash or other, from file_ext",
    ),
    CanonicalColumn(
        "created_at_estimated",
        pl.Boolean(),
        "bool",
        help="true when a blank created_at was interpolated",
    ),
)

TAGS = _table(
    CanonicalColumn("site_id", pl.UInt32(), "int", help="the tag's own id on the site"),
    CanonicalColumn("name", pl.String(), "text", True, "kept verbatim, never stripped"),
    CanonicalColumn(
        "category", pl.UInt8(), "int", help="a code from the site's tag categories; blank means 0"
    ),
    CanonicalColumn(
        "post_count", pl.UInt32(), "int", help="orders the vocabulary, which is what 'rarest' reads"
    ),
)

POOLS = _table(
    CanonicalColumn("id", pl.UInt32(), "int", True),
    CanonicalColumn("name", pl.String(), "text", True),
    CanonicalColumn("created_at", pl.Datetime("us"), "datetime"),
    CanonicalColumn("updated_at", pl.Datetime("us"), "datetime"),
    CanonicalColumn("creator_id", pl.UInt32(), "int"),
    CanonicalColumn("description", pl.String(), "text"),
    CanonicalColumn("is_active", pl.Boolean(), "bool"),
    CanonicalColumn("category", pl.String(), "text"),
    CanonicalColumn(
        "post_ids", pl.List(pl.UInt32()), "list", True, "the pool's posts, in page order"
    ),
)

#: Tag aliases: a name the site no longer uses, and the tag it now means. A search for
#: the old name finds the new one's posts on the site, and so it does here.
TAG_ALIASES = _table(
    CanonicalColumn("site_id", pl.UInt32(), "int", help="the alias's own id on the site"),
    CanonicalColumn("antecedent", pl.String(), "text", True, "the old name"),
    CanonicalColumn("consequent", pl.String(), "text", True, "the tag it now means"),
    CanonicalColumn(
        "status",
        pl.String(),
        "text",
        help="the site's word for whether it applies; blank means it does",
    ),
)

#: The canonical tables, by the name a site's ``exports`` uses for each.
TABLES: Mapping[str, Mapping[str, CanonicalColumn]] = {
    "posts": POSTS,
    "tags": TAGS,
    "pools": POOLS,
    "tag_aliases": TAG_ALIASES,
}

#: The coarse media classes ``media_type`` takes. A site maps its extensions onto these;
#: anything it does not map is ``other``, so a new format degrades rather than failing.
MEDIA_TYPES = ("image", "animation", "video", "flash", "other")

#: A tag category the library reserves for a post's rating written as a tag. Tag
#: categories are stored as UInt8 and sites use small codes, so 255 is free on every
#: site; a site may not declare it, or a category named ``rating``.
RATING_CATEGORY = 255
RATING_CATEGORY_NAME = "rating"


def required(table: str) -> tuple[str, ...]:
    """The columns of ``table`` every site must declare."""
    return tuple(name for name, c in TABLES[table].items() if c.required)


def optional(table: str) -> tuple[str, ...]:
    """The columns of ``table`` a site may leave out; they are stored as nulls. Not
    the site-specific ones, which no site is expected to have."""
    return tuple(
        name for name, c in TABLES[table].items() if not c.required and not c.site_specific
    )


def site_specific(table: str) -> tuple[str, ...]:
    """The columns of ``table`` only the sites that need them declare (``file_path``)."""
    return tuple(name for name, c in TABLES[table].items() if c.site_specific)


__all__ = [
    "CanonicalColumn",
    "DERIVED_POSTS",
    "MEDIA_TYPES",
    "POOLS",
    "POSTS",
    "RATING_CATEGORY",
    "RATING_CATEGORY_NAME",
    "TABLES",
    "TAGS",
    "optional",
    "required",
    "site_specific",
]
