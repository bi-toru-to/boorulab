"""Searching a database: what a search screen is built from, reading search text, counts,
the funnel, pages of posts, one post in full, tag counts, related tags, statistics and
autocomplete.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable
import polars as pl
from ...errors import ConfigError, PoolsNotBuiltError
from ...operations import jsonable, operation

if TYPE_CHECKING:
    from .. import Service
    from ...options.query import QueryBase
    from ...registry import FilterSpec
from ..rows import post_rows  # noqa: F401 -- also where it always was
from .args import DbArgs, PageArgs, PostArgs, QueryArgs, SuggestArgs, TagArgs, TextArgs
from ...i18n import msg


#: The "+ Filter" menu's groups, in order, and how a filter is placed in one: a
#: filter class may set ``group`` itself; otherwise the first rule matching its name.
FILTER_GROUPS: list[tuple[str, str, Callable[[str], bool]]] = [
    ("tags", "Tags", lambda n: n in {"require", "exclude", "min_tags", "max_tags"}),
    (
        "rating",
        "Rating and media",
        lambda n: n in {"ratings", "media", "extensions", "exclude_extensions"},
    ),
    (
        "score",
        "Score and popularity",
        lambda n: any(k in n for k in ("score", "fav_count", "up_ratio")),
    ),
    (
        "size",
        "Size and shape",
        lambda n: any(
            k in n for k in ("area", "aspect", "width", "height", "file_size", "duration")
        ),
    ),
    ("dates", "Dates", lambda n: "date" in n),
    ("pools", "Pools", lambda n: n in {"pools", "not_in_pools", "in_pool"}),
    ("status", "Status", lambda n: n.startswith(("exclude_", "has_"))),
    ("posts", "Particular posts", lambda n: n.endswith("_ids")),
]


def filter_group(spec: FilterSpec) -> str:
    own = getattr(spec, "group", None)
    if own:
        return own
    return next((key for key, _, rule in FILTER_GROUPS if rule(spec.name)), "other")


def _type_name(annotation: Any) -> str:
    from ..._registry import plain_annotation

    return {
        int: "int",
        float: "float",
        bool: "bool",
        str: "str",
        frozenset: "set",
        tuple: "list",
    }.get(plain_annotation(annotation), "query")


def _pool_values(
    svc: Service, db: str | None, spec: Any, site: Any, choices: dict[str, Any]
) -> list[str] | None:
    """The fixed values a pool criterion takes, for the guide to show as values rather
    than words: yes or no, the site's ratings, the media kinds, the pool categories
    this database has. None for one that takes anything."""
    if spec.field.annotation is bool:
        return ["true", "false"]
    if spec.name == "dominant_rating":
        return choices["ratings"]
    if spec.name == "dominant_media":
        return [m for m in choices["media"] if m != "other"]
    if spec.name == "categories":
        found = svc.workspace(db).pools.frame.get_column("category").drop_nulls().unique()
        return sorted(found.to_list())
    return None


def _example(examples: tuple) -> str | None:
    """A field's first example as it is typed: a list's items joined by commas."""
    if not examples:
        return None
    first = examples[0]
    return (
        ", ".join(map(str, first))
        if isinstance(first, (tuple, list, set, frozenset))
        else str(first)
    )


@operation("catalog", DbArgs, group="query", words=True)
def _catalog(svc: Service, args: DbArgs) -> dict[str, Any]:
    """Everything a search screen is built from: the site's ratings and categories,
    every filter with its widget, group and help, the metatags, sorts and shaping
    steps. Read from the registries, so what an extension adds appears here."""
    from typing import get_args

    from ... import syntax
    from ...options.query import SortBy
    from ...registry import POOL, POST, REGISTRY, schema_rows
    from ...shaping import GROUPINGS, SHAPERS

    site = svc.site(args.db)
    live = (args.db or "").startswith("live:")
    # Pools are a database's own, and not every site has them: without them the app
    # offers no pool filter, metatag or order, rather than offer one that cannot work.
    has_pools = not live and svc.workspace(args.db).paths.pools.exists()
    choices = {
        "ratings": [site.rating_name(c) for c in site.rating_codes()],
        "media": ["image", "animation", "video", "flash", "other"],
        "extensions": svc.extensions_of(args.db),
        "exclude_extensions": svc.extensions_of(args.db),
    }
    filters = []
    for row, spec in zip(schema_rows(POST), REGISTRY.for_entity(POST), strict=True):
        if not has_pools and filter_group(spec) == "pools":
            continue
        f = spec.field
        filters.append(
            {
                **row,
                "group": filter_group(spec),
                "type": _type_name(f.annotation),
                "default": jsonable(f.default),
                "ge": f.ge,
                "le": f.le,
                "gt": f.gt,
                "lt": f.lt,
                "examples": jsonable(list(f.examples)),
                "choices": choices.get(spec.name),
            }
        )
    # A grouping is picked from the site's: its tag categories as well as year, rating...
    from ...shaping import site_groupings

    grouping_names = [*GROUPINGS.names(), *site_groupings(site)]
    shapers = [
        {
            "name": s.name,
            "label": s.label or s.name,
            "help": s.help,
            "fields": [
                {
                    "name": key,
                    "label": fs.label or key,
                    "help": fs.help,
                    "type": _type_name(fs.annotation),
                    "default": jsonable(fs.default),
                    "widget": fs.widget,
                    "ge": fs.ge,
                    "le": fs.le,
                    "choices": grouping_names
                    if fs.widget == "grouping"
                    else jsonable(list(fs.choices)) or None,
                }
                for key, fs in s.fields.items()
            ],
        }
        for s in SHAPERS
        if has_pools or "pools" not in s.needs
    ]
    words = {sort: word for word, sort in syntax.ORDERS.items()}
    from ...attributes import attribute_rows
    from ...options import DownloadOptions, ImagePolicy, ReportOptions, TagFileOptions
    from ...combine import combine_rows
    from ...prefer import prefer_rows
    from ...contribution_points import point_rows
    from ...suggest import suggester_rows
    from ...file_handlers import handler_rows
    from ...runner import describe_stages
    from ...tagfiles import tag_op_rows
    from ...template import filter_rows

    return {
        "db": svc.db_name(args.db),
        "site": {
            "name": site.name,
            "title": site.title or site.name,
            "ratings": [{"code": c, "name": site.rating_name(c)} for c in site.rating_codes()],
            "categories": [
                {"code": code, "name": name} for code, name in sorted(site.category_names().items())
            ],
            "tag_order": list(site.tag_order),
            "variants": list(site.cdn.variants),
            "embedding": site.cdn.embedding,
            "thumbnails": site.cdn.thumbnail is not None,
        },
        "filters": filters,
        "groups": [{"key": k, "label": label} for k, label, _ in FILTER_GROUPS]
        + [{"key": "other", "label": "Other"}],
        "metatags": [m for m in syntax.catalog() if has_pools or m["name"] != "pool"],
        "sorts": [
            {"value": s, "label": s.replace("_", " "), "word": words.get(s, s)}
            for s in get_args(SortBy)
            if has_pools or s != "pool_order"
        ],
        "has_pools": has_pools,
        # What a pool search can say, for the guide beside "In a pool matching".
        "pool_filters": [
            {
                "name": spec.name,
                "label": spec.field.label or spec.name,
                "help": spec.field.help or "",
                "example": _example(spec.field.examples),
                "values": _pool_values(svc, args.db, spec, site, choices),
            }
            for spec in REGISTRY.for_entity(POOL)
        ]
        if has_pools
        else [],
        "shapers": shapers,
        "groupings": [{"name": g.name, "label": g.label or g.name} for g in GROUPINGS],
        # Whose post a picture on several searched databases is: + Sites' menu.
        "prefer": prefer_rows(),
        # Which pictures a several-database search shows: + Sites' choices.
        "combine": combine_rows(),
        "total": None if live else svc.workspace(args.db).total_posts(),
        "live": live,
        # For the Save dialog: what a name template may use, and every option's help.
        "attributes": jsonable(attribute_rows("post", site=site)),
        "template_filters": jsonable(filter_rows()),
        # The steps a tag file can add, the extensions' among them.
        "tag_ops": jsonable(tag_op_rows()),
        # What else a save can do: further steps, and code that makes some files'
        # outputs in place of libvips or a copy -- registered by recipes and extensions.
        "stages": jsonable([s for s in describe_stages() if not s["profile_field"]]),
        "file_handlers": jsonable(handler_rows()),
        # Registries extensions opened for each other, with what each holds.
        "points": jsonable(point_rows()),
        "suggesters": suggester_rows(),
        "save_options": {
            "tag_files": TagFileOptions.model_json_schema(),
            "images": ImagePolicy.model_json_schema(),
            "reports": ReportOptions.model_json_schema(),
            "download": DownloadOptions.model_json_schema(),
        },
    }


@operation("parse", TextArgs, group="query", light=True)
def _parse(svc: Service, args: TextArgs) -> dict[str, Any]:
    """Read booru search text into a query, with the terms it understood (chips) and
    anything it could not use. Never fails on what was typed."""
    from ... import syntax

    return jsonable(syntax.parse(args.text, svc.site(args.db), svc.aliases(args.db)).as_dict())


@operation("format", QueryArgs, group="query", light=True)
def _format(svc: Service, args: QueryArgs) -> dict[str, Any]:
    """Write a query as search text, then read it back: the text and its chips."""
    from ... import syntax

    site = svc.site(args.db)
    query = svc.query(args, own=True)  # the search's own terms, not the settings'
    try:
        text = syntax.format(query, site)
    except ConfigError as exc:
        return {
            "text": None,
            "query": jsonable(_data(query)),
            "terms": [],
            "problems": [
                {
                    "term": "",
                    "message": str(exc),
                    "severity": "info",
                    "field_path": list(exc.field_path),
                }
            ],
            "ok": True,
        }
    return jsonable(syntax.parse(text, site).as_dict())


def _data(query: QueryBase) -> dict[str, Any]:
    from ...options.query import query_data

    return query_data(query)


@operation("count", QueryArgs, group="query")
def _count(svc: Service, args: QueryArgs) -> dict[str, Any]:
    """How many posts a query selects, of how many, and what is worth saying about it."""
    ws = svc.workspace(args.db)
    query = svc.query(args)
    return {
        "count": ws.count(query),
        "total": ws.total_posts(),
        "diagnostics": [d.as_dict() for d in ws.diagnose(query)],
    }


@operation("explain", QueryArgs, group="query")
def _explain(svc: Service, args: QueryArgs) -> dict[str, Any]:
    """What each filter step removes, measured: the funnel."""
    ws = svc.workspace(args.db)
    return {"steps": jsonable(ws.explain(svc.query(args)))}


@operation("page", PageArgs, group="query")
def _page(svc: Service, args: PageArgs) -> dict[str, Any]:
    """One page of a query's posts, in its order, with thumbnail and page links."""
    ws = svc.workspace(args.db)
    page = ws.page(svc.query(args), args.offset, args.limit)
    site = ws.site
    referrer = {"open": "", "referrer": "origin", "never": ""}.get(site.cdn.embedding, "")
    return {
        "posts": post_rows(site, page.posts, svc.db_name(args.db), args.attributes),
        "offset": page.offset,
        "limit": page.limit,
        "total": page.total,
        "has_more": page.has_more,
        "referrer": referrer,
    }


