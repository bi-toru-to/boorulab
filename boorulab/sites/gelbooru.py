"""Gelbooru: a site with no bulk exports, reached through its API with an account's key.

Every value here was read off the site's own documentation (``howto:api``, saved
2026-10-16) and checked against real responses, fetched read-only at one request a
second:

* the API answers an anonymous request with ``401``: a user id and key are required,
  and it takes them only as query parameters (``&api_key=...&user_id=...``), so the
  key travels in the URL -- over HTTPS, to gelbooru.com alone, and removed from every
  message the library writes;
* a page holds at most 100 posts whatever ``limit`` asks, and paging by number stops
  at 20,000 posts ("Too deep! Pull it back some."), so the next page is asked for with
  ``id:<<lowest id seen>`` in the search;
* a post gives its tags as one string without categories (the tags endpoint has them,
  as ``type``), its file as ``image`` (``<md5>.jpg``) rather than an extension, its
  rating as a word, no file size, and parent ``0`` for none; times look like
  ``Thu Oct 15 23:15:10 -0500 2026``;
* the CDN serves ``images/aa/bb/<md5>.<ext>``, ``samples/aa/bb/sample_<md5>.jpg`` and
  ``thumbnails/aa/bb/thumbnail_<md5>.jpg`` -- but only to a request whose referrer is
  gelbooru.com: anything else gets an HTML page with status 200, so the downloader sends
  that referrer, and a page on another site can never show the images.
"""

from __future__ import annotations

from .api import (
    ApiSpec,
    ApiTags,
    LookupEndpoint,
    Paging,
    PostsEndpoint,
    SearchSyntax,
    Total,
    api_field,
)
from .base import Cdn, Site, TagAttribute, UrlRule
from .parsers import BoolParser, ExtractParser, IntParser, TextParser, TimestampParser

_FANOUT = "{md5|slice:0:2}/{md5|slice:2:4}"
_DAPI = "/index.php?page=dapi&q=index&json=1&s="
_STATUSES = ("active", "pending", "flagged", "deleted")


def _status(word: str) -> BoolParser:
    """``is_<word>`` from Gelbooru's one ``status`` word."""
    return BoolParser(true=(word,), false=tuple(s for s in _STATUSES if s != word))


GELBOORU = Site(
    name="gelbooru",
    title="Gelbooru",
    description="gelbooru.com, through its API; an account's user id and API key are required.",
    api=ApiSpec(
        base_url="https://gelbooru.com",
        auth="query",
        auth_params=("user_id", "api_key"),
        login_label="user id",
        requires_auth=True,
        key_help="Gelbooru: My Account > Options > API Access Credentials (the user "
        "id is shown there too)",
        user_agent="boorulab/{version}",
        rate=1.0,
        posts=PostsEndpoint(
            path=_DAPI + "post",
            items="post",
            limit=100,
            paging=Paging(
                kind="search", before="id:<{id}", after="id:>{id}", ascending="sort:id:asc"
            ),
            columns={
                "id": api_field("id", "int"),
                "created_at": api_field(
                    "created_at",
                    TimestampParser(
                        formats=("%a %b %d %H:%M:%S %z %Y",), t_separator=False, utc=True
                    ),
                ),
                "md5": api_field("md5"),
                "source": api_field("source", "lines"),
                "rating": api_field("rating", "rating"),
                "image_width": api_field("width", "int"),
                "image_height": api_field("height", "int"),
                "file_ext": api_field(
                    "image", ExtractParser(pattern=r"[.]([A-Za-z0-9]+)$", lower=True)
                ),
                "score": api_field("score", "int"),
                "parent_id": api_field("parent_id", IntParser(null_if=("0",))),
                "is_pending": api_field("status", _status("pending")),
                "is_flagged": api_field("status", _status("flagged")),
            },
            tags=ApiTags(path="tags", sep=" ", unescape_html=True),
        ),
        tags=LookupEndpoint(
            path=_DAPI + "tag",
            items="tag",
            limit=100,
            by="names",
            sep=" ",
            columns={
                "site_id": api_field("id", "int"),
                "name": api_field("name", TextParser(strip=False, html=True)),
                "category": api_field("type", "category"),
                "post_count": api_field("count", "int"),
            },
        ),
        total=Total(path=_DAPI + "post", value="@attributes.count", params={"limit": "0"}),
        search=SearchSyntax(
            rating="rating:{name}", exclude_rating="-rating:{name}", min_date=None, max_date=None
        ),
    ),
    ratings=(("g", "general"), ("s", "sensitive"), ("q", "questionable"), ("e", "explicit")),
    # Measured: 'trees' comes back as type 6, a retired name kept with its count.
    tag_categories=(
        (0, "general"),
        (1, "artist"),
        (3, "copyright"),
        (4, "character"),
        (5, "meta"),
        (6, "deprecated"),
    ),
    tag_attributes=(
        TagAttribute(name="artist", category="artist"),
        TagAttribute(name="artists", category="artist", pick="all"),
        TagAttribute(name="character", category="character"),
        TagAttribute(name="characters", category="character", pick="all"),
        TagAttribute(name="copyright", category="copyright"),
        TagAttribute(name="copyrights", category="copyright", pick="all"),
    ),
    tag_order=("artist", "copyright", "character", "general", "meta"),
    non_topical=("meta", "deprecated"),
    media_by_ext={
        "png": "image",
        "jpg": "image",
        "jpeg": "image",
        "webp": "image",
        "avif": "image",
        "gif": "animation",
        "mp4": "video",
        "webm": "video",
        "swf": "flash",
    },
    cdn=Cdn(
        base_url="https://img4.gelbooru.com",
        variants={
            "original": UrlRule(url="{base_url}/images/" + _FANOUT + "/{md5}.{file_ext}"),
            "sample": UrlRule(
                url="{base_url}/samples/" + _FANOUT + "/sample_{md5}.jpg",
                ext="jpg",
                verify_size=False,
                unavailable=("animation", "video", "flash"),
            ),
            "preview": UrlRule(
                url="{base_url}/thumbnails/" + _FANOUT + "/thumbnail_{md5}.jpg",
                ext="jpg",
                verify_size=False,
                unavailable=("flash",),
                alt_sources=False,
            ),
        },
        thumbnail="preview",
        embedding="never",
        headers={"Referer": "https://gelbooru.com/"},
    ),
    post_page="https://gelbooru.com/index.php?page=post&s=view&id={id}",
)

__all__ = ["GELBOORU"]
