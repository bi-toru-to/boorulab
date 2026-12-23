"""Danbooru: a site with no bulk exports, reached through its API.

Every value here was read off the site's own documentation (``help:api`` and
``help:users``, saved 2026-10-16) and checked against real responses, fetched read-only
at one request a second:

* a post is flat JSON -- ``md5``, ``file_ext``, ``image_width`` -- with its tags as one
  space-separated string per category, ``tag_string_general`` and the rest;
* times carry the server's offset (``2026-10-15T23:52:11.272-04:00``), stored as UTC;
* an ordinary account, and an anonymous one, may search two tags at once (a third is
  refused: ``422 PostQuery::TagLimitError``); a rating term is free, and a logged-in
  account's own limit is ``tag_query_limit`` on ``/profile.json``;
* the CDN keeps ``original/aa/bb/<md5>.<ext>``, a 360-pixel ``.jpg`` thumbnail for
  every post at ``360x360/aa/bb/<md5>.jpg``, and ``sample/aa/bb/sample-<md5>.jpg`` for
  large images. In a browser, a thumbnail embedded in a local page loads with an
  origin referrer and fails without one -- e621's rule.
"""

from __future__ import annotations

from .api import (
    Account,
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
from .parsers import TextParser, TimestampParser

_TIME = TimestampParser(formats=("%Y-%m-%d %H:%M:%S%.f%:z",), utc=True)
_FANOUT = "{md5|slice:0:2}/{md5|slice:2:4}"

DANBOORU = Site(
    name="danbooru",
    title="Danbooru",
    description="danbooru.donmai.us, through its API: it publishes no bulk exports.",
    api=ApiSpec(
        base_url="https://danbooru.donmai.us",
        key_help="Danbooru: My Account > API Key > Add",
        # "a unique User-Agent header that contains your user ID ... Don't impersonate
        # browsers or use the default header of your library."
        user_agent="boorulab/{version} (anonymous use)",
        user_agent_login="boorulab/{version} (user #{user_id})",
        # Ten a second in bursts; "stay at around 1 request per second" for longer.
        rate=1.0,
        posts=PostsEndpoint(
            path="/posts.json",
            limit=200,
            paging=Paging(kind="param", param="page", before="b{id}"),
            columns={
                "id": api_field("id", "int"),
                "created_at": api_field("created_at", _TIME),
                "md5": api_field("md5"),
                "source": api_field("source", "lines"),
                "rating": api_field("rating", "rating"),
                "image_width": api_field("image_width", "int"),
                "image_height": api_field("image_height", "int"),
                "fav_count": api_field("fav_count", "int"),
                "file_ext": api_field("file_ext", TextParser(lower=True)),
                "file_size": api_field("file_size", "int"),
                "score": api_field("score", "int"),
                "up_score": api_field("up_score", "int"),
                "down_score": api_field("down_score", "int"),
                "duration": api_field("media_asset.duration", "float"),
                "parent_id": api_field("parent_id", "int"),
                "is_pending": api_field("is_pending", "bool"),
                "is_flagged": api_field("is_flagged", "bool"),
            },
            tags=ApiTags(
                groups={
                    "general": "tag_string_general",
                    "artist": "tag_string_artist",
                    "copyright": "tag_string_copyright",
                    "character": "tag_string_character",
                    "meta": "tag_string_meta",
                },
                sep=" ",
            ),
        ),
        tags=LookupEndpoint(
            path="/tags.json",
            limit=1000,
            by="search[name_comma]",
            sep=",",
            columns={
                "site_id": api_field("id", "int"),
                "name": api_field("name", TextParser(strip=False)),
                "category": api_field("category", "category"),
                "post_count": api_field("post_count", "int"),
            },
        ),
        aliases=LookupEndpoint(
            path="/tag_aliases.json",
            limit=1000,
            by="search[consequent_name_comma]",
            sep=",",
            params={"search[status]": "active"},
            paging=Paging(),
            columns={
                "site_id": api_field("id", "int"),
                "antecedent": api_field("antecedent_name", TextParser(strip=False)),
                "consequent": api_field("consequent_name", TextParser(strip=False)),
                "status": api_field("status", TextParser(lower=True)),
            },
        ),
        account=Account(path="/profile.json", user_id="id", term_limit="tag_query_limit"),
        total=Total(path="/counts/posts.json", value="counts.posts"),
        search=SearchSyntax(free=("rating",), max_terms=2),
    ),
    ratings=(("g", "general"), ("s", "sensitive"), ("q", "questionable"), ("e", "explicit")),
    tag_categories=((0, "general"), (1, "artist"), (3, "copyright"), (4, "character"), (5, "meta")),
    tag_attributes=(
        TagAttribute(name="artist", category="artist", skip=frozenset({"unknown_artist"})),
        TagAttribute(
            name="artists", category="artist", pick="all", skip=frozenset({"unknown_artist"})
        ),
        TagAttribute(name="character", category="character"),
        TagAttribute(name="characters", category="character", pick="all"),
        TagAttribute(name="copyright", category="copyright"),
        TagAttribute(name="copyrights", category="copyright", pick="all"),
    ),
    tag_order=("artist", "copyright", "character", "general", "meta"),
    non_topical=("meta",),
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
        # An ugoira: a zip of frames, which nothing here can show as one file.
        "zip": "other",
    },
    cdn=Cdn(
        base_url="https://cdn.donmai.us",
        variants={
            "original": UrlRule(url="{base_url}/original/" + _FANOUT + "/{md5}.{file_ext}"),
            # Large images only; a smaller one has no sample, and is reported missing.
            "sample": UrlRule(
                url="{base_url}/sample/" + _FANOUT + "/sample-{md5}.jpg",
                ext="jpg",
                verify_size=False,
                unavailable=("animation", "video", "flash", "other"),
            ),
            "preview": UrlRule(
                url="{base_url}/360x360/" + _FANOUT + "/{md5}.jpg",
                ext="jpg",
                verify_size=False,
                unavailable=("flash",),
                alt_sources=False,
            ),
        },
        thumbnail="preview",
        embedding="referrer",
    ),
    post_page="https://danbooru.donmai.us/posts/{id}",
)

__all__ = ["DANBOORU"]
