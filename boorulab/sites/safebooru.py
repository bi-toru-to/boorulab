"""Safebooru: a safe-for-work booru with no bulk exports and no account needed, reached
through its API. Listed first wherever sites are listed.

Every value here was read off the site's own documentation (``help&topic=dapi``, saved
2026-11-29) and checked against real responses, fetched read-only at one request a
second:

* the API answers without an account: no key, no login;
* a search page holds at most 1,000 posts, as a JSON list; a search that finds nothing
  answers with no body at all (``empty_is_none``: elsewhere that is a fault). Paging goes by id in the search (``id:<N``, and
  ``id:>N sort:id:asc`` for the oldest first), as on Gelbooru, the software it runs;
* a post gives its md5 as ``hash`` and its file as ``image``, named by another hash, in a
  numbered folder (``directory``) -- so its address cannot be built from the md5, and is
  kept as ``file_path`` (``<folder>/<name>``, read from ``file_url``); its rating as a
  word, of three: general, safe and questionable (3.2 M, 3.9 M and 17 k of 7.1 M posts,
  2026-11-29); no upload time, and a score of ``null``;
* the search's total is given only by its XML answer (``<posts count="...">``);
* the tag lookup answers only in XML and only for one name a request, which at one
  request a second is too slow to name a page's tags: tags come without categories;
* the files are served to any page, referrer or not: ``images/<folder>/<name>.<ext>``
  is the original, whose md5 is the post's ``hash``, and
  ``thumbnails/<folder>/thumbnail_<name>.jpg`` the thumbnail.
"""

from __future__ import annotations

from .api import ApiSpec, ApiTags, Paging, PostsEndpoint, SearchSyntax, Total, api_field
from .base import Cdn, Site, UrlRule
from .parsers import BoolParser, ExtractParser, IntParser

_DAPI = "/index.php?page=dapi&q=index&s="
_STATUSES = ("active", "pending", "flagged", "deleted")


def _status(word: str) -> BoolParser:
    """``is_<word>`` from the post's one ``status`` word."""
    return BoolParser(true=(word,), false=tuple(s for s in _STATUSES if s != word))


SAFEBOORU = Site(
    name="safebooru",
    title="Safebooru",
    description="safebooru.org, a safe-for-work booru, through its API; no account needed.",
    api=ApiSpec(
        base_url="https://safebooru.org",
        keys=False,
        empty_is_none=True,
        user_agent="boorulab/{version}",
        rate=1.0,
        posts=PostsEndpoint(
            path=_DAPI + "post&json=1",
            items="",
            limit=1000,
            paging=Paging(
                kind="search", before="id:<{id}", after="id:>{id}", ascending="sort:id:asc"
            ),
            columns={
                "id": api_field("id", "int"),
                "md5": api_field("hash"),
                "source": api_field("source", "lines"),
                "rating": api_field("rating", "rating"),
                "image_width": api_field("width", "int"),
                "image_height": api_field("height", "int"),
                "file_ext": api_field(
                    "image", ExtractParser(pattern=r"[.]([A-Za-z0-9]+)$", lower=True)
                ),
                # A numbered folder and a plain name, or nothing: what is read here
                # is put into the file's address.
                "file_path": api_field(
                    "file_url",
                    ExtractParser(pattern=r"/images/([0-9]+/[0-9A-Za-z_-]+)[.][A-Za-z0-9]+$"),
                ),
                "score": api_field("score", "int"),
                "parent_id": api_field("parent_id", IntParser(null_if=("0",))),
                "is_pending": api_field("status", _status("pending")),
                "is_flagged": api_field("status", _status("flagged")),
            },
            tags=ApiTags(path="tags", sep=" ", unescape_html=True),
        ),
        total=Total(path=_DAPI + "post", value="@attributes.count", params={"limit": "0"}),
        search=SearchSyntax(
            rating="rating:{name}", exclude_rating="-rating:{name}", min_date=None, max_date=None
        ),
    ),
    ratings=(("g", "general"), ("s", "safe"), ("q", "questionable")),
    tag_categories=((0, "general"),),
    tag_order=("general",),
    media_by_ext={
        "png": "image",
        "jpg": "image",
        "jpeg": "image",
        "webp": "image",
        "gif": "animation",
        "mp4": "video",
        "webm": "video",
    },
    cdn=Cdn(
        base_url="https://safebooru.org",
        variants={
            "original": UrlRule(url="{base_url}/images/{file_path}.{file_ext}"),
            "preview": UrlRule(
                url="{base_url}/thumbnails/{file_path|parent}/thumbnail_{file_path|basename}.jpg",
                ext="jpg",
                verify_size=False,
                alt_sources=False,
            ),
        },
        thumbnail="preview",
        embedding="open",
    ),
    post_page="https://safebooru.org/index.php?page=post&s=view&id={id}",
)

__all__ = ["SAFEBOORU"]
