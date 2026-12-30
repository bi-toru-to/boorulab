"""e621: the site the library was built against, as its first site profile.

Every value here was read off the real exports (``samples/``) or the site's own CDN,
not a specification -- see the measurements quoted in :mod:`boorulab.db.posts` and
:mod:`boorulab.db.tags`. Two names are worth knowing: e621
calls rating ``e`` **explicit**, and tag category 2 is **contributor** (it holds 2,842
tags such as ``..._(modeler)``).
"""

from __future__ import annotations

from .api import (
    ApiSpec,
    ApiTags,
    LookupEndpoint,
    Paging,
    PostsEndpoint,
    SearchSyntax,
    api_field,
)
from .base import (
    Cdn,
    Exports,
    MediaUrl,
    RowRule,
    Site,
    TableSpec,
    TagAttribute,
    UrlRule,
    column,
)
from .parsers import PgArrayParser, SplitParser, TextParser, TimestampParser
from .tables import ExportList, ExtraColumn, ExtraTable

#: The API's times carry the server's offset: 2026-10-15T14:34:55.095-04:00 for the post
#: the export dates 2026-10-15 18:34:55.095. Stored as UTC, like the export's.
_API_TIME = TimestampParser(formats=("%Y-%m-%d %H:%M:%S%.f%:z",), utc=True)

_CATEGORIES = (
    "general",
    "artist",
    "contributor",
    "copyright",
    "character",
    "species",
    "invalid",
    "meta",
    "lore",
)