@operation("post", PostArgs, group="query")
def _post(svc: Service, args: PostArgs) -> dict[str, Any]:
    """One post in full: its details, its tags by category, its pools and links."""
    from ...options.query import query_model
    from ...registry import POST

    if (args.db or "").startswith("live:"):
        from ..live import live_post

        return live_post(svc, args.db or "", args.id)
    ws = svc.workspace(args.db)
    page = ws.page(query_model(POST)(only_ids=(str(args.id),)), 0, 1)
    if page.posts.df.height == 0:
        raise ConfigError(
            msg("no post {id} in this database", id=args.id),
            field_path=("id",),
            input_value=args.id,
        )
    row = post_rows(ws.site, page.posts, svc.db_name(args.db))[0]
    frame = page.posts.df
    vocab, site = ws.vocab, ws.site
    names = site.category_names()
    tags: dict[str, list[str]] = {}
    if "tags" in frame.columns and vocab is not None:
        ids = frame["tags"][0]
        for tag_id in ids.to_list() if ids is not None else []:
            category = names.get(int(vocab.categories[tag_id]), "other")
            tags.setdefault(category, []).append(vocab.name_of(tag_id))
    order = [names[c] for c in sorted(names)] + ["other"]
    row["tags"] = [{"category": c, "tags": sorted(tags[c])} for c in order if c in tags]
    for column in (
        "source",
        "parent_id",
        "duration",
        "up_score",
        "down_score",
        "is_pending",
        "is_flagged",
        "created_at_estimated",
    ):
        if column in frame.columns:
            row[column] = jsonable(frame[column].to_list()[0])
    row["file"] = jsonable(page.posts.urls("original")[0]) if "md5" in frame.columns else None
    row["sample"] = None
    # Whether this page may show the site's files at all (Gelbooru's refuse).
    row["embeddable"] = site.cdn.embedding != "never"
    if site.cdn.embedding != "never" and "md5" in frame.columns:
        try:
            row["sample"] = jsonable(page.posts.urls("sample")[0])
        except ConfigError:  # the site makes no sample size
            row["sample"] = None
    try:
        pools = ws.pools_for(args.id)
        row["pools"] = jsonable(
            pools.select([c for c in ("id", "name", "position", "page") if c in pools.columns])
        )
    except PoolsNotBuiltError:  # a site without pools, or not built yet
        row["pools"] = []
    return row


