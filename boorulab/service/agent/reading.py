"""The tools that only read: sources, search syntax, counts, posts, tags, statistics,
prompt checks, comparisons and collections.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
import logging
import re

if TYPE_CHECKING:
    from .. import Service
from .registry import ToolContext, tool
from .inputs import (
    CompareIn,
    CountIn,
    DbIn,
    FindIn,
    FindTagsIn,
    NoIn,
    PostIn,
    PromptIn,
    SearchIn,
    TagsIn,
)
from .answers import (
    LIVE_TOOLS,
    _database_only,
    _live,
    _post,
    _query,
    _read,
    _total_size,
    _with_notes,
)


log = logging.getLogger(__name__)


@tool("sources", NoIn, title="Databases and sites")
def _sources(svc: Service, args: NoIn, ctx: ToolContext) -> dict[str, Any]:
    """What can be searched: the databases on this computer, each a site's catalogue
    (or the part of it built into it: posts says how many it holds) offline and answering
    at once, and the live sources, a site's API read a page at a time. Start here."""
    from ..databases import posts_held

    info = svc.call("info")
    databases = []
    for d in info.get("databases", []):
        if d.get("built") and d.get("posts") is None:  # not opened yet: its files say
            d = {**d, "posts": posts_held(d["root"])}
        databases.append(
            {k: d[k] for k in ("name", "site", "posts", "built") if d.get(k) is not None}
        )
    out = {
        "databases": databases,
        "default": info.get("default_db"),
        "live": [
            {
                "name": s["name"],
                "site": s["site"],
                "needs_key": s["requires_auth"],
                "has_key": s["has_key"],
            }
            for s in info.get("live", [])
        ],
    }
    return _with_notes(
        out,
        [
            "a database answers every tool, from the posts it holds -- a database may hold "
            f"only part of its site; a live source answers {LIVE_TOOLS} only"
        ],
    )


@tool("search_syntax", DbIn, title="How to write a search")
def _search_syntax(svc: Service, args: DbIn, ctx: ToolContext) -> dict[str, Any]:
    """How to write a search for a database's site: its rating words, tag categories,
    metatags, sort orders, shaping steps (the best 10% by score, at most 3 per artist),
    and the search aliases set for it (a word standing for other terms)."""
    from ... import syntax

    site = svc.site(args.db)
    return {
        "site": site.name,
        "terms": "tag requires it; -tag leaves it out; ~a ~b requires either; * is a "
        "wildcard; a filter can be written by its name, name:value; a shaping step is "
        "written name:value for its first setting (top_percent:0.1) or "
        "name:setting=value;setting=value (limit_per:group=artist;n=3), and runs after "
        "the filters, in the order written",
        "ratings": [{"name": site.rating_name(c), "letter": c} for c in site.rating_codes()],
        "categories": [site.category_names()[c] for c in sorted(site.category_names())],
        "metatags": [{k: v for k, v in m.items() if k != "fields" and v} for m in syntax.catalog()],
        "orders": [f"order:{word}" for word in syntax.ORDERS],
        "steps": _steps(),
        "aliases": dict(svc.aliases(args.db)),
    }


def _steps() -> list[dict[str, Any]]:
    """The shaping steps a search can end with, each with how it is written and its
    settings: every one registered, an extension's too."""
    from ...shaping import SHAPERS

    steps = []
    for spec in SHAPERS:
        settings = {}
        for key, field in spec.fields.items():
            setting = {"default": field.default, "help": field.help or field.label}
            if getattr(field, "choices", None):
                setting["choices"] = list(field.choices)
            settings[key] = {k: v for k, v in setting.items() if v not in (None, "")}
        written = ";".join(f"{k}={s['default']}" for k, s in settings.items() if "default" in s)
        step = {"name": spec.name, "help": spec.help, "write": f"{spec.name}:{written}"}
        if spec.needs:
            step["needs"] = sorted(spec.needs)
        steps.append({**step, "settings": settings})
    return steps


