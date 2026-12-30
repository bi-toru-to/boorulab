"""A local stand-in for three sites' APIs, so the fetcher is tested for real.

An aiohttp server on a loopback port, in its own thread, answering in the shapes the
real sites were measured to use (``boorulab.sites.e621``, ``.danbooru``, ``.gelbooru``,
``.safebooru``):

* e621 at ``/``: the posts as a bare list, nested (``files.meta.md5``), their tags one
  list of names, ``page=b<id>``, an empty tag lookup answered ``{"tags": []}``, HTTP
  Basic auth;
* Danbooru at ``/d``: posts flat with ``tag_string_<category>``, a two-tag limit
  answered with 422 ``PostQuery::TagLimitError``, ``/profile.json``,
  ``/counts/posts.json``, some posts listed without an md5 (hidden from the account);
* Gelbooru at ``/g``: ``index.php?page=dapi``, 401 without ``user_id`` and ``api_key``
  query parameters, at most 100 posts, ``id:<N`` paging, tag names HTML-escaped,
  times as ``Thu Oct 15 23:15:10 -0500 2026``;
* a booru with no API that searches at ``/web`` (:func:`web_site`): its posts are listed
  on a web page (``/web/list``), ten a page, and looked up by id with a POST whose body
  names them (``/web/lookup``), which answers anything else with an error and a 200.
  No real site's: it is what a site's ``api_request`` hook is for.

Every post is invented and SFW: animals, landscapes, weather.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as _dt
import hashlib
import html
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

#: e621's categories, by name; Danbooru and Gelbooru use the subset they have.
E621_CATEGORIES = (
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
DANBOORU_CATEGORIES = ("general", "artist", "copyright", "character", "meta")
GEL_TYPES = {"general": 0, "artist": 1, "copyright": 3, "character": 4, "meta": 5}
E621_CODES = {name: i for i, name in enumerate(E621_CATEGORIES)}
DAN_CODES = {"general": 0, "artist": 1, "copyright": 3, "character": 4, "meta": 5}

#: (name, category) for every tag the fake posts use.
TAGS = {
    "cat": "general",
    "dog": "general",
    "forest": "general",
    "tree": "general",
    "sky": "general",
    "cloud": "general",
    "river": "general",
    "mountain": "general",
    "farmer's_market": "general",
    "highres": "meta",
    "painter_a": "artist",
    "painter_b": "artist",
    "nature_series": "copyright",
}
ALIASES = [
    (1, "trees", "tree", "active"),
    (2, "woods", "forest", "active"),
    (3, "kitty", "cat", "pending"),
]
#: (id, implying, implied, status): a forest has trees; a river implies nothing active.
#: Danbooru's wiki pages and artists: a tag's other names. (id, title, other names)
WIKI_PAGES = [
    (1, "forest", ["森", "もり"]),
    (2, "cat", ["猫", "ネコ"]),
    (3, "unused_page", ["未使用"]),
]
ARTISTS = [(1, "painter_a", ["画家A", "painter-a@example.test", "pa_alt"])]
IMPLICATIONS = [
    (1, "forest", "tree", "active"),
    (2, "tree", "sky", "deleted"),
    (3, "river", "cloud", "pending"),
]


def original_bytes(post_id: int, size: int) -> bytes:
    """The original file of a fake post: ``size`` bytes its md5 is the hash of, so a
    test serving it passes the downloader's md5 check."""
    stem = f"original-{post_id}-".encode()
    return (stem * (size // len(stem) + 1))[:size]


def make_posts(count: int = 30, start_id: int = 1000) -> list[dict[str, Any]]:
    """Invented posts, newest last. Every third is in pool 7."""
    themes = [
        ["forest", "tree"],
        ["sky", "cloud"],
        ["river", "mountain"],
        ["cat"],
        ["dog", "forest"],
        ["farmer's_market", "sky"],
    ]
    ratings = ["s", "s", "q"]
    out = []
    base = _dt.datetime(2026, 10, 1, 12, 0, 0, tzinfo=_dt.timezone.utc)
    for i in range(count):
        pid = start_id + i
        tags = list(themes[i % len(themes)]) + ["highres"]
        tags.append("painter_a" if i % 2 else "painter_b")
        if i % 4 == 0:
            tags.append("nature_series")
        out.append(
            {
                "id": pid,
                "md5": hashlib.md5(original_bytes(pid, 10_000 + i)).hexdigest(),
                "ext": "png" if i % 5 else "jpg",
                "rating": ratings[i % 3],
                "score": (i * 7) % 50,
                "up": (i * 7) % 50 + 1,
                "down": -1,
                "fav": i,
                "width": 800 + i,
                "height": 600 + i,
                "size": 10_000 + i,
                "created": base + _dt.timedelta(hours=i),
                "sources": [f"https://example.com/art/{pid}"],
                "tags": tags,
                "pools": [7] if i % 3 == 0 else [],
                "parent": None,
                "hidden": False,
            }
        )
    return out


@dataclass
class FakeApi:
    posts: list[dict[str, Any]] = field(default_factory=make_posts)
    login: str = "test_user"
    api_key: str = "k3y-ABCdef123456"
    user_id: int = 4242
    term_limit: int = 2
    #: Statuses to answer the next requests with, in order, before serving normally.
    fail_next: list[int] = field(default_factory=list)
    #: Bodies answered next, each with a 200: an error a site says as a success.
    answer_next: list[Any] = field(default_factory=list)
    #: path -> the body answered for it every time, with a 200: a page the site has
    #: beside its API, such as the list of its export files.
    answers: dict[str, Any] = field(default_factory=dict)
    retry_after: str | None = None
    #: (id, old name, new name, status)
    aliases: list = field(default_factory=lambda: list(ALIASES))
    wiki_pages: list = field(default_factory=lambda: list(WIKI_PAGES))
    artists: list = field(default_factory=lambda: list(ARTISTS))
    #: (id, implying tag, implied tag, status)
    implications: list = field(default_factory=lambda: list(IMPLICATIONS))
    #: Every request: (site, path, query dict, headers dict).
    requests: list[tuple[str, str, dict, dict]] = field(default_factory=list)
    #: When every request came (``time.time()``), beside ``requests``.
    arrivals: list[float] = field(default_factory=list)
    #: Every request's method, beside ``requests``.
    methods: list[str] = field(default_factory=list)
    #: The body of every POST, as JSON.
    posted: list[Any] = field(default_factory=list)
    #: File addresses handed out and not yet used: each works once.
    tickets: set[str] = field(default_factory=set)
    base: str = ""

    # -- helpers ----------------------------------------------------------------

    def counts(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for post in self.posts:
            for tag in post["tags"]:
                found[tag] = found.get(tag, 0) + 1
        # Site-wide counts are larger than any slice of the site.
        return {name: n * 10 for name, n in found.items()}

    def search(
        self, terms: list[str], *, rating_words: bool = False, words: dict | None = None
    ) -> list[dict]:
        # Gelbooru's words for the fake posts' letters, as gelbooru_post renders them.
        words = words or {"s": "general", "q": "sensitive", "e": "questionable"}
        out = []
        upward = "sort:id:asc" in terms
        terms = [t for t in terms if not t.startswith("sort:")]
        for post in sorted(self.posts, key=lambda p: p["id"] if upward else -p["id"]):
            keep = True
            for term in terms:
                neg = term.startswith("-")
                body = term[1:] if neg else term
                if body.startswith("rating:"):
                    value = body.split(":", 1)[1]
                    hit = (
                        (words.get(post["rating"]) == value)
                        if rating_words
                        else post["rating"] == value
                    )
                elif body.startswith("score:>="):
                    hit = post["score"] >= int(body[8:])
                elif body.startswith("id:<"):
                    hit = post["id"] < int(body[4:])
                elif body.startswith("id:>"):
                    hit = post["id"] > int(body[4:])
                else:
                    hit = body in post["tags"] or any(
                        a == body and c in post["tags"]
                        for _, a, c, s in self.aliases
                        if s == "active"
                    )
                if hit == neg:
                    keep = False
                    break
            if keep:
                out.append(post)
        return out

    def page(self, posts: list[dict], query: dict, cap: int) -> list[dict]:
        limit = min(int(query.get("limit", cap)), cap)
        cursor = query.get("page", "")
        if cursor.startswith("b"):
            posts = [p for p in posts if p["id"] < int(cursor[1:])]
        if cursor.startswith("a"):
            # The posts just above the cursor, newest first within the page: as e621
            # and Danbooru answer.
            above = sorted((p for p in posts if p["id"] > int(cursor[1:])), key=lambda p: p["id"])
            return sorted(above[:limit], key=lambda p: -p["id"])
        return posts[:limit]


# ------------------------------------------------------------------ the renderings


def _iso(when: _dt.datetime) -> str:
    local = when.astimezone(_dt.timezone(_dt.timedelta(hours=-4)))
    return local.isoformat(timespec="milliseconds")


def e621_post(p: dict) -> dict:
    return {
        "id": p["id"],
        "created_at": _iso(p["created"]),
        "updated_at": _iso(p["created"]),
        "files": {
            "meta": {
                "md5": p["md5"],
                "ext": p["ext"],
                "size": p["size"],
                "duration": None,
                "has_sample": False,
            },
            "original": {
                "width": p["width"],
                "height": p["height"],
                "url": "https://example.invalid/x",
            },
        },
        "stats": {
            "score": {"up": p["up"], "down": p["down"], "total": p["score"]},
            "fav_count": p["fav"],
        },
        "tags": sorted(p["tags"]),
        "rating": p["rating"],
        "sources": p["sources"],
        "pools": p["pools"],
        "relationships": {"parent_id": p["parent"], "has_children": False},
        "flags": {"pending": False, "flagged": False, "deleted": False},
        "description": "",
    }


def danbooru_post(p: dict) -> dict:
    out = {
        "id": p["id"],
        "created_at": _iso(p["created"]),
        "score": p["score"],
        "source": p["sources"][0],
        "rating": {"s": "g", "q": "s"}.get(p["rating"], "q"),
        "image_width": p["width"],
        "image_height": p["height"],
        "fav_count": p["fav"],
        "file_ext": p["ext"],
        "file_size": p["size"],
        "up_score": p["up"],
        "down_score": p["down"],
        "parent_id": p["parent"],
        "is_pending": False,
        "is_flagged": False,
        "is_deleted": False,
        "media_asset": {"duration": None},
    }
    for category in DANBOORU_CATEGORIES:
        out[f"tag_string_{category}"] = " ".join(t for t in p["tags"] if TAGS[t] == category)
    if not p["hidden"]:
        out["md5"] = p["md5"]
    return out


def gelbooru_post(p: dict) -> dict:
    created = p["created"].astimezone(_dt.timezone(_dt.timedelta(hours=-5)))
    return {
        "id": p["id"],
        "created_at": created.strftime("%a %b %d %H:%M:%S %z %Y"),
        "score": p["score"],
        "width": p["width"],
        "height": p["height"],
        "md5": p["md5"],
        "directory": p["md5"][:2] + "/" + p["md5"][2:4],
        "image": f"{p['md5']}.{p['ext']}",
        "rating": {"s": "general", "q": "sensitive"}.get(p["rating"], "questionable"),
        "source": p["sources"][0],
        "parent_id": 0,
        "status": "active",
        "tags": html.escape(" ".join(p["tags"]), quote=True),
        "has_notes": "false",
    }


#: Safebooru's words for the fake posts' letters.
SAFE_WORDS = {"s": "general", "q": "safe", "e": "questionable"}


def safebooru_file(p: dict) -> tuple[str, str]:
    """A fake post's folder and file name on Safebooru: a numbered folder, and a name
    that is another hash than the md5 -- so the address cannot be built from the md5."""
    import hashlib

    return str(p["id"] // 100), hashlib.sha1(p["md5"].encode()).hexdigest()  # noqa: S324 -- a fake file name


def safebooru_post(p: dict) -> dict:
    folder, name = safebooru_file(p)
    host = "https://safebooru.invalid"
    return {
        "preview_url": f"{host}/thumbnails/{folder}/thumbnail_{name}.jpg",
        "file_url": f"{host}/images/{folder}/{name}.{p['ext']}",
        "directory": int(folder),
        "hash": p["md5"],
        "width": p["width"],
        "height": p["height"],
        "id": p["id"],
        "image": f"{name}.{p['ext']}",
        "change": 1795883453,
        "owner": "someone",
        "parent_id": 0,
        "rating": SAFE_WORDS[p["rating"]],
        "sample": False,
        "score": None,
        "tags": html.escape(" ".join(p["tags"]), quote=True),
        "source": p["sources"][0],
        "status": "active",
        "has_notes": False,
        "comment_count": 0,
    }


# ---------------------------------------------------------------------- handlers


def _key():
    from aiohttp import web

    return web.AppKey("api", FakeApi)


KEY = _key()


def _auth_ok(api: FakeApi, request) -> bool | None:
    """True for the right Basic credentials, False for wrong ones, None for none."""
    header = request.headers.get("Authorization")
    if not header:
        return None
    expected = "Basic " + base64.b64encode(f"{api.login}:{api.api_key}".encode()).decode()
    return header == expected


async def _handle(request):
    from aiohttp import web

    api: FakeApi = request.app[KEY]
    path = request.path
    query = dict(request.query)
    site = next((name for prefix, name in _PREFIXES if path.startswith(prefix)), "e621")
    api.requests.append((site, path, query, dict(request.headers)))
    api.methods.append(request.method)
    api.arrivals.append(time.time())
    if api.fail_next:
        status = api.fail_next.pop(0)
        headers = {"Retry-After": api.retry_after} if api.retry_after else {}
        return web.Response(
            status=status,
            text="<html><title>Busy</title></html>",
            content_type="text/html",
            headers=headers,
        )
    if api.answer_next:
        return web.json_response(api.answer_next.pop(0))
    if path in api.answers:
        return web.json_response(api.answers[path])
    if site == "web":
        return await _web(api, request, path, query)
    if request.method != "GET":
        return web.Response(status=405, text="")
    if site == "gelbooru":
        return _gelbooru(api, query)
    if site == "safebooru":
        return _safebooru(api, query)
    auth = _auth_ok(api, request)
    if auth is False:
        return web.json_response({"success": False, "reason": "invalid login"}, status=401)
    if site == "danbooru":
        return _danbooru(api, path[2:], query, auth)
    return _e621(api, path, query)


def _e621(api: FakeApi, path: str, query: dict):
    from aiohttp import web

    if path == "/posts.json":
        found = api.search(query.get("tags", "").split())
        page = api.page(found, query, 320)
        return web.json_response([e621_post(p) for p in page])
    if path == "/tags.json":
        names = [n for n in query.get("search[name]", "").split(",") if n]
        rows = [
            {
                "id": 100 + i,
                "name": n,
                "post_count": api.counts()[n],
                "category": E621_CODES[TAGS[n]] if TAGS[n] in E621_CODES else 0,
            }
            for i, n in enumerate(sorted(api.counts()))
            if n in names
        ]
        return web.json_response(rows or {"tags": []})
    if path == "/tag_aliases.json":
        wanted = set(query.get("search[consequent_name]", "").split(","))
        rows = _alias_page(api, wanted, query, 320)
        return web.json_response(rows or {"tag_aliases": []})
    if path == "/tag_implications.json":
        wanted = set(query.get("search[antecedent_name]", "").split(","))
        rows = _implication_page(api, wanted, query, 320)
        return web.json_response(rows or {"tag_implications": []})
    if path == "/pools.json":
        ids = {int(x) for x in query.get("search[id]", "").split(",") if x}
        rows = []
        if 7 in ids:
            members = [p["id"] for p in sorted(api.posts, key=lambda p: p["id"]) if 7 in p["pools"]]
            rows.append(
                {
                    "id": 7,
                    "name": "A_walk_in_the_park",
                    "created_at": "2026-01-02T03:04:05.678-05:00",
                    "updated_at": "2026-01-02T03:04:05.678-05:00",
                    "creator_id": 1,
                    "description": "Line one.\nLine two.",
                    "is_active": True,
                    "category": "series",
                    "post_ids": members + [999_999],
                }
            )
        return web.json_response(rows or {"pools": []})
    return web.json_response({"success": False}, status=404)


def _danbooru(api: FakeApi, path: str, query: dict, auth: bool | None):
    from aiohttp import web

    if path == "/profile.json":
        if not auth:
            return web.json_response({"success": False}, status=401)
        return web.json_response(
            {
                "id": api.user_id,
                "tag_query_limit": api.term_limit,
                "name": api.login,
                "level_string": "Member",
            }
        )
    if path == "/counts/posts.json":
        return web.json_response({"counts": {"posts": 5000}})
    if path == "/posts.json":
        terms = query.get("tags", "").split()
        counted = [t for t in terms if not t.lstrip("-").startswith("rating:")]
        if len(counted) > api.term_limit:
            return web.json_response(
                {
                    "success": False,
                    "error": "PostQuery::TagLimitError",
                    "message": f"You cannot search for more than {api.term_limit} tags at a time.",
                },
                status=422,
            )
        # The fake posts store e621's letters; Danbooru's g and s stand for s and q.
        mapped = []
        for term in terms:
            for theirs, ours in (("g", "s"), ("s", "q")):
                if term.lstrip("-") == f"rating:{theirs}":
                    term = term.replace(f"rating:{theirs}", f"rating:{ours}")
                    break
            mapped.append(term)
        found = api.search(mapped)
        return web.json_response([danbooru_post(p) for p in api.page(found, query, 200)])
    if path == "/tags.json":
        names = [n for n in query.get("search[name_comma]", "").split(",") if n]
        return web.json_response(
            [
                {
                    "id": 200 + i,
                    "name": n,
                    "post_count": api.counts()[n],
                    "category": DAN_CODES.get(TAGS[n], 0),
                }
                for i, n in enumerate(sorted(api.counts()))
                if n in names
            ]
        )
    if path == "/tag_aliases.json":
        wanted = set(query.get("search[consequent_name_comma]", "").split(","))
        return web.json_response(_alias_page(api, wanted, query, 1000))
    if path == "/tag_implications.json":
        wanted = set(query.get("search[antecedent_name_comma]", "").split(","))
        return web.json_response(_implication_page(api, wanted, query, 1000))
    for route, key, rows in (
        ("/wiki_pages.json", "title", api.wiki_pages),
        ("/artists.json", "name", api.artists),
    ):
        if path == route:
            wanted = set(query.get(f"search[{key}_comma]", "").split(","))
            cursor = query.get("page", "")
            found = sorted((r for r in rows if r[1] in wanted), key=lambda r: -r[0])
            if cursor.startswith("b"):
                found = [r for r in found if r[0] < int(cursor[1:])]
            return web.json_response(
                [
                    {
                        "id": i,
                        key: name,
                        "other_names": others,
                        "body": "a long page the lookup did not ask for",
                    }
                    for i, name, others in found
                ]
            )
    return web.json_response({"success": False}, status=404)


def _implication_page(api: FakeApi, wanted: set, query: dict, cap: int) -> list[dict]:
    """Implications from ``wanted`` tags, newest first, one page below any cursor."""
    rows = sorted((r for r in api.implications if r[1] in wanted), key=lambda r: -r[0])
    cursor = query.get("page", "")
    if cursor.startswith("b"):
        rows = [r for r in rows if r[0] < int(cursor[1:])]
    limit = min(int(query.get("limit", cap)), cap)
    return [
        {"id": i, "antecedent_name": a, "consequent_name": c, "status": s}
        for i, a, c, s in rows[:limit]
    ]


def _alias_page(api: FakeApi, wanted: set, query: dict, cap: int) -> list[dict]:
    """Aliases to ``wanted`` tags, newest first, one page: at most ``limit`` (capped
    as the site caps it), below a ``page=b<id>`` cursor."""
    status = query.get("search[status]")
    rows = sorted(
        (
            (i, a, c, s)
            for i, a, c, s in api.aliases
            if c in wanted and (status is None or s == status)
        ),
        key=lambda r: -r[0],
    )
    cursor = query.get("page", "")
    if cursor.startswith("b"):
        rows = [r for r in rows if r[0] < int(cursor[1:])]
    limit = min(int(query.get("limit", cap)), cap)
    return [
        {"id": i, "antecedent_name": a, "consequent_name": c, "status": s}
        for i, a, c, s in rows[:limit]
    ]


_PREFIXES = (("/d/", "danbooru"), ("/g/", "gelbooru"), ("/sb/", "safebooru"), ("/web/", "web"))


def _safebooru(api: FakeApi, query: dict):
    """As Safebooru answers: no account; a JSON list, or no body when nothing matched;
    the total only as XML; the tag lookup only as XML, one name a request."""
    from aiohttp import web

    kind = query.get("s")
    if kind == "post":
        found = api.search(query.get("tags", "").split(), rating_words=True, words=SAFE_WORDS)
        limit = min(int(query.get("limit", 100)), 1000)
        if "json" not in query:
            page = "" if limit == 0 else "".join(f'<post id="{p["id"]}"/>' for p in found[:limit])
            body = f'<?xml version="1.0" encoding="UTF-8"?><posts count="{len(found)}" offset="0">{page}</posts>'
            return web.Response(text=body, content_type="text/xml")
        page = found[:limit]
        if not page:
            return web.Response(text="", content_type="application/json")
        return web.json_response([safebooru_post(p) for p in page])
    if kind == "tag":
        name = query.get("name", "")
        rows = "".join(
            f'<tag type="0" count="{n}" name="{html.escape(t, quote=True)}" ambiguous="false" id="1"/>'
            for t, n in api.counts().items()
            if t == name
        )
        body = f'<?xml version="1.0" encoding="UTF-8"?><tags type="array">{rows}</tags>'
        return web.Response(text=body, content_type="text/xml")
    return web.Response(status=404, text="")


def _gelbooru(api: FakeApi, query: dict):
    from aiohttp import web

    if query.get("user_id") != str(api.user_id) or query.get("api_key") != api.api_key:
        return web.Response(status=401, text="")
    kind = query.get("s")
    if kind == "post":
        terms = query.get("tags", "").split()
        found = api.search(terms, rating_words=True)
        limit = min(int(query.get("limit", 100)), 100)
        attrs = {"limit": limit, "offset": 0, "count": len(found)}
        if limit == 0:
            return web.json_response({"@attributes": {**attrs, "count": 9000}})
        page = found[:limit]
        if not page:
            return web.json_response({"@attributes": attrs})
        return web.json_response({"@attributes": attrs, "post": [gelbooru_post(p) for p in page]})
    if kind == "tag":
        names = query.get("names", "").split(" ")
        rows = [
            {
                "id": 300 + i,
                "name": html.escape(n, quote=True),
                "count": api.counts()[n],
                "type": GEL_TYPES.get(TAGS[n], 0),
                "ambiguous": 0,
            }
            for i, n in enumerate(sorted(api.counts()))
            if n in names
        ]
        return web.json_response({"@attributes": {"count": len(rows)}, "tag": rows})
    return web.Response(status=200, text="Too deep! Pull it back some.", content_type="text/html")


async def _web(api: FakeApi, request, path: str, query: dict):
    """A booru with web pages and no API that searches: a page of links to posts, and a
    lookup that reads the ids it is asked for from the request's body."""
    from aiohttp import web

    if path == "/web/list":
        found = api.search(query.get("tags", "").split())
        if "offset" in query:  # paged by offset, in an order that is not the ids'
            start, size = int(query["offset"]), min(int(query.get("limit", 10)), 10)
            page = sorted(found, key=lambda p: p["md5"])[start : start + size]
        else:
            page = api.page(found, query, 10)
        links = "".join(
            f'<li><a class="thumb" href="/web/view/{p["id"]}">post</a></li>' for p in page
        )
        return web.Response(
            text=f"<html><title>Posts</title><ul>{links}</ul></html>", content_type="text/html"
        )
    if path == "/web/token":
        form = dict(await request.post())
        api.posted.append(form)
        return web.json_response({"access_token": "tok-3f9a7c21e5b8", "expires_in": 3600})
    if path == "/web/address":
        # Where a post's file is, by the site's own name for the post, for a token: an
        # address that works once.
        if request.headers.get("Authorization") != "Bearer tok-3f9a7c21e5b8":
            return web.json_response({"error": "No token"}, status=401)
        post_id = int(query["key"].removeprefix("w-"), 16)
        ticket = f"once-{len(api.tickets) + len(api.requests)}"
        api.tickets.add(ticket)
        origin = str(request.url.origin())
        if query.get("size") == "small":
            return web.json_response({"src": f"{origin}/web/files/{post_id}?t={ticket}&small=1"})
        return web.json_response({"src": f"{origin}/web/files/{post_id}?t={ticket}"})
    if path.startswith("/web/files/"):
        if query.get("t") not in api.tickets:
            return web.Response(status=403, text="")
        api.tickets.discard(query["t"])
        post = next(p for p in api.posts if p["id"] == int(path.rsplit("/", 1)[1]))
        # Not the bytes the post's md5 is of: this site publishes no hash of a file.
        body = b"small" if "small" in query else b"web-" + original_bytes(post["id"], post["size"])
        return web.Response(body=body, content_type="application/octet-stream")
    if path == "/web/lookup":
        if request.method != "POST":
            return web.json_response({"error": "No request was read"})
        asked = await request.json()
        api.posted.append(asked)
        by_id = {p["id"]: p for p in api.posts}
        return web.json_response(
            {
                "posts": [
                    {
                        "id": p["id"],
                        "md5": p["md5"],
                        "ext": p["ext"],
                        "rating": p["rating"],
                        "score": p["score"],
                        "width": p["width"],
                        "height": p["height"],
                        "tags": " ".join(p["tags"]),
                        "title": f"Picture {p['id']}",
                        "by": {"name": p["tags"][-1] if p["tags"] else None},
                        "key": f"w-{p['id']:x}",
                    }
                    for p in (by_id[i] for i in asked["ids"] if i in by_id)
                ]
            }
        )
    if path == "/web/tags":
        # The tags asked for by name, paged by an offset the answer gives: in the order of
        # their names, which is not their ids'.
        names = set(query.get("names", "").split())
        rows = [
            {"id": 900 - i, "name": n, "count": api.counts()[n]}
            for i, n in enumerate(sorted(api.counts()))
            if n in names
        ]
        try:
            start = int(query.get("offset") or 0)
        except ValueError:
            return web.json_response({"error": "offset is a number"}, status=400)
        size = int(query.get("limit", 3))
        return web.json_response(
            {
                "tags": rows[start : start + size],
                "next": start + size,
                "more": start + size < len(rows),
            }
        )
    if path == "/web/encoded":
        # An older site's page: in the character set its answer names, or, with
        # ``declared``, one the page names at its top only.
        if "declared" in query:
            page = '<html><head><meta charset="Shift_JIS"><title>森の写真</title></head></html>'
            return web.Response(
                body=page.encode("shift_jis"), headers={"Content-Type": "text/html"}
            )
        return web.Response(
            body="<title>Café au lait</title>".encode("cp1252"),
            headers={"Content-Type": "text/html; charset=windows-1252"},
        )
    return web.Response(status=404, text="")


_WEB_LINK = re.compile(r'href="/web/view/(\d+)"')


async def web_request(client, endpoint, params):
    """The stand-in's ``api_request``: read a page of the list for its posts' ids, then
    ask for those posts in a request's body. Both go through ``client.request``."""
    page = await client.request("/list", params, text=True)
    ids = [int(found) for found in _WEB_LINK.findall(page)]
    if not ids:
        return {"posts": []}
    return await client.request(endpoint.path, method="POST", body={"ids": ids})


async def web_request_by_offset(client, endpoint, params):
    """The same, for the list paged by offset: the answer says where the next page starts."""
    at = int(params.get("offset") or 0)
    page = await client.request("/list", {**params, "offset": at}, text=True)
    ids = [int(found) for found in _WEB_LINK.findall(page)]
    if not ids:
        return {"posts": [], "more": False}
    answer = await client.request(endpoint.path, method="POST", body={"ids": ids})
    return {**answer, "next": at + len(ids), "more": len(ids) == int(params["limit"])}


async def web_file_address(client, ask):
    """Where a post's file is: asked of the site by its own name for the post, which
    the database keeps in an extra table, since no column holds it."""

    async def token():
        answer = await client.request(
            "/token", method="POST", form={"grant_type": "client_credentials"}
        )
        client.keep_secret(answer["access_token"])
        return answer["access_token"]

    bearer = {"Authorization": "Bearer " + await client.once("token", token)}
    info = ask.table("post_info")
    key = info.filter(info["id"] == ask.post["id"])["key"][0]
    params = {"key": key, **({"size": "small"} if ask.variant != "original" else {})}
    answer = await client.request("/address", params, headers=bearer)
    return answer["src"]


#: The stand-in's title, author and own name for each post: read from a fetch's posts.
WEB_POST_INFO = {
    "columns": {
        "id": {"sources": ["id"], "type": "int"},
        "title": {"sources": ["title"]},
        "author": {"sources": ["author"]},
        "key": {"sources": ["key"]},
    },
    "posts": {"id": "id", "title": "title", "author": "by.name", "key": "key"},
}


def web_site(base: str, request=web_request, paging=None, file_address=None):
    """The site of the stand-in at ``/web``: a profile like any other, and one hook."""
    from boorulab.sites import Site
    from boorulab.sites.api import ApiSpec, ApiTags, PostsEndpoint, api_field
    from boorulab.sites.base import Cdn, UrlRule

    return Site(
        name="webbooru",
        title="Web booru",
        api=ApiSpec(
            base_url=base + "/web",
            keys=False,
            rate=10.0,
            posts=PostsEndpoint(
                path="/lookup",
                items="posts",
                limit=10,
                **({"paging": paging} if paging is not None else {}),
                columns={
                    "id": api_field("id", "int"),
                    "md5": api_field("md5"),
                    "file_ext": api_field("ext"),
                    "rating": api_field("rating", "rating"),
                    "score": api_field("score", "int"),
                    "image_width": api_field("width", "int"),
                    "image_height": api_field("height", "int"),
                },
                tags=ApiTags(path="tags", sep=" "),
            ),
        ),
        ratings=(("s", "safe"), ("q", "questionable")),
        tag_categories=((0, "general"),),
        tag_order=("general",),
        media_by_ext={"png": "image", "jpg": "image"},
        cdn=Cdn(
            base_url="https://files.webbooru.example",
            variants={
                # No file is checked against the md5: with file_address, it is not the file's.
                "original": UrlRule(
                    url="{base_url}/{md5}.{file_ext}", verify_size=file_address is None
                ),
                "small": UrlRule(url="{base_url}/s/{md5}.jpg", ext="jpg", verify_size=False),
            },
            thumbnail="small",
        ),
        post_page="https://webbooru.example/view/{id}",
        api_request=request,
        file_address=file_address,
    )


class ApiServer:
    """Runs :class:`FakeApi` on a loopback port until stopped."""

    def __init__(self, api: FakeApi) -> None:
        self.api = api
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self.port = 0

    def __enter__(self) -> FakeApi:
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=30):
            raise RuntimeError("fake API did not start")
        self.api.base = f"http://127.0.0.1:{self.port}"
        return self.api

    def __exit__(self, *exc) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _serve(self) -> None:
        from aiohttp import web

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        app = web.Application()
        app[KEY] = self.api
        app.router.add_route("*", "/{tail:.*}", _handle)
        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", 0)
        loop.run_until_complete(site.start())
        self.port = site._server.sockets[0].getsockname()[1]
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(runner.cleanup())
            loop.close()


def local_site(site, base: str, *, rate: float = 10.0):
    """``site`` with its API pointed at the fake server (and allowed to go fast)."""
    api = site.api.model_copy(update={"base_url": base, "rate": rate})
    return site.replace(api=api.model_dump())
