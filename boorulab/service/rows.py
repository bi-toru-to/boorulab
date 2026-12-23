"""What a grid shows of each post: the rows a page of results is drawn from, for a
database's posts and a live search's alike. A module of its own, so the live search and
the query operations both use it without importing each other.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence, cast

import polars as pl

from ..errors import ConfigError
from ..operations import jsonable

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PostSet
    from ..sites.base import Site
    from ..workspace import Workspace


def post_rows(
    site: Site, posts: pl.DataFrame | PostSet, db: str, attributes: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """What a grid shows of each post -- for a database's posts (a PostSet) or a live
    search's (a frame): id, rating (with its code and level), score, media, size, md5,
    links and thumbnail; and ``attrs``, the ``attributes`` asked for that it can give.
    Thumbnails a page may not show straight from the site come through the app."""
    from ..collect import PostSet
    from ..gallery import gallery_rows
    from .site_only import SiteOnly

    if isinstance(posts, pl.DataFrame):
        # Only the site is needed of a workspace here, so a stand-in gives it.
        posts = PostSet(df=posts, workspace=cast("Workspace", SiteOnly(site)))
    if posts.df.height == 0:
        return []
    rows = gallery_rows(posts, captions=False)
    frame = posts.df
    extra = frame.select(
        *(pl.col(c) for c in ("md5", "fav_count", "file_size", "created_at") if c in frame.columns)
    )
    rows = rows.hstack(extra.get_columns())
    local = site.cdn.embedding == "never"
    # A rating's letter and what it means on the shared scale, so a tile can show
    # e621's "safe" and Danbooru's "general" in one colour.
    ratings = {r.name: (r.code, site.rating_level(r.code)) for r in site.ratings}
    out = []
    for row in rows.iter_rows(named=True):
        if local and row.get("thumbnail") and row.get("md5"):
            row["thumbnail"] = f"/thumb/{db}/{row['md5']}"
        row["rating_code"], row["rating_level"] = ratings.get(row["rating"], (None, None))
        out.append(row)
    if attributes:
        for row, attrs in zip(out, _row_attributes(site, posts, attributes), strict=True):
            row["attrs"] = attrs
    return jsonable(out)


def _row_attributes(site: Site, posts: PostSet, names: Sequence[str]) -> list[dict[str, Any]]:
    """The attributes asked for, per post, that this post set can give: one not
    registered (its extension off), or needing what the set has not -- a pool position
    outside a pool search, tags or pools a live search has no tables for -- is left out,
    so a label shows nothing rather than the page failing."""
    from ..attributes import lookup, resolve

    ws = posts.workspace
    vocab = getattr(ws, "vocab", None) if hasattr(ws, "paths") else None
    pools = getattr(ws, "pools", None) if hasattr(ws, "paths") else None
    usable = []
    for name in dict.fromkeys(names):
        try:
            spec = lookup(name, site=site)
        except ConfigError:
            continue
        if (
            any(c not in posts.df.columns for c in spec.columns)
            or (spec.source == "tag" and vocab is None)
            or (spec.source == "pools" and not getattr(pools, "built", False))
        ):
            continue
        usable.append(name)
    if not usable:
        return [{} for _ in range(posts.df.height)]
    return resolve(posts.df, usable, vocab=vocab, pools=pools).to_dicts()