@tool("count_posts", CountIn, title="Count posts")
def _count_posts(svc: Service, args: CountIn, ctx: ToolContext) -> dict[str, Any]:
    """How many posts match a search, of how many in the database: answered from the
    whole catalogue in a moment. With explain, what each filter step removed."""
    _database_only(args.db, "counting")
    query, notes = _query(svc, args.db, args.search)
    counted = svc.call("count", {"db": args.db, "query": query})
    notes += [
        d.get("message", str(d)) if isinstance(d, dict) else str(d)
        for d in counted.get("diagnostics") or []
    ]
    out = {"count": counted["count"], "of": counted["total"], "search": args.search}
    if args.explain:
        steps = svc.call("explain", {"db": args.db, "query": query})["steps"]
        out["steps"] = [
            {"step": s["description"], "left": s["rows"], "removed": s["removed"]} for s in steps
        ]
    return _with_notes(out, notes)


@tool("find_posts", FindIn, title="Find posts", open_world=True)
def _find_posts(svc: Service, args: FindIn, ctx: ToolContext) -> dict[str, Any]:
    """Posts matching a search, in its order (order:score, order:date…; newest first
    when none): id, rating, score, favourites, media, file type, size, date and page
    link, and their tags if asked. A live source reads the site's API."""
    asked = {"db": args.db, "text": args.search, "offset": args.offset, "limit": args.limit}
    if not _live(args.db):  # a database keeps its posts by score; a site gives the newest
        asked["order"] = "newest"
    found = svc.call("select", asked)
    posts = [_post(row) for row in found["posts"]]
    if args.tags and posts:
        texts = svc.call(
            "post_texts",
            {
                "db": args.db,
                "ids": [p["id"] for p in posts],
                "options": {"replace_underscores": False},
            },
        )
        by_id = {t["id"]: t["text"] for t in texts["texts"]}
        for post in posts:
            post["tags"] = by_id.get(post["id"], "")
    out: dict[str, Any] = {"posts": posts}
    notes = list(found.get("notes") or [])
    if found.get("count") is not None:
        out["count"] = found["count"]
        out["more"] = args.offset + len(posts) < found["count"]
    elif not posts and not args.offset:
        notes.append(
            "the site gave no posts: it has none for this search, or a tag is not one of "
            "its -- a live source does not check a tag's spelling (find_tags on a database "
            "of the site does)"
        )
    return _with_notes(out, notes)


@tool("get_post", PostIn, title="One post", open_world=True)
def _get_post(svc: Service, args: PostIn, ctx: ToolContext) -> dict[str, Any]:
    """One post in full: rating, score, size, date, its tags by category, pools, sources,
    parent, and links to its page and file."""
    row = svc.call("post", {"db": args.db, "id": args.id})
    out = _post(row)
    out.update(
        {
            k: row[k]
            for k in ("up_score", "down_score", "parent_id", "duration")
            if row.get(k) is not None
        }
    )
    out["tags"] = {group["category"]: " ".join(group["tags"]) for group in row.get("tags", [])}
    if row.get("pools"):
        out["pools"] = row["pools"]
    if row.get("source"):
        out["sources"] = row["source"]
    if row.get("file"):
        out["file"] = row["file"]
    return out


@tool("top_tags", TagsIn, title="Most common tags")
def _top_tags(svc: Service, args: TagsIn, ctx: ToolContext) -> dict[str, Any]:
    """The tags most common among a search's posts, with how many posts carry each and
    what share of the search that is."""
    _database_only(args.db, "counting tags")
    query, notes = _query(svc, args.db, args.search)
    out = svc.call(
        "tags", {"db": args.db, "query": query, "limit": args.limit, "category": args.category}
    )
    result = {
        "posts": out["posts"],
        "tags": [
            {
                "name": t["name"],
                "category": t["category"],
                "posts": t["count"],
                "share": f"{t['share']:.1%}",
            }
            for t in out["tags"]
        ],
    }
    return _with_notes(result, notes + _sampled(out))


def _sampled(out: dict[str, Any]) -> list[str]:
    """What to say of tags counted on a sample: a tag's posts are the sample's."""
    sampled, posts = out.get("sampled"), out.get("posts")
    if not sampled or posts is None or sampled >= posts:
        return []
    return [
        f"counted on a sample of {sampled:,} of the search's {posts:,} posts: each "
        "tag's posts are those in the sample, its share is of the sample"
    ]