@operation("tags", TagArgs, group="query")
def _tags(svc: Service, args: TagArgs) -> dict[str, Any]:
    """The commonest tags in what a query selects, with their categories. Counted on a
    bounded, repeatable sample: ``count`` is in the sample, ``share`` of it, and
    ``estimate`` the share of all the selected posts."""
    from ...related import DEFAULT_SAMPLE, estimated, sample_tags, tag_counts

    ws = svc.workspace(args.db)
    query = svc.query(args)
    posts = ws.count(query)
    sample = sample_tags(ws.selection(query), posts, DEFAULT_SAMPLE)
    counts = tag_counts(sample, ws.vocab)
    names = ws.site.category_names()
    counts = counts.with_columns(
        ws.vocab.categories.gather(counts["tag_id"])
        .replace_strict(names, default="other", return_dtype=pl.String)
        .alias("category")
    )
    if args.category:
        counts = counts.filter(pl.col("category") == args.category)
    counts = estimated(counts.head(args.limit), posts, sample.height)
    return {
        "tags": jsonable(counts.select("name", "category", "count", "share", "estimate")),
        "posts": posts,
        "sampled": sample.height,
    }


@operation("related", TagArgs, group="query")
def _related(svc: Service, args: TagArgs) -> dict[str, Any]:
    """The tags most characteristic of what a query selects, best first. Counted on a
    bounded, repeatable sample, as ``tags`` is: ``count`` is in the sample of ``sampled``
    posts, of the ``posts`` selected."""
    from ...related import DEFAULT_SAMPLE, sample_tags

    ws = svc.workspace(args.db)
    query = svc.query(args)
    posts = ws.count(query)
    sample = sample_tags(ws.selection(query), posts, DEFAULT_SAMPLE)
    frame = ws.associated_tags(query, n=args.limit, category=args.category, tags=sample)
    out = {"tags": jsonable(frame), "posts": posts, "sampled": sample.height}
    if args.syntax:
        from ...prompts import format_prompt

        names = frame["name"].to_list()
        out["prompt"] = (
            ", ".join(n.replace("_", " ") for n in names)
            if args.syntax == "none"
            else format_prompt(names, args.syntax)
        )
    return out


