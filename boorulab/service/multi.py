"""Several databases searched together: per-site counts, merged pages, "also on"
(:mod:`boorulab.catalog`). The query is written for ``db``, the home database; ``dbs``
are searched with it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable, Mapping

from pydantic import BaseModel, Field

from ..errors import ConfigError
from .ops import _ARGS, QueryArgs, RowArgs, jsonable, operation
from .rows import post_rows
from ..i18n import msg

if TYPE_CHECKING:
    from . import Service
    from ..catalog import Catalog


class MultiArgs(QueryArgs):
    """A query asked of several databases together."""

    dbs: list[str] = Field(
        min_length=1, description="The other databases searched with the home one (db)."
    )
    text: str | None = Field(
        default=None,
        description="The search text the query was "
        "read from: read again for each database whose search "
        "aliases make it mean something else there.",
    )
    combine: str = Field(
        default="any",
        min_length=1,
        description="which pictures, by which databases have them: 'any', 'every', "
        "'only' (the home database and none of the others), 'at_least:N', or a rule an extension adds; the query "
        "schema's combine lists them.",
    )
    shape_across: bool = Field(
        default=True,
        description="run the search's shaping steps and its top_n once, on every "
        "database's pictures together ('at most 3 per artist' over all of them). False: on each one's own.",
    )
    prefer: str = Field(
        default="order",
        min_length=1,
        description="With dbs: whose post a picture on several of them is -- a rule's "
        "name, as the query schema's prefer lists them: 'order' (the first in the order), "
        "'most_tags', 'score', 'favourites'.",
    )


class MultiPageArgs(MultiArgs, RowArgs):
    """A page of several databases' results, merged."""

    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=60, ge=1, le=500)


class AlsoArgs(BaseModel):
    """Which databases also hold some images, by md5."""

    model_config = _ARGS
    dbs: list[str] = Field(min_length=1)
    md5s: list[str] = Field(min_length=1, max_length=1000)


def catalog(svc: Service, home: str | None, others: list, text: str | None = None) -> Any:
    """The home database and the others as one :class:`~boorulab.catalog.Catalog`, each reading the
    search text with its own aliases."""
    from .. import syntax
    from ..catalog import Catalog

    names = [svc.db_name(home), *(svc.db_name(d) for d in others)]
    if any(n.startswith("live:") for n in names):
        raise ConfigError(
            msg("a live search is one site at a time; choose databases to search together"),
            field_path=("dbs",),
        )
    workspaces = {n: svc.workspace(n) for n in dict.fromkeys(names)}
    # A site whose aliases read the text otherwise is asked the text read its way.
    written = {}
    if text:
        at_home = syntax.expand_aliases(text, svc.aliases(names[0]))[0]
        for name in names[1:]:
            aliases = svc.aliases(name)
            if syntax.expand_aliases(text, aliases)[0] != at_home:
                parsed = syntax.parse(text, workspaces[name].site, aliases)
                if parsed.ok:
                    written[name] = svc.query(parsed, db=name)
    return Catalog(workspaces, names[0], written=written)


@operation("multi_counts", MultiArgs, group="query")
def _multi_counts(svc: Service, args: MultiArgs) -> dict[str, Any]:
    """How many posts the query selects on each database, and how many distinct images
    they hold combined. Each database's ``notes`` say what it made of the query, as
    ``count``'s diagnostics do for one: a tag it lacks, an old name it followed."""
    cat = catalog(svc, args.db, args.dbs, args.text)
    query = svc.query(args)
    sites = [c.as_dict() for c in cat.counts(query)]
    for site in sites:
        asked = cat.translate(query, site["db"])
        # One that failed has said why, and so has one that lacks a tag.
        if site["count"] is not None and asked.query is not None and not asked.empty:
            said = [d.message for d in cat.workspaces[site["db"]].diagnose(asked.query)]
            site["notes"] = list(dict.fromkeys([*site["notes"], *said]))
    combined = cat.combined_count(
        query, args.combine, prefer=args.prefer, shape_across=args.shape_across
    )
    return {"sites": sites, "combined": combined, "total": sum(s["total"] for s in sites)}


@operation("multi_stats", MultiArgs, group="query")
def _multi_stats(svc: Service, args: MultiArgs) -> dict[str, Any]:
    """What the merged results are made of, as ``stats`` says it of one database, counted
    as ``multi_counts`` counts them: each picture once, on the post a save takes. Adds
    ``sites`` (posts by database) and ``apart`` (true where the sites select too many
    to compare: each site's posts measured on its own, a shared picture on each)."""
    from ..stats import merged_stats

    cat = catalog(svc, args.db, args.dbs, args.text)
    return merged_stats(
        cat,
        svc.query(args),
        combine=args.combine,
        prefer=args.prefer,
        shape_across=args.shape_across,
    )


@operation("multi_page", MultiPageArgs, group="query")
def _multi_page(svc: Service, args: MultiPageArgs) -> dict[str, Any]:
    """One page of the merged results: each image once, with the databases holding it."""
    cat = catalog(svc, args.db, args.dbs, args.text)
    page = cat.page(
        svc.query(args),
        args.offset,
        args.limit,
        combine=args.combine,
        prefer=args.prefer,
        shape_across=args.shape_across,
    )
    # Each row its own site's referrer: one page shows several sites' thumbnails.
    referrers = {
        db: {"open": "", "referrer": "origin", "never": ""}.get(ws.site.cdn.embedding, "")
        for db, ws in cat.workspaces.items()
    }
    rows: dict[tuple[str, int], dict] = {}
    for db, posts in page.posts.items():
        for row in post_rows(cat.workspaces[db].site, posts, db, args.attributes):
            rows[(db, int(row["id"]))] = {**row, "db": db, "referrer": referrers[db]}
    held = {key: page.sites.get(row.get("md5")) or {key[0]: key[1]} for key, row in rows.items()}
    pages = _pages(cat, held.values())
    out = []
    for key in page.order:
        found = rows.get(key)
        if found is not None:
            # Every database's copy of the image, home first: the inspector shows each.
            found["sites"] = list(held[key])
            found["on"] = [
                {"db": db, "id": i, "page": pages.get((db, i)), "referrer": referrers[db]}
                for db, i in held[key].items()
            ]
            out.append(found)
    return jsonable({"posts": out, "has_more": page.has_more, "notes": page.notes})


def _pages(cat: Catalog, helds: Iterable[Mapping[str, int]]) -> dict[tuple[str, int], str | None]:
    """Each copy's page on its site, from the site's page template."""
    import polars as pl

    ids: dict[str, set[int]] = {}
    for held in helds:
        for db, post_id in held.items():
            ids.setdefault(db, set()).add(post_id)
    out: dict[tuple[str, int], str | None] = {}
    from ..site_links import page_expr

    for db, wanted in ids.items():
        frame = pl.DataFrame({"id": sorted(wanted)}, schema={"id": pl.Int64})
        try:
            urls = frame.select("id", page_expr(cat.workspaces[db].site).alias("page"))
        except pl.exceptions.ColumnNotFoundError:
            continue  # a template naming more than the id: no links
        out.update({(db, i): url for i, url in urls.iter_rows()})
    return out


@operation("also_on", AlsoArgs, group="query")
def _also_on(svc: Service, args: AlsoArgs) -> dict[str, list[str]]:
    """Which databases hold each image, by md5, whatever their searches."""
    cat = catalog(svc, args.dbs[0], args.dbs[1:])
    return cat.also_on(args.md5s)