@tool("related_tags", TagsIn, title="Tags that go with a search")
def _related_tags(svc: Service, args: TagsIn, ctx: ToolContext) -> dict[str, Any]:
    """Tags that go with a search: common among its posts and much more so than across
    the site (lift: how many times more often), best first. For finding what else to
    search for, or what a tag is about. A large search is counted on a sample of it."""
    _database_only(args.db, "related tags")
    query, notes = _query(svc, args.db, args.search)
    out = svc.call(
        "related", {"db": args.db, "query": query, "limit": args.limit, "category": args.category}
    )
    return _with_notes(
        {
            "posts": out["posts"],
            "tags": [
                {
                    "name": t["name"],
                    "category": t["category"],
                    "posts": t["count"],
                    "share": f"{t['share']:.1%}",
                    "lift": round(t["lift"], 1),
                }
                for t in out["tags"]
            ],
        },
        notes + _sampled(out),
    )


@tool("describe_posts", SearchIn, title="What a search holds")
def _describe_posts(svc: Service, args: SearchIn, ctx: ToolContext) -> dict[str, Any]:
    """What a search's posts are made of: ratings, media, file types, years, score bands
    and their total size."""
    _database_only(args.db, "describing posts")
    query, notes = _query(svc, args.db, args.search)
    out = svc.call("stats", {"db": args.db, "query": query})
    # Empty bands say nothing a reader needs.
    result = {
        k: ([b for b in v if b.get("count")] if isinstance(v, list) else v)
        for k, v in out.items()
        if k not in ("bytes", "unsized")
    }
    result["size"] = _total_size(out)
    return _with_notes(result, notes)


@tool("find_tags", FindTagsIn, title="Look up tags")
def _find_tags(svc: Service, args: FindTagsIn, ctx: ToolContext) -> dict[str, Any]:
    """Tags by name: those whose name holds the text, most used first, with their
    category and post count; and, for a whole name, the tag it is now (an old name is
    followed) with its other old names. A name that is no tag gets close spellings."""
    _database_only(args.db, "looking up tags")
    needle = "_".join(args.text.strip().split())
    found = svc.call("suggest", {"db": args.db, "needle": needle, "limit": args.limit})
    out: dict[str, Any] = {
        "tags": [
            {"name": t["name"], "category": t.get("category"), "posts": t.get("post_count")}
            for t in found
        ]
    }
    from .. import ServiceError

    try:
        exact = svc.call("tag", {"db": args.db, "name": needle})
    except ServiceError as exc:  # a source that cannot say: the partial matches stand
        log.debug("no exact tag for %r: %s", needle, exc)
        exact = None
    if exact and exact.get("known"):
        out["exact"] = {
            k: exact[k]
            for k in ("name", "category", "post_count", "old_names")
            if exact.get(k) is not None
        }
        if exact.get("asked"):
            out["exact"]["asked_as"] = exact["asked"]
        if exact.get("slip_for"):
            out["exact"]["maybe_meant"] = [s["name"] for s in exact["slip_for"]]
            return _with_notes(
                out, [_slip_note(exact["name"], exact["post_count"], exact["slip_for"])]
            )
    elif exact and not out["tags"] and exact.get("suggestions"):
        out["did_you_mean"] = [s["name"] for s in exact["suggestions"][:5]]
    return out


def _slip_note(name: str, count: int, slips: list[dict[str, Any]]) -> str:
    """What to say of a rare tag that reads as a slip for a tag used far more."""
    meant = " or ".join(f"{s['name']} ({s['post_count']:,} posts)" for s in slips)
    posts = "1 post" if count == 1 else f"{count:,} posts"
    return f"{name} is a tag on {posts}; {meant} may be what was meant"