#: Read off the site's own documentation (e621.net/help/api, saved 2026-10-16) and one
#: response of each route, fetched read-only. The post search was read again on
#: 2026-12-11: it now answers with the list itself, a post's file under ``files.meta``
#: and ``files.original``, its counts under ``stats``, and its tags as one list of names
#: without categories -- those come from the tags route, as on Gelbooru.
E621_API = ApiSpec(
    base_url="https://e621.net",
    key_help="e621: Account > My profile > Manage API Access, then generate a key",
    # "A non-empty User-Agent header is required ... include your e621 username";
    # browser and library defaults are blocked.
    user_agent="boorulab/{version} (anonymous use)",
    user_agent_login="boorulab/{version} (by {login} on e621)",
    # A hard limit of two per second (503 beyond it); one per second sustained.
    rate=1.0,
    bulk_note="e621 asks that anything reaching tens of thousands of lookups use its "
    "daily exports instead: https://e621.net/db_export/",
    posts=PostsEndpoint(
        path="/posts.json",
        items="",
        limit=320,
        # page=b<id>: stable while posts are added; numbered pages stop at 750.
        paging=Paging(kind="param", param="page", before="b{id}"),
        columns={
            "id": api_field("id", "int"),
            "created_at": api_field("created_at", _API_TIME),
            "md5": api_field("files.meta.md5"),
            "source": api_field("sources", "lines"),
            "rating": api_field("rating", "rating"),
            "image_width": api_field("files.original.width", "int"),
            "image_height": api_field("files.original.height", "int"),
            "fav_count": api_field("stats.fav_count", "int"),
            "file_ext": api_field("files.meta.ext", TextParser(lower=True)),
            "file_size": api_field("files.meta.size", "int"),
            "score": api_field("stats.score.total", "int"),
            "up_score": api_field("stats.score.up", "int"),
            "down_score": api_field("stats.score.down", "int"),
            "duration": api_field("files.meta.duration", "float"),
            "parent_id": api_field("relationships.parent_id", "int"),
            "is_pending": api_field("flags.pending", "bool"),
            "is_flagged": api_field("flags.flagged", "bool"),
        },
        tags=ApiTags(path="tags"),
        pools="pools",
    ),
    tags=LookupEndpoint(
        path="/tags.json",
        limit=320,
        by="search[name]",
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
        limit=320,
        by="search[consequent_name]",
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
    pools=LookupEndpoint(
        path="/pools.json",
        limit=320,
        by="search[id]",
        sep=",",
        columns={
            "id": api_field("id", "int"),
            "name": api_field("name"),
            "created_at": api_field("created_at", _API_TIME),
            "updated_at": api_field("updated_at", _API_TIME),
            "creator_id": api_field("creator_id", "int"),
            "description": api_field(
                "description", TextParser(strip=False, newlines=True, fill="")
            ),
            "is_active": api_field("is_active", "bool"),
            "category": api_field("category"),
            "post_ids": api_field("post_ids", SplitParser(sep="\n")),
        },
    ),
    search=SearchSyntax(max_terms=40),
)

#: Tags e621 files under "artist" that name no artist: policy markers, content warnings
#: and placeholders. Measured on the real export, these are the five most-used tags in
#: the category -- conditional_dnp alone is on 160,138 posts -- and on a post that
#: credits nobody else, the rarest-wins rule has nothing better to pick, so without this
#: list a video would be filed under "epilepsy_warning". The tags themselves stay in the
#: post's tag list; only the *artist* attributes pass over them.
NOT_ARTISTS = frozenset(
    {
        "conditional_dnp",
        "unknown_artist",
        "unknown_artist_signature",
        "anonymous_artist",
        "third-party_edit",
        "sound_warning",
        "epilepsy_warning",
        "avoid_posting",
    }
)

#: Timestamps are 'YYYY-MM-DD HH:MM:SS.ffffff' with a variable-width fraction: across
#: 121,753 real rows, 6 digits 109,437 times, 5 digits 11,154, 4 digits 1,050, 3 digits
#: 100 and 2 digits 12. A fixed width would fail 12,316 of them.
_TIMESTAMP = TimestampParser(formats=("%Y-%m-%d %H:%M:%S%.f",))

#: The sample variant, read off the two URLs in samples/static-cdn-format.txt:
#: .../data/sample/64/a2/64a2....webp and .../data/sample/cb/0f/cb0f..._480p.mp4.
_FANOUT = "{base_url}/{md5|slice:0:2}/{md5|slice:2:4}/{md5}"
_SAMPLE = "{base_url}/sample/{md5|slice:0:2}/{md5|slice:2:4}/{md5}"
#: The preview variant, checked with HEAD requests on 40 safe posts, two per media type
#: per era from 2008 to 2026: a .jpg and a .webp exist for every image, gif and video
#: (the webp about 40% smaller, ~15 KB), and nothing at all for flash.
_PREVIEW = "{base_url}/preview/{md5|slice:0:2}/{md5|slice:2:4}/{md5}"

E621 = Site(
    name="e621",
    title="e621",
    description="e621.net: its daily database exports, its API and its static CDN.",
    exports=Exports(
        posts=TableSpec(
            stem="posts",
            columns={
                "id": column("id", parse="int"),
                "created_at": column("created_at", parse=_TIMESTAMP),
                "md5": column("md5"),
                "source": column("source", parse="lines"),
                "rating": column("rating", parse="rating"),
                "image_width": column("image_width", parse="int"),
                "image_height": column("image_height", parse="int"),
                "tags": column("tag_string", parse=SplitParser(sep=" ")),
                "fav_count": column("fav_count", parse="int"),
                "file_ext": column("file_ext", parse=TextParser(lower=True)),
                "file_size": column("file_size", parse="int"),
                "score": column("score", parse="int"),
                "up_score": column("up_score", parse="int"),
                "down_score": column("down_score", parse="int"),
                "duration": column("duration", parse="float"),
                "parent_id": column("parent_id", parse="int"),
                "is_pending": column("is_pending", parse="bool"),
                "is_flagged": column("is_flagged", parse="bool"),
            },
            drop_rows=RowRule(sources=("is_deleted",), values=("t",), kept=("f",)),
            # Read by nothing. description above all, which is long free text, is never
            # materialised -- most of the build's memory win.
            ignore=(
                "uploader_id",
                "locked_tags",
                "change_seq",
                "approver_id",
                "comment_count",
                "description",
                "updated_at",
                "is_rating_locked",
                "is_status_locked",
                "is_note_locked",
                "bg_color",
                "last_noted_at",
                "last_commented_at",
            ),
        ),
        tags=TableSpec(
            stem="tags",
            columns={
                "site_id": column("id", parse="int"),
                # Verbatim: 76 real names end in an ideographic space that is part of
                # the name, and a post's tag_string keeps it.
                "name": column("name", parse=TextParser(strip=False)),
                "category": column("category", parse="category"),
                "post_count": column("post_count", parse="int"),
            },
            ignore=("created_at", "updated_at", "is_locked"),
        ),
        pools=TableSpec(
            stem="pools",
            columns={
                "id": column("id", parse="int"),
                "name": column("name"),
                "created_at": column("created_at", parse=_TIMESTAMP),
                "updated_at": column("updated_at", parse=_TIMESTAMP),
                "creator_id": column("creator_id", parse="int"),
                "description": column(
                    "description", parse=TextParser(strip=False, newlines=True, fill="")
                ),
                "is_active": column("is_active", parse="bool"),
                "category": column("category"),
                "post_ids": column("post_ids", parse=PgArrayParser()),
            },
        ),
        # Measured on the export of 2026-10-16: 78,413 rows -- 70,529 active, 6,214
        # deleted, 1,670 pending. 'trees' -> 'tree', 'woods' -> 'forest'.
        tag_aliases=TableSpec(
            stem="tag_aliases",
            columns={
                "site_id": column("id", parse="int"),
                "antecedent": column("antecedent_name", parse=TextParser(strip=False)),
                "consequent": column("consequent_name", parse=TextParser(strip=False)),
                "status": column("status", parse=TextParser(lower=True)),
            },
            ignore=(
                "created_at",
                "forum_post_id",
                "forum_topic_id",
                "reason",
                "updated_at",
                "creator_id",
                "approver_id",
                "post_count",
                "down_votes",
                "meh_votes",
                "up_votes",
            ),
        ),
        # Not read by the library itself: built as it is, for an extension -- a tag
        # step dropping implied tags (the drop_implied extension). Written as the
        # aliases export is: 'red_fox' implies 'fox'. A fetched database looks them up
        # by the posts' tags, every status, as the export holds them.
        extra={
            "tag_implications": ExtraTable(
                stem="tag_implications",
                columns={
                    "antecedent": ExtraColumn(sources=("antecedent_name",)),
                    "consequent": ExtraColumn(sources=("consequent_name",)),
                    "status": ExtraColumn(sources=("status",), required=False),
                },
                api=LookupEndpoint(
                    path="/tag_implications.json",
                    limit=320,
                    by="search[antecedent_name]",
                    sep=",",
                    paging=Paging(),
                    columns={
                        "antecedent": "antecedent_name",
                        "consequent": "consequent_name",
                        "status": "status",
                    },
                ),
            ),
            "artists": ExtraTable(
                stem="artists",
                columns={
                    "id": ExtraColumn(sources=("id",), type="int"),
                    "name": ExtraColumn(sources=("name",)),
                    "other_names": ExtraColumn(
                        sources=("other_names",), type="list", required=False
                    ),
                    "group_name": ExtraColumn(sources=("group_name",), required=False),
                    "linked_user_id": ExtraColumn(
                        sources=("linked_user_id",), type="int", required=False
                    ),
                    "is_active": ExtraColumn(sources=("is_active",), type="bool", required=False),
                    "urls": ExtraColumn(
                        sources=("active_urls", "urls"), type="words", required=False
                    ),
                    "inactive_urls": ExtraColumn(
                        sources=("inactive_urls",), type="words", required=False
                    ),
                    "updated_at": ExtraColumn(
                        sources=("updated_at",), type="datetime", required=False
                    ),
                },
            ),
            "wiki_pages": ExtraTable(
                stem="wiki_pages",
                columns={
                    "id": ExtraColumn(sources=("id",), type="int"),
                    "title": ExtraColumn(sources=("title",)),
                    "body": ExtraColumn(sources=("body",)),
                    "is_locked": ExtraColumn(sources=("is_locked",), type="bool", required=False),
                    "parent": ExtraColumn(sources=("parent",), required=False),
                    "updated_at": ExtraColumn(
                        sources=("updated_at",), type="datetime", required=False
                    ),
                },
            ),
        },
    ),
    # The list as it read on 2026-12-18: one entry per table, each with name,
    # file_name, file_size, checksum (SHA-256), updated_at and url. The files are named
    # without a date (posts.csv.gz) and replaced each day, on the static host. It lists
    # tables nothing here reads (post_versions is 10 GB): those are never fetched.
    export_list=ExportList(path="/db_exports.json", hosts=("static1.e621.net",)),
    ratings=(("s", "safe"), ("q", "questionable"), ("e", "explicit")),
    # e621's safe is no nudity and nothing sexual: general elsewhere, not sensitive.
    rating_levels={"safe": "general"},
    tag_categories=(
        (0, "general"),
        (1, "artist"),
        (2, "contributor"),
        (3, "copyright"),
        (4, "character"),
        (5, "species"),
        (6, "invalid"),
        (7, "meta"),
        (8, "lore"),
    ),
    tag_attributes=(
        TagAttribute(
            name="artist",
            category="artist",
            skip=NOT_ARTISTS,
            help="The artist tag used on the fewest posts site-wide. Skips "
            "labels such as conditional_dnp.",
        ),
        TagAttribute(
            name="artists",
            category="artist",
            pick="all",
            skip=NOT_ARTISTS,
            help="Every artist tag, sorted by name, without the non-artist labels.",
        ),
        TagAttribute(name="character", category="character"),
        TagAttribute(name="characters", category="character", pick="all"),
        TagAttribute(name="copyright", category="copyright"),
        TagAttribute(name="copyrights", category="copyright", pick="all"),
        TagAttribute(name="species", category="species", pick="all"),
        TagAttribute(name="contributor", category="contributor"),
        TagAttribute(name="contributors", category="contributor", pick="all"),
    ),
    tag_order=("artist", "copyright", "character", "species", "general", "meta", "lore"),
    # Measured before excluding them, hi_res and absurd_res were among the first five
    # "about" tags of most pools, spending a quarter of the list on resolution.
    non_topical=("invalid", "meta"),
    # A mapping with a fallback rather than an exhaustive enum: the export has gained
    # extensions over the years (webp), and a future one must degrade to "other", not
    # fail the build.
    media_by_ext={
        "png": "image",
        "jpg": "image",
        "jpeg": "image",
        "webp": "image",
        "avif": "image",
        "gif": "animation",
        "webm": "video",
        "mp4": "video",
        "mkv": "video",
        "swf": "flash",
    },
    cdn=Cdn(
        base_url="https://static1.e621.net/data",
        variants={
            "original": UrlRule(url=_FANOUT + ".{file_ext}"),
            # A downscaled copy: far smaller, useful for a trial run, but not there for
            # every post -- and file_size describes the original, not this.
            "sample": UrlRule(
                url=_SAMPLE + ".webp",
                ext="webp",
                verify_size=False,
                media={"video": MediaUrl(url=_SAMPLE + "_480p.mp4", ext="mp4")},
            ),
            # A thumbnail, shown as the site makes it. A post without one is just not
            # shown: its source links lead to originals, never to a thumbnail.
            "preview": UrlRule(
                url=_PREVIEW + ".webp",
                ext="webp",
                verify_size=False,
                unavailable=("flash",),
                alt_sources=False,
            ),
        },
        thumbnail="preview",
        # Measured with browser-shaped requests: an image embedded in another site's page
        # (Sec-Fetch-Dest: image, Sec-Fetch-Site: cross-site) is refused with a 403 when it
        # carries no Referer, and served with any Referer at all -- even example.com. The
        # same for previews, samples and originals. A page opened from disk sends none.
        embedding="referrer",
    ),
    post_page="https://e621.net/posts/{id}",
    api=E621_API,
)

__all__ = ["E621", "E621_API", "NOT_ARTISTS"]
