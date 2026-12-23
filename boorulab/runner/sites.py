"""A batch that searches several sites: one ordinary save per site, into one folder.

A batch with ``sites`` (:class:`~boorulab.options.profile.Batch`) holds what the
several-site grid shows: every picture once, given to the first database in order that
selects it -- this one, then the batch's ``sites`` (:meth:`Catalog.assign
<boorulab.catalog.Catalog.assign>`). It runs as one part per database, each a normal
save on that database's own posts, through every stage, with that database's tags,
template checks and folder record. So each part's record stays with its site, and
History and "never the same post twice" work per site as they always have.

What ties the parts together, and nothing else:

* **The folder's pictures, by md5.** A picture any of the sites' records says is in
  the folder is left out of every part, so reordering the sites never fetches a
  picture again from another site.
* **The file names, planned across parts** (:func:`~boorulab.download.plan.
  resolve_across`): post ids are each site's own, and two sites' posts must never meet
  under one name. An existing file is also checked against its md5 before it is kept
  (``check_existing_md5``), since a name can be another site's from an earlier run.
* **The other sites' tag files** (``tag_files.other_sites``): beside each picture's own,
  every other site holding it writes ``<name>.<database>.txt`` in its own words.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

import polars as pl

from ..errors import ConfigError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..catalog import Assignment, Catalog
    from ..collect import PostSet
    from ..history import History
    from ..options import Profile, QueryBase
    from ..tag_writer import TagFileReport
    from ..workspace import Workspace


@dataclass
class Part:
    """One database's share of a several-site batch: the posts it saves, and its
    folder record."""

    db: str
    workspace: Workspace
    posts: PostSet
    query: QueryBase
    ledger: History | None


def home_name(workspace: Workspace, home: str | None) -> str:
    """The name this database goes by among the others: as given, else its site's."""
    return home or workspace.site.name


def databases_for(
    profile: Profile,
    batch: str,
    workspace: Workspace,
    sites: Mapping[str, Workspace] | None,
    home: str,
) -> dict[str, Workspace]:
    """A batch's databases in priority order -- this one first -- or a ConfigError
    naming the site that can't be found, pointing at it in the profile."""
    from ..options.profile import DATABASE_NAME

    names, _ = profile.batch_sites(batch)
    for name, where in (
        (home, ("home",)),
        *((n, ("batches", batch, "sites", i)) for i, n in enumerate(names)),
    ):
        if not DATABASE_NAME.match(name):
            raise ConfigError(
                msg(
                    "{name!r} is not a database's name: letters, digits, spaces, '.', '-' and '_', up to 60; it goes into file names",
                    name=name,
                ),
                field_path=where,
                input_value=name,
            )
    found = {home: workspace}
    for index, name in enumerate(names):
        where = ("batches", batch, "sites", index)
        if name == home:
            raise ConfigError(
                msg(
                    "batch {batch!r} lists {name!r}, the database it is run on, among its other sites; leave it out",
                    batch=batch,
                    name=name,
                ),
                field_path=where,
                input_value=name,
            )
        if not sites or name not in sites:
            known = ", ".join(sorted(sites or {})) or msg("none")
            raise ConfigError(
                msg(
                    "batch {batch!r} searches {name!r} too, and there is no database of that name (known: {known}); add it in Sources, or take it out of the batch",
                    batch=batch,
                    name=name,
                    known=known,
                ),
                field_path=where,
                input_value=name,
            )
        found[name] = sites[name]
    from ..combine import parse_combine

    combine = profile.batch_sites(batch)[1]
    try:
        parse_combine(combine)
    except ConfigError as exc:
        raise ConfigError(
            msg("batch {batch!r}: {why}", batch=batch, why=str(exc)),
            field_path=("batches", batch, "combine"),
            input_value=combine,
        ) from None
    prefer = profile.batch_prefer(batch)
    from ..prefer import PREFER

    if prefer not in PREFER:
        raise ConfigError(
            msg(
                "batch {batch!r} prefers {name!r}, which is no rule for choosing a picture's post (known: {known})",
                batch=batch,
                name=prefer,
                known=", ".join(PREFER.names()),
            ),
            field_path=("batches", batch, "prefer"),
            input_value=prefer,
        )
    return found


def ledger_of(workspace: Workspace, profile: Profile) -> History | None:
    """The folder record a part keeps, as a one-site batch keeps it."""
    history = profile.history
    return workspace.history(history.name or profile.name) if history.enabled else None


def folder_holds(ledgers: Mapping[str, History | None], folder: str | Path) -> pl.DataFrame:
    """``db``, ``id``, ``md5`` of every post any of the databases' records says is in
    ``folder``. A folder that is gone holds nothing, as for one site."""
    from ..history import ON_DISK

    empty = pl.DataFrame(schema={"db": pl.String, "id": pl.Int64, "md5": pl.String})
    if not Path(folder).exists():
        return empty
    run = Path(folder).as_posix()
    frames = []
    for db, ledger in ledgers.items():
        if ledger is None or not ledger.exists:
            continue
        on_disk = (
            ledger.frame()
            .filter((pl.col("run") == run) & pl.col("status").is_in(sorted(ON_DISK)))
            .unique("id", keep="last")
        )
        frames.append(on_disk.select(pl.lit(db).alias("db"), pl.col("id").cast(pl.Int64), "md5"))
    return pl.concat(frames).unique() if frames else empty