@tool("check_prompt", PromptIn, title="Check a prompt's tags")
def _check_prompt(svc: Service, args: PromptIn, ctx: ToolContext) -> dict[str, Any]:
    """Check a prompt's tags against a site's: unknown ones with suggestions, old names
    with the tag they became, rare ones (with the far more used tag one may be a slip
    for, if any), repeats. Only the tags with something to say are listed. Keywords
    such as BREAK are not tags, and pass; so do LoRAs (<lora:...>) and embeddings in a1111
    and prompt_control prompts. ComfyUI's own syntax reads <lora:...> as words: there a
    LoRA is loaded with a LoRA node, and the answer's notes say so."""
    _database_only(args.db, "checking a prompt")
    # ComfyUI's own prompts read <lora:...> as words, which made it an unknown tag: a
    # prompt that has one is written for a syntax that loads it.
    network = None if args.syntax else _NETWORK.search(args.text)
    syntax = args.syntax or ("a1111" if network else "comfyui")
    out = svc.call("prompt_check", {"db": args.db, "text": args.text, "syntax": syntax})
    issues = []
    for term in out.get("terms", []):
        if term.get("kind", "tag") != "tag" or not (
            term.get("problem")
            or term.get("rare")
            or term.get("duplicate")
            or term.get("known") is False
        ):
            continue
        issue = {
            k: term[k] for k in ("text", "problem", "alias_of", "meant", "category") if term.get(k)
        }
        issue["posts"] = term.get("post_count")
        for flag in ("rare", "duplicate"):
            if term.get(flag):
                issue[flag] = True
        if term.get("suggestions"):
            issue["suggestions"] = [
                s["name"] if isinstance(s, dict) else s for s in term["suggestions"][:5]
            ]
        issues.append(issue)
    said = {"ok": out.get("ok"), "summary": out.get("summary"), "issues": issues}
    if network:
        said["notes"] = [
            f"read as an a1111 prompt, as it has {network.group(0)}; with syntax=comfyui, "
            "ComfyUI's own reading, that is words and not a LoRA"
        ]
    elif words := _words_not_networks(syntax, args.text):
        said["notes"] = [
            f"{syntax} reads {words} as words, not as a LoRA or an embedding: in ComfyUI a "
            "LoRA is loaded with a LoRA node (LoraLoader), not from the prompt; a1111 and "
            "prompt_control read <lora:...> in the prompt"
        ]
    return said


def _words_not_networks(syntax: str, text: str) -> str | None:
    """The first <name:...> in ``text`` when ``syntax`` reads it as words, as ComfyUI's
    own encoders do: a LoRA written there loads nothing. Asked after prompt_check, which
    refuses a syntax there is none of."""
    from ...prompts import get_syntax

    found = _NETWORK.search(text)
    return found.group(0) if found and not get_syntax(syntax).networks else None


#: A network in a prompt, as a1111 and prompt_control load one: <lora:name:0.8>.
_NETWORK = re.compile(r"<[A-Za-z][\w-]*:[^<>]+>")


@tool("compare_databases", CompareIn, title="Compare databases")
def _compare_databases(svc: Service, args: CompareIn, ctx: ToolContext) -> dict[str, Any]:
    """One search on several databases at once: how many posts each holds, with what
    each site made of the search (a tag it lacks, an old name it followed), and how many
    distinct images they hold together (the same image on two sites, by md5, counts
    once)."""
    home, *others = args.dbs
    for db in args.dbs:
        _database_only(db, "comparing")
    query, notes, text = _read(svc, home, args.search)
    out = svc.call("multi_counts", {"db": home, "dbs": others, "query": query, "text": text})
    keep = ("db", "site", "count", "total", "notes")
    if out.get("combined") is None:
        notes.append(
            "distinct_images is not counted: a database selects too many posts to compare "
            "image by image; each database's count stands"
        )
    return _with_notes(
        {
            "databases": [
                {k: s[k] for k in keep if s.get(k) not in (None, [], "")} for s in out["sites"]
            ],
            "distinct_images": out.get("combined"),
        },
        notes,
    )


@tool("collections", DbIn, title="Saved collections")
def _collections(svc: Service, args: DbIn, ctx: ToolContext) -> dict[str, Any]:
    """The collections kept beside a database: named sets of batches, each a search
    saved into its own folder, that run again to bring the folders up to date."""
    _database_only(args.db, "collections")
    out = svc.call("profiles", {"db": args.db})
    return {
        "collections": [
            {k: p[k] for k in ("name", "description", "batches", "output_dir", "error") if p.get(k)}
            for p in out["profiles"]
        ]
    }
