"""Saving a search's posts into a folder, its plan first; and the saved searches."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence
from ...errors import ConfigError
from ...operations import jsonable, operation

if TYPE_CHECKING:
    from .. import Service
    from ...events import Cancellation
    from ...events import Reporter
    from ...options.profile import Profile
    from ...options.query import QueryBase
from .args import DbArgs, NameArgs, SaveArgs, SaveChoices, SearchSaveArgs, _first_error
from .query import _data
from ...i18n import Message, msg


@operation("searches", DbArgs, group="searches", light=True)
def _searches(svc: Service, args: DbArgs) -> list[dict[str, Any]]:
    """The saved searches of a database."""
    from ...searches import SavedSearches

    return [s.model_dump() for s in SavedSearches(svc.root(args.db)).list()]


@operation("search_save", SearchSaveArgs, group="searches", light=True)
def _search_save(svc: Service, args: SearchSaveArgs) -> dict[str, Any]:
    """Save a search under a name, replacing one of the same name."""
    from ...searches import SavedSearch, SavedSearches

    saved = SavedSearches(svc.root(args.db)).save(
        SavedSearch(name=args.name, query=args.query, text=args.text)
    )
    return saved.model_dump()


@operation("search_delete", NameArgs, group="searches", light=True)
def _search_delete(svc: Service, args: NameArgs) -> dict[str, Any]:
    """Forget a saved search."""
    from ...searches import SavedSearches

    return {"deleted": SavedSearches(svc.root(args.db)).delete(args.name)}


def _narrowed(query: QueryBase, posts: Sequence[str]) -> QueryBase:
    """``query``, finding only ``posts`` of what it found: those picked from it. They
    were among its best N and outlived its shaping steps when they were shown; run on
    them alone, those would choose again (a sample of four posts)."""
    return query.model_copy(update={"only_ids": tuple(posts), "shape": (), "top_n": None})


def _picked(svc: Service, args: SaveArgs) -> dict[str, list[str]] | None:
    """The posts picked (``only_posts``), by the database each is shown from, every
    database of the save named; None where the save takes all the search finds."""
    if args.only_posts is None:
        return None
    home = svc.db_name(args.db)
    if not args.dbs:
        return {home: args.only_posts}
    out: dict[str, list[str]] = {home: [], **{svc.db_name(d): [] for d in args.dbs}}
    for i, entry in enumerate(args.only_posts):
        db, _, post = entry.rpartition(":")
        if db not in out or not post.isdecimal():
            raise ConfigError(
                msg(
                    "{entry!r} is not a post of the databases searched ({known}): several sites' posts are named by database and id, as {example}",
                    entry=entry,
                    known=", ".join(out),
                    example=f"{home}:123",
                ),
                field_path=("only_posts", i),
                input_value=entry,
            )
        out[db].append(post)
    return out


def _home_query(svc: Service, args: SaveArgs) -> QueryBase:
    """The search as a save asks it of its own database: of the picked posts, those
    shown from it."""
    query, picked = svc.query(args), _picked(svc, args)
    return query if picked is None else _narrowed(query, picked[svc.db_name(args.db)])


def _merging(args: SaveArgs) -> dict[str, Any]:
    """How a several-site save merges what its sites find. Picked posts passed the
    combine rule and the steps when they were shown, and each names its site."""
    if args.only_posts is not None:
        return {"combine": "any", "prefer": args.prefer, "shape_across": False}
    return {"combine": args.combine, "prefer": args.prefer, "shape_across": args.shape_across}


def _save_profile(svc: Service, args: SaveArgs) -> Profile:
    """The one-batch profile a save runs; its options are checked by :func:`_choices`."""
    from ...options.profile import Batch, HistoryOptions
    from ...runner import chosen_stages

    ws = svc.workspace(args.db)
    dest = _save_folder(svc, args)
    others = tuple(svc.db_name(d) for d in args.dbs)
    stages = (
        ("download",)
        + (("tag_files",) if args.tag_files else ())
        + (("resize",) if args.images is not None else ())
    )
    tag_files, images, reports, download = _choices(args)
    download.cdn.check(ws.site, field_path=("download", "cdn"))
    names = (svc.db_name(args.db), *others)
    # What one site's tag files do differently: only for the sites this save searches.
    by_site = {}
    if others:
        for key, changes in args.tag_options_by_site.items():
            name = svc.db_name(key) if svc.knows(key) else None
            if name in names and changes:
                by_site[name] = dict(changes)
    further = chosen_stages(args.stages)
    profile = _profile_of(
        name=dest.name or "saved",
        site=ws.site.name,
        output_dir=str(dest),
        query=_data(_home_query(svc, args)),
        batches={
            dest.name or "saved": Batch(
                dest=".", sites=others, **(_merging(args) if others else {})
            )
        },
        stages=stages + tuple(further),
        download=download,
        tag_files=tag_files,
        images=images,
        reports=reports,
        history=HistoryOptions(enabled=True, skip_obtained=args.skip_obtained),
        stage_options=further,
        tag_files_by_site=by_site,
    )
    if args.tag_files:
        for name in names:
            where = ("tag_options_by_site", name) if name in by_site else ("tag_options",)
            profile.tag_files_for(name).check(svc.workspace(name).site, field_path=where)
    return profile


def _profile_of(**fields: Any) -> Profile:
    """A save's profile, a mistake in one site's own tag options named as the form has it."""
    from pydantic import ValidationError

    from ...options import Profile

    try:
        return Profile(**fields)
    except ValidationError as exc:
        problem = exc.errors()[0]
        loc = tuple(problem.get("loc", ()))
        text = str(problem.get("msg", exc)).removeprefix("Value error, ")
        if loc[:1] == ("tag_files_by_site",):
            raise ConfigError(text, field_path=("tag_options_by_site",)) from None
        raise


def _choices(args: SaveChoices) -> list[Any]:
    """The tag file, image, report and download options of a save's choices, each checked
    with the field it came from, so a form can point at the wrong one."""
    from pydantic import ValidationError

    from ...options import DownloadOptions, ImagePolicy, ReportOptions, TagFileOptions

    out = []
    for field, model, value in (
        ("tag_options", TagFileOptions, args.tag_options),
        ("images", ImagePolicy, args.images or {}),
        ("reports", ReportOptions, args.reports),
        (
            "download",
            DownloadOptions,
            {**args.download, "filename": args.filename, "subdir": args.subdir},
        ),
    ):
        try:
            out.append(model.model_validate(value))
        except ValidationError as exc:
            # The whole path, so a form can point at the very control: a step's row.
            loc = tuple(exc.errors()[0].get("loc", ()))
            said = _first_error(exc)
            raise ConfigError(
                # A step says which it is, by the names the form shows.
                said
                if isinstance(said, Message)
                else msg("{field}: {first_error}", field=field, first_error=said),
                field_path=(field, *loc),
            ) from None
    return out


@operation("save_plan", SaveArgs, group="save")
def _save_plan(svc: Service, args: SaveArgs) -> dict[str, Any]:
    """What saving a query would do (posts, bytes, folder, steps and example file
    paths), without doing any of it. ``previews`` shows the first few posts as they would be
    saved: the file's path, its tag file's text, and what resizing would make of it."""
    from ...images import plan_image

    ws = svc.workspace(args.db)
    profile = _save_profile(svc, args)
    others = _others(svc, args)
    plan = ws.plan(profile, **others).as_dict()
    examples, previews = [], []
    samples, order = _samples(svc, args, others)
    for db, sample in samples.items():
        if not sample.df.height:
            continue
        site_ws = svc.workspace(db)
        planned = site_ws.plan_download(sample, profile.output_dir, profile.download)
        paths = dict(zip(planned["id"].to_list(), map(str, planned["path"].to_list()), strict=True))
        examples += list(paths.values())
        lines = {}
        options = profile.tag_files_for(db)  # what this site's do differently included
        if args.tag_files and options.enabled:
            frame = options.to_pipeline().lines(sample, site_ws.vocab)
            lines = dict(zip(frame["id"].to_list(), frame["line"].to_list(), strict=True))
        for row in sample.df.iter_rows(named=True):
            previews.append(
                {
                    "db": db,
                    "id": row["id"],
                    "path": paths.get(row["id"]),
                    "tags": lines.get(row["id"]),
                    "width": row["image_width"],
                    "height": row["image_height"],
                    "ext": row["file_ext"],
                    "bytes": row["file_size"],
                    "image": plan_image(
                        row["image_width"], row["image_height"], row["file_ext"], profile.images
                    )
                    if args.images is not None
                    else None,
                }
            )
    # In the grid's order, whichever site each post is from.
    rank = {key: i for i, key in enumerate(order)}
    previews.sort(key=lambda x: rank.get((x["db"], x["id"]), len(rank)))
    plan["examples"] = examples[:5]
    plan["previews"] = previews[:3]
    plan["output_dir"] = profile.output_dir
    return jsonable(plan)


def _others(svc: Service, args: SaveArgs) -> dict[str, Any]:
    """The other databases of a several-site save, as :meth:`Workspace.run` takes them --
    with each one's own reading of the search text, as the grid asks it -- or nothing.
    Of posts picked, each is asked for those shown from it, by its own ids: an md5
    would also find a picture on a site whose best N left it out."""
    if not args.dbs:
        return {}
    from ...catalog import Translation
    from ..multi import catalog

    cat = catalog(svc, args.db, args.dbs, args.text)
    sites = {name: ws for name, ws in cat.workspaces.items() if name != cat.home}
    picked = _picked(svc, args)
    if picked is None:
        return {"sites": sites, "home": cat.home, "written": cat.written}
    query = svc.query(args)
    written = {}
    for name in sites:
        asked = cat.translate(query, name) if picked[name] else Translation(None, empty=True)
        if asked.query is not None:
            asked = Translation(_narrowed(asked.query, picked[name]), asked.notes, asked.empty)
        written[name] = asked
    return {"sites": sites, "home": cat.home, "written": written}


def _samples(
    svc: Service, args: SaveArgs, others: dict[str, Any]
) -> tuple[dict[str, Any], list[tuple[str, int]]]:
    """The first five posts the save would take, by database, and their order: as the
    grid shows them."""
    if not others:
        db = svc.db_name(args.db)
        posts = svc.workspace(args.db).page(_home_query(svc, args), 0, 5).posts
        return {db: posts}, [(db, int(i)) for i in posts.df["id"].to_list()]
    from ...catalog import Catalog

    sites = {others["home"]: svc.workspace(args.db), **others["sites"]}
    page = Catalog(sites, others["home"], written=others["written"]).page(
        _home_query(svc, args), 0, 5, **_merging(args)
    )
    out = {}
    for db, posts in page.posts.items():
        ids = [i for d, i in page.order if d == db]
        out[db] = posts._derive(posts.df.filter(posts.df["id"].cast(int).is_in(ids)))
    return out, list(page.order)


def _save_folder(svc: Service, args: SaveArgs) -> Path:
    dest = Path(args.dest).expanduser()
    return dest if dest.is_absolute() else svc.root(args.db) / dest


def _check_save(svc: Service, args: SaveArgs) -> None:
    """Refused at once, where the form is still open, for a folder that can't be
    written: the form's Folder field is ``dest``."""
    from ...paths import check_writable

    check_writable(_save_folder(svc, args), field_path=("dest",))


@operation(
    "save",
    SaveArgs,
    job=True,
    group="save",
    check=_check_save,
    title=lambda a: msg("Save to {dest}", dest=a.dest),
    folder=_save_folder,
)
def _save(svc: Service, args: SaveArgs, reporter: Reporter, cancel: Cancellation) -> dict[str, Any]:
    """Save a query's posts into a folder, with tag files if asked; resumable."""
    ws = svc.workspace(args.db)
    profile = _save_profile(svc, args)
    report = ws.run(profile, reporter=reporter, cancel=cancel, **_others(svc, args))
    return jsonable(report.as_dict())