@operation("stats", QueryArgs, group="query")
def _stats(svc: Service, args: QueryArgs) -> dict[str, Any]:
    """What a selection is made of: ratings, media, file types, years, score bands and
    total size, in bounded memory."""
    from ...stats import selection_stats

    return selection_stats(svc.workspace(args.db), svc.query(args))


@operation("suggest", SuggestArgs, group="query", light=True)
def _suggest(svc: Service, args: SuggestArgs) -> list[dict[str, Any]]:
    """Tags whose names contain ``needle``, most used first: autocomplete."""
    if args.db is None and args.site:
        held = [d["name"] for d in svc.databases() if d.get("built") and d.get("site") == args.site]
        if not held:
            return []
        args = args.model_copy(update={"db": held[0]})
    from ...suggest import SuggestContext, alias_suggestions, suggest, tag_suggestions

    ws = svc.workspace(args.db)
    ctx = SuggestContext(
        word=args.needle,
        limit=args.limit,
        site=ws.site,
        aliases=svc.aliases(args.db),
        workspace=ws,
        db=args.db,
    )
    if args.terms:
        out = suggest(ctx)
    else:  # tags alone, your own words first, saying what they stand for
        out = alias_suggestions(ctx)
        out += tag_suggestions(
            SuggestContext(
                word=args.needle, limit=args.limit - len(out), site=ws.site, workspace=ws
            )
        )
    if args.syntax:
        from ...prompts import format_prompt

        for item in out:
            if not item.get("partial"):
                item["prompt"] = item.get("stands_for") or format_prompt(
                    [item["name"]], args.syntax
                )
    return jsonable(out)