def still_to_save(assignment: Assignment, held: pl.DataFrame) -> tuple[pl.DataFrame, int]:
    """The assignment's rows not already in the folder -- by md5 from any site's record,
    or by the part's own post id -- and how many were left out."""
    rows = assignment.rows
    if held.is_empty():
        return rows, 0
    md5s = held["md5"].drop_nulls().unique()
    known = held.select("db", "id").with_columns(pl.lit(True).alias("_held"))
    marked = rows.join(known, on=["db", "id"], how="left", maintain_order="left")
    there = pl.col("_held").fill_null(False) | pl.col("md5").is_in(md5s.implode()).fill_null(False)
    kept = marked.filter(~there).drop("_held")
    return kept, rows.height - kept.height


def parts_of(
    catalog: Catalog,
    rows: pl.DataFrame,
    queries: Mapping[str, QueryBase],
    ledgers: Mapping[str, History | None],
) -> list[Part]:
    """Each database's posts among ``rows``, read whole, in the catalog's order: the
    site's own selection, collected as a one-site save collects it (through the
    workspace's filter cache, which browsing has usually filled), kept to the posts it
    gives -- uncopied when that is all of them, as it often is for the first site.
    (Measured on a million posts, a filter of the ids as text, or the selection read
    around the cache, each held 500 to 700 MB more.)"""
    from ..engine import with_seed

    parts = []
    for db, ws in catalog.workspaces.items():
        ids = rows.filter(pl.col("db") == db).select(pl.col("id").cast(pl.UInt32))
        if ids.is_empty():
            continue
        query = with_seed(queries[db])
        selected = ws.collect(query)
        if selected.df.height != ids.height:
            kept = selected.df.with_columns(pl.col("id").cast(pl.UInt32)).join(
                ids, on="id", how="semi", maintain_order="left"
            )
            selected = selected._derive(kept)
        parts.append(Part(db, ws, selected, query, ledgers[db]))
    return parts


def planned_paths(parts: list[Part], dest: Path, options: Any) -> dict[str, pl.DataFrame]:
    """Every part's file names, planned together so no two sites' files share one."""
    from ..download.plan import resolve_across

    plans = {p.db: p.workspace.plan_download(p.posts, dest, options) for p in parts}
    sites = {p.db: p.workspace.site.name for p in parts}
    return {
        db: plan.select("id", "path")
        for db, plan in resolve_across(
            plans, options.on_collision, options.clash_suffix, sites
        ).items()
    }


def other_sites_tag_files(
    catalog: Catalog,
    landed: Mapping[str, Any],
    posts: Mapping[str, PostSet],
    pipelines: Mapping[str, Any],
    dest: Path,
    *,
    reporter: Any,
    cancel: Any,
    name_template: str = "{name}.{database}.txt",
) -> TagFileReport | None:
    """Beside each picture that landed, every other site holding it writes its own tag
    file, named by ``other_sites_name`` (``<name>.<database>.txt``): ``landed`` is each
    part's download report, ``posts`` its posts, ``pipelines`` each database's tag
    file options. Nothing is downloaded. None when no picture is on another site."""
    from ..download.plan import fill_names

    from ..download import DownloadReport
    from ..options.query import query_model
    from ..registry import POST
    from ..tag_writer import TagFileReport

    files = []
    for db, report in landed.items():
        if report is None:
            continue
        on_disk = report.df.filter(
            pl.col("status").is_in(["ok", "skipped"]) & (pl.col("path") != "")
        )
        md5s = posts[db].df.select(pl.col("id").cast(pl.UInt32), "md5")
        files.append(
            on_disk.select(pl.col("id").cast(pl.UInt32), "path")
            .join(md5s, on="id")
            .select(pl.lit(db).alias("from"), "md5", "path")
        )
    if not files:
        return None
    pictures = pl.concat(files)
    holders = catalog.holders(pictures["md5"].to_list()).unique(
        ["md5", "db"], keep="first", maintain_order=True
    )
    others = holders.join(pictures, on="md5").filter(pl.col("db") != pl.col("from"))
    if others.is_empty():
        return None
    reports = []
    post_query = query_model(POST)
    template = name_template
    root = Path(dest).as_posix().rstrip("/")
    for key, group in others.group_by("db", maintain_order=True):
        name = str(key[0])
        if name not in pipelines:
            continue
        ws = catalog.workspaces[name]
        # The picture's name in the folder, its extension aside: what {name} is.
        inside = (
            pl.col("path").str.replace_all("\\", "/", literal=True).str.strip_prefix(root + "/")
        )
        stem = inside.str.replace(r"\.[^./]*$", "")
        named = fill_names(template, {"name": stem, "database": name, "site": ws.site.name})
        fake = group.select(
            pl.col("id").cast(pl.UInt32),
            pl.lit("ok").alias("status"),
            (pl.lit(root + "/") + named).alias("path"),
            pl.lit(0, dtype=pl.UInt64).alias("bytes"),
            pl.lit("").alias("url"),
            pl.lit("").alias("reason"),
        )
        their = ws.collect(post_query(only_ids=tuple(str(i) for i in group["id"].to_list())))
        reports.append(
            ws.write_tag_files(
                their,
                pipelines[name],
                report=DownloadReport(df=fake, dest=str(dest)),
                named=True,
                reporter=reporter,
                cancel=cancel,
            )
        )
    first = reports[0]
    return TagFileReport(
        df=pl.concat([r.df for r in reports]),
        counts=pl.concat([r.counts for r in reports]),
        elapsed=sum(r.elapsed for r in reports),
        dest=str(dest),
        site=first.site,
    )
