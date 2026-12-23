"""Collections: the profiles kept beside a database -- listed, planned, run, edited batch
by batch, given their saving options, moved to the bin and restored.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any
from ...errors import ConfigError
from ...operations import jsonable, operation

if TYPE_CHECKING:
    from .. import Service
    from ...events import Cancellation
    from ...events import Reporter
    from ...options.profile import Batch, Profile
    from pydantic import BaseModel
from .args import (
    AddBatchArgs,
    BatchArgs,
    BatchDestArgs,
    BatchQueryArgs,
    BatchRenameArgs,
    DbArgs,
    NameArgs,
    ProfileArgs,
    ProfileOptionsArgs,
    ProfileRunArgs,
    RenameUndoArgs,
    ProfileSaveArgs,
    SharedQueryArgs,
    TemplateArgs,
)
from .query import _data
from .saving import _choices
from ...i18n import msg

log = logging.getLogger(__name__)


def _profiles_dir(svc: Service, db: str | None) -> Path:
    return svc.root(db) / "profiles"


def _profile_path(svc: Service, db: str | None, name: str) -> Path:
    from ...paths import safe_name

    if safe_name(name) != name:
        raise ConfigError(
            msg(
                "{name!r} is not a usable file name; try {name2!r}",
                name=name,
                name2=safe_name(name),
            ),
            field_path=("name",),
            input_value=name,
        )
    return _profiles_dir(svc, db) / f"{name}.json"


def _load_profile(svc: Service, db: str | None, name: str) -> Profile:
    from ...options import Profile

    path = _profile_path(svc, db, name)
    if not path.exists():
        raise ConfigError(
            msg("no collection named {name!r}", name=name), field_path=("name",), input_value=name
        )
    return Profile.load(path)


@operation("profiles", DbArgs, group="collections", light=True, words=frozenset({"help"}))
def _profiles(svc: Service, args: DbArgs) -> dict[str, Any]:
    """The profiles kept beside a database, and the templates a new one can start from."""
    from ...options import Profile
    from ...profile_templates import PROFILE_TEMPLATES

    items = []
    folder = _profiles_dir(svc, args.db)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            profile = Profile.load(path)
            items.append(
                {
                    "name": path.stem,
                    "title": profile.name,
                    "description": profile.description,
                    "batches": list(profile.batches) or ["(one batch)"],
                    "output_dir": profile.output_dir,
                    "error": None,
                }
            )
        except Exception as exc:  # shown beside the others, never hiding them
            from .. import error_payload

            log.warning("collection %s could not be read: %s", path, exc)
            items.append(
                {
                    "name": path.stem,
                    "title": path.stem,
                    "description": "",
                    "batches": [],
                    "output_dir": "",
                    # Said as an operation's refusal is: the field and what is wrong,
                    # without pydantic's wording or a path on this computer.
                    "error": error_payload(exc)[0]["message"],
                }
            )
    return {
        "profiles": items,
        # Each with where a collection started from it saves unless told otherwise,
        # "{name}" standing for the collection's name.
        "templates": [
            {
                "name": t.name,
                "help": t.help,
                "folder": str(collection_folder(svc, args.db, t.make("{name}").output_dir)),
            }
            for t in PROFILE_TEMPLATES
        ],
    }


@operation("profile", ProfileArgs, group="collections", light=True)
def _profile(svc: Service, args: ProfileArgs) -> dict[str, Any]:
    """A profile as JSON, with each batch's query written as search text."""
    from ... import syntax

    profile = _load_profile(svc, args.db, args.name)
    site = svc.workspace(args.db).site

    def text_of(query: dict[str, Any]) -> str | None:
        try:
            return syntax.format(query, site)
        except ConfigError:
            return None

    root = collection_folder(svc, args.db, profile.output_dir)
    texts: dict[str, str | None] = {}
    own: dict[str, str | None] = {}
    batches: dict[str, Batch | None] = dict(profile.batches) or {"": None}
    for name, batch in batches.items():
        texts[name] = text_of({**profile.query, **(batch.query if batch else {})})
        own[name] = text_of(batch.query if batch else {})
    return {
        "name": args.name,
        "profile": jsonable(profile.model_dump(mode="json")),
        "texts": texts,
        # A batch's search without what every batch shares: what "Change the search" edits.
        "own": own,
        "shared": text_of(profile.query) if profile.query else "",
        # Where it saves, in full: a folder named in short is in the database's folder.
        "folder": str(root),
        # Each batch's folder, within the collection's.
        "batch_folders": {n: profile.batch_folder(n) for n in profile.batches},
        # The batches whose folder is theirs to take along when they are renamed.
        "folder_follows": [n for n in profile.batches if _folder_follows(profile, root, n)],
    }


@operation("profile_plan", ProfileArgs, group="collections")
def _profile_plan(svc: Service, args: ProfileArgs) -> dict[str, Any]:
    """A profile's dry run: each batch's posts, bytes and folder, and its steps, and the
    collection's own folder in full."""
    ws = svc.workspace(args.db)
    profile = _anchored(svc, args.db, _load_profile(svc, args.db, args.name))
    plan = ws.plan(profile, only=args.only, **_sites_of(svc, args.db, profile)).as_dict()
    plan["folder"] = str(collection_folder(svc, args.db, profile.output_dir))
    return jsonable(plan)


def _sites_of(svc: Service, db: str | None, profile: Profile) -> dict[str, Any]:
    """The other databases a collection's batches search, as the app knows them, and this
    one's name among them; one it doesn't know is left for the run's check to name."""
    wanted = sorted({site for batch in profile.batches.values() for site in batch.sites})
    if not wanted:
        return {}
    sites = {name: svc.workspace(name) for name in wanted if svc.knows(name)}
    return {"sites": sites, "home": svc.db_name(db)}


def collection_folder(svc: Service, db: str | None, folder: str) -> Path:
    """Where a collection's folder is: one named in short (``downloads/forest``, as a
    new collection's is) is in the database's folder, wherever the app was started --
    so the collection's file can go with the database to another place."""
    out = Path(folder).expanduser()
    return out if out.is_absolute() else svc.root(db) / out


def _anchored(svc: Service, db: str | None, profile: Profile) -> Profile:
    """The profile as the app plans and runs it: saving into :func:`collection_folder`.
    The file keeps the folder as it was written."""
    folder = str(collection_folder(svc, db, profile.output_dir))
    if folder == profile.output_dir:
        return profile
    return profile.model_copy(update={"output_dir": folder})


def _profile_folder(svc: Service, args: ProfileRunArgs) -> Path:
    given = getattr(args, "output_dir", None)
    return collection_folder(
        svc, args.db, given or _load_profile(svc, args.db, args.name).output_dir
    )


def _profile_to_run(svc: Service, args: ProfileRunArgs) -> Profile:
    profile = _load_profile(svc, args.db, args.name)
    if args.output_dir is None:
        return _anchored(svc, args.db, profile)
    if not Path(args.output_dir).expanduser().is_absolute():
        raise ConfigError(
            msg("output_dir must be a whole path"),
            field_path=("output_dir",),
            input_value=args.output_dir,
        )
    data = profile.model_dump()
    data["output_dir"] = args.output_dir
    return type(profile).model_validate(data)


def _check_run(svc: Service, args: ProfileRunArgs) -> None:
    """Refused at once: a collection that can't be read, or whose folder can't be written."""
    from ...paths import check_writable

    check_writable(_profile_to_run(svc, args).output_dir)


@operation(
    "profile_run",
    ProfileRunArgs,
    job=True,
    group="collections",
    check=lambda svc, args: _check_run(svc, args),
    title=lambda a: msg("Run {name}", name=a.name),
    folder=_profile_folder,
)
def _profile_run(
    svc: Service, args: ProfileRunArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Run a profile's batches through their steps; resumable. ``output_dir`` saves
    somewhere else than the profile says."""
    ws = svc.workspace(args.db)
    profile = _profile_to_run(svc, args)
    report = ws.run(
        profile,
        only=args.only,
        reporter=reporter,
        cancel=cancel,
        **_sites_of(svc, args.db, profile),
    )
    return jsonable(report.as_dict())


def _write_profile(svc: Service, db: str | None, name: str, profile: Profile) -> dict[str, Any]:
    """Write a collection's file, once it reads back as the collection is read. A change
    made with ``model_copy`` runs no checks, and a file that cannot be read shuts every
    operation out of its collection, the one that would put it right too."""
    from ...paths import atomic_write

    import json

    from ... import formats
    from ...options.profile import PROFILE_FORMAT

    path = _profile_path(svc, db, name)
    # The format number first, as Profile.to_json writes it: once BooruLab is released,
    # it is how an older version knows a newer collection when it sees one.
    data = {
        formats.KEY: PROFILE_FORMAT,
        **json.loads(profile.model_dump_json(exclude_defaults=True)),
    }
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    type(profile).from_json(text)  # refused here, the file stays as it was
    with atomic_write(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return {"name": name, "path": str(path)}


#: The steps the Save dialog has sections of its own for; any other is a further step.
OWN_STAGES = ("download", "tag_files", "resize")


def _options_of(profile: Profile) -> dict[str, Any]:
    from ...options import DownloadOptions, ImagePolicy, ReportOptions, TagFileOptions

    # Only what differs from the defaults, as the dialog keeps it.
    def changed(model: type[BaseModel], value: Any) -> dict:
        return value.model_dump(mode="json", exclude_defaults=True) if value != model() else {}

    return {
        "dest": profile.output_dir,
        "subdir": profile.download.subdir,
        "filename": profile.download.filename,
        "tag_files": "tag_files" in profile.stages,
        "tag_options": changed(TagFileOptions, profile.tag_files),
        "images": (changed(ImagePolicy, profile.images) if "resize" in profile.stages else None),
        "skip_obtained": profile.history.skip_obtained,
        "reports": changed(ReportOptions, profile.reports),
        # Filename and subdir are choices of their own, above.
        "download": {
            k: v
            for k, v in changed(DownloadOptions, profile.download).items()
            if k not in ("filename", "subdir")
        },
        # Its further steps, an extension's: those the dialog has no section for.
        "stages": {
            name: profile.stage_options.get(name, {})
            for name in profile.stages
            if name not in OWN_STAGES
        },
    }


@operation("profile_options", ProfileArgs, group="collections", light=True)
def _profile_options(svc: Service, args: ProfileArgs) -> dict[str, Any]:
    """A collection's choices (folder, names, tag files, images, the record, reports),
    in the shape the Save dialog edits."""
    return jsonable(_options_of(_load_profile(svc, args.db, args.name)))


@operation("profile_set_options", ProfileOptionsArgs, group="collections", light=True)
def _profile_set_options(svc: Service, args: ProfileOptionsArgs) -> dict[str, Any]:
    """Change a collection's choices as the Save dialog gives them; its batches, searches
    and other steps stay as they are."""
    from ...options import HistoryOptions
    from ...runner import chosen_stages

    profile = _load_profile(svc, args.db, args.name)
    choices = args.options
    tag_files, images, reports, download = _choices(choices)
    download.cdn.check(svc.site(args.db), field_path=("download", "cdn"))
    # One whose extension is off now is kept as it is, to run where it is on.
    further = chosen_stages(choices.stages, unknown="keep")
    stages = [s for s in profile.stages if s in OWN_STAGES and s not in ("tag_files", "resize")]
    at = stages.index("download") + 1 if "download" in stages else 0
    stages[at:at] = [
        s
        for s, on in (("tag_files", choices.tag_files), ("resize", choices.images is not None))
        if on
    ]
    stages.extend(further)
    updated = profile.model_copy(
        update={
            "output_dir": choices.dest.strip(),
            "download": download,
            "stages": tuple(stages),
            "tag_files": tag_files,
            "images": images,
            "reports": reports,
            "stage_options": {
                **{k: v for k, v in profile.stage_options.items() if k not in profile.stages},
                **further,
            },
            "history": HistoryOptions.model_validate(
                {**profile.history.model_dump(), "skip_obtained": choices.skip_obtained}
            ),
        }
    )
    # Validated whole, as a profile read from its file is.
    updated = type(profile).model_validate(updated.model_dump())
    _write_profile(svc, args.db, args.name, updated)
    return jsonable(_options_of(updated))


@operation("profile_save", ProfileSaveArgs, group="collections", light=True)
def _profile_save(svc: Service, args: ProfileSaveArgs) -> dict[str, Any]:
    """Validate and save a profile under a name."""
    from ...options import Profile

    return _write_profile(svc, args.db, args.name, Profile.model_validate(args.profile))


@operation("profile_new", TemplateArgs, group="collections", light=True)
def _profile_new(svc: Service, args: TemplateArgs) -> dict[str, Any]:
    """Start a profile from a template."""
    from ...profile_templates import PROFILE_TEMPLATES

    if _profile_path(svc, args.db, args.name).exists():
        raise ConfigError(
            msg("a collection named {name!r} exists", name=args.name),
            field_path=("name",),
            input_value=args.name,
        )
    profile = PROFILE_TEMPLATES.get(args.template).make(args.name)
    update = {"site": svc.workspace(args.db).site.name}
    if args.output_dir and args.output_dir.strip():
        update["output_dir"] = args.output_dir.strip()
    return _write_profile(svc, args.db, args.name, profile.model_copy(update=update))


@operation("profile_add_batch", AddBatchArgs, group="collections", light=True)
def _profile_add_batch(svc: Service, args: AddBatchArgs) -> dict[str, Any]:
    """Add a query to a profile as a batch, replacing a batch of the same name. The
    profile's shared query still applies to it."""
    from ...options.profile import Batch

    profile = _load_profile(svc, args.db, args.profile)
    # Compared as a folder is on Windows and macOS: Cats beside cats would save into
    # cats' folder there, and a rename of one would move the other's files.
    taken = next(
        (n for n in profile.batches if n != args.batch and n.casefold() == args.batch.casefold()),
        None,
    )
    if taken is not None:
        raise ConfigError(
            msg(
                "{profile!r} already has a batch named {name!r}; choose another name",
                profile=args.profile,
                name=taken,
            ),
            field_path=("batch",),
            input_value=args.batch,
        )
    batches = dict(profile.batches)
    others = tuple(svc.db_name(d) for d in args.dbs)
    batches[args.batch] = Batch(
        query=_data(svc.query(args)),
        dest=args.dest or None,
        sites=others,
        combine=args.combine if others else "any",
        prefer=args.prefer if others else "order",
        shape_across=bool(others) and args.shape_across,
    )
    if _reports_use(profile, args.batch, batches[args.batch]):
        raise ConfigError(_reports_name(args.batch), field_path=("batch",), input_value=args.batch)
    return _write_profile(
        svc, args.db, args.profile, profile.model_copy(update={"batches": batches})
    )


@operation("profile_remove_batch", BatchArgs, group="collections", light=True)
def _profile_remove_batch(svc: Service, args: BatchArgs) -> dict[str, Any]:
    """Remove a batch from a profile. Files it saved stay where they are."""
    profile = _load_profile(svc, args.db, args.profile)
    if args.batch not in profile.batches:
        raise ConfigError(
            msg("{profile!r} has no batch {batch!r}", profile=args.profile, batch=args.batch),
            field_path=("batch",),
            input_value=args.batch,
        )
    batches = {k: v for k, v in profile.batches.items() if k != args.batch}
    return _write_profile(
        svc, args.db, args.profile, profile.model_copy(update={"batches": batches})
    )


def _check_batch_name(profile: Profile, root: Path, args: BatchRenameArgs, new: str) -> Any:
    """Refuse a name a batch cannot take; returns what makes a refusal of the name. Its
    own name it can take where that brings a folder of another name to it."""
    from ...paths import safe_name

    old = args.batch
    if old not in profile.batches:
        raise ConfigError(
            msg("{profile!r} has no batch {batch!r}", profile=args.profile, batch=old),
            field_path=("batch",),
            input_value=old,
        )

    def refuse(message: str) -> ConfigError:
        return ConfigError(message, field_path=("to",), input_value=args.to)

    if not new:
        raise refuse(msg("give the batch a name"))
    apart = profile.batches[old].dest not in (None, old) and _folder_follows(profile, root, old)
    if new == old and not (apart and args.folder == "rename"):
        raise refuse(msg("{name!r} is its name already", name=new))
    if safe_name(new) != new:
        raise refuse(
            msg(
                "{name!r} cannot be a folder name; try {name2!r}",
                name=new,
                name2=safe_name(new),
            )
        )
    # Compared as a folder is on Windows and macOS: Cats and cats are one there.
    taken = next((n for n in profile.batches if n != old and n.casefold() == new.casefold()), None)
    if taken is not None:
        raise refuse(
            msg(
                "{profile!r} already has a batch named {name!r}; choose another name",
                profile=args.profile,
                name=taken,
            )
        )
    if _reports_use(profile, new, profile.batches[old]):
        raise refuse(_reports_name(new))
    return refuse


def _reports_use(profile: Profile, name: str, batch: Batch) -> bool:
    """Whether the collection's reports use ``name``: a batch of that name would save
    into their folder, or keep its reports where run.json is -- whatever folder it is
    given now, as leaving or sharing one may give it its own later."""
    alone = profile.model_copy(update={"batches": {name: batch.model_copy(update={"dest": None})}})
    return alone.meets_the_reports(name)


def _reports_name(name: str) -> Any:
    """The refusal of a name the collection's reports use."""
    return msg("{name!r} is a name the collection's reports use; choose another name", name=name)


def _ledgers(svc: Service, db: str | None, profile: Profile) -> list[Any]:
    """The records a collection's saves are written in: one in each database its
    batches search."""
    if not profile.history.enabled:
        return []
    name = profile.history.name or profile.name
    sites = {svc.db_name(db), *(s for b in profile.batches.values() for s in b.sites)}
    return [svc.workspace(site).history(name) for site in sorted(sites) if svc.knows(site)]


def _check_not_saving(svc: Service, root: Path, folder: Path, *, undo: bool = False) -> None:
    """Refuse to rename a batch, or ``undo`` that, while a job, queued or running, works in the collection's
    folder ``root`` or in the batch's own ``folder``. It goes on by the names it started
    with: the folder it saves into, and its record, would part from the batch. A database's
    own jobs save no posts, even where the collection's folder is the database's."""

    def works_here(job: Any) -> bool:
        if job.state not in ("queued", "running") or not job.folder:
            return False
        at = Path(job.folder)
        return not job.operation.startswith("database_") and (
            at == root or at.is_relative_to(folder)
        )

    if any(works_here(job) for job in svc.jobs.list()):
        raise ConfigError(
            msg(
                "A job is working in this collection's folder. Undo the rename once it has finished."
            )
            if undo
            else msg(
                "A job is working in this collection's folder. Rename the batch once it has finished."
            ),
            field_path=("batch",),
        )


def _folder_follows(profile: Profile, root: Path, name: str) -> bool:
    """Whether a batch's folder is its to take along when it is renamed: its own, or one of
    another name, beside the other batches', that no other batch saves into or inside."""
    dest = profile.batches[name].dest
    if dest is None:
        return True
    if len(PurePath(dest).parts) != 1:  # the collection's folder itself, or one deeper
        return False
    folder = root / profile.batch_folder(name)
    theirs = [profile.batch_folder(n) for n in profile.batches if n != name]
    return not any(_same_folder(root / f, folder) or _saves_into(root, f, folder) for f in theirs)


def _rename_folder(was: Path, now: Path) -> str | None:
    """Rename a folder; or say why it can't take the name: another folder has it, or the
    system refuses."""
    if now.exists():
        # Only a change of letter case names the folder itself, where case is ignored.
        if not (was.name.casefold() == now.name.casefold() and now.samefile(was)):
            return msg(
                "there is a folder named {name!r} already; choose another name", name=now.name
            )
    try:
        was.rename(now)
    except OSError as err:
        log.info("the folder %s keeps its name: %s", was, err)
        return msg(
            "the folder {name!r} could not be renamed; close any program that has it open, and try again",
            name=was.name,
        )
    return None


def _saves_into(root: Path, relative: str, folder: Path) -> bool:
    """Whether a batch's folder, ``relative`` to the collection's ``root``, is ``folder``
    or inside it -- by letter case alone too, where case is ignored."""

    def same(path: Path) -> bool:
        try:
            return path.samefile(folder)
        except OSError:  # not there: not the folder
            return False

    rel = Path(relative)
    return any(same(root / p) for p in (rel, *rel.parents) if p != Path("."))


def _same_folder(path: Path, folder: Path) -> bool:
    """Whether two folders are one: the same folder on disk, or, while neither is there
    yet, names that differ in letter case at most (one folder where case is ignored)."""
    there = path.exists(), folder.exists()
    if all(there):
        return path.samefile(folder)
    return not any(there) and path.as_posix().casefold() == folder.as_posix().casefold()


def _shared(refuse: Any, new: str, batch: str) -> Exception:
    """The refusal of a name whose folder another batch saves into."""
    return refuse(
        msg(
            "{name!r} is the folder {batch!r} saves into; choose another name, or share that folder with Change the folder",
            name=new,
            batch=batch,
        )
    )


def _leave_folder(
    profile: Profile, root: Path, old: str, new: str, refuse: Any
) -> tuple[Batch, bool]:
    """A batch renamed and asked to leave its folder: the folder stays as it is, with its
    files and the record of them, and the batch saves into a new folder of its new name,
    unless another batch saves there. Returns the batch and whether a folder of its own
    stays behind."""
    batch = profile.batches[old].model_copy(update={"dest": None})
    now = root / profile.model_copy(update={"batches": {new: batch}}).batch_folder(new)
    taken = next(
        (
            n
            for n in profile.batches
            if n != old and _same_folder(root / profile.batch_folder(n), now)
        ),
        None,
    )
    if taken is not None:
        raise _shared(refuse, new, taken)
    was = root / profile.batch_folder(old)
    # Where case is ignored, Cats renamed cats still saves into the folder it left.
    return batch, was.is_dir() and not _same_folder(was, now)


@dataclass
class _Renaming:
    """What renaming a batch changed on the disk, to put exactly that back: at once, when
    the rename fails, or later, for Undo."""

    folders: list[tuple[Path, Path]] = field(default_factory=list)  # as they were, and are
    #: Each record relabelled, from and to which folder, and the rows it had of the second
    #: before: a folder deleted since. They aren't the rename's to put back.
    records: list[tuple[Any, Path, Path, Any]] = field(default_factory=list)
    folder: Path = Path()  # where the batch saves now
    before: bytes = b""  # the collection's file
    after: bytes = b""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def relabel(self, ledger: Any, was: Path, now: Path, stay: Any = None) -> None:
        """Record what was saved in the folder ``was`` under ``now``, but for the rows in
        ``stay``."""
        there = ledger._rows_of(now.as_posix())
        ledger._relabel(was.as_posix(), now.as_posix(), stay)
        self.records.append((ledger, was, now, there))

    def put_back(self) -> None:
        for ledger, was, now, there in reversed(self.records):
            ledger._relabel(now.as_posix(), was.as_posix(), there)
        for was, now in reversed(self.folders):
            now.rename(was)


def _rename_reports(profile: Profile, root: Path, old: str, new: str, done: _Renaming) -> None:
    """A batch's reports' folder takes its new name: a run reports on each batch in a
    folder of the batch's name, whatever its dest."""
    if not profile.reports.folder:
        return
    reports = root / profile.reports.folder
    if reports.resolve() == root.resolve():
        # Kept in the collection's own folder, a batch's reports are among saved files, in
        # the folder of its name: they went along if that folder is its own, and else stay.
        return
    old_reports, new_reports = reports / old, reports / new
    if (
        old_reports.is_dir()
        and not any(_saves_into(reports, n, old_reports) for n in profile.batches if n != old)
        and _rename_folder(old_reports, new_reports) is None
    ):
        done.folders.append((old_reports, new_reports))


def _take_folder_along(
    profile: Profile, root: Path, old: str, new: str, refuse: Any
) -> tuple[dict[str, Batch], tuple[Path, Path] | None, bool]:
    """A batch renamed together with its folder. Returns the collection's batches, still
    under their old names; the folder as it was and as it is now, if there was one to
    rename; and whether the folder stays instead, as another batch saves there too."""
    batch = profile.batches[old]
    others = {n: b for n, b in profile.batches.items() if n != old}
    # Batches given its folder with Change the folder; they go with it.
    carried = {
        n
        for n, b in others.items()
        if b.dest == old and profile.batch_folder(n) == profile.batch_folder(old)
    }
    taken = next(
        (
            n
            for n, b in others.items()
            if n not in carried and b.dest and b.dest.casefold() == new.casefold()
        ),
        None,
    )
    if taken is not None:
        raise _shared(refuse, new, taken)
    was = root / profile.batch_folder(old)
    batch = batch.model_copy(update={"dest": None})
    moved = None
    if was.is_dir():
        # Any other batch saving there -- one named Cats beside cats, where case is
        # ignored -- would lose its files to the new name: the folder stays.
        if any(_saves_into(root, profile.batch_folder(n), was) for n in others if n not in carried):
            return {**profile.batches, old: batch.model_copy(update={"dest": old})}, None, True
        renamed = profile.model_copy(update={"batches": {new: batch}})
        now = root / renamed.batch_folder(new)
        why = _rename_folder(was, now)
        if why is not None:
            raise refuse(why)
        moved = was, now
    follow = {n: others[n].model_copy(update={"dest": new}) for n in carried}
    return {**profile.batches, **follow, old: batch}, moved, False


@operation("profile_rename_batch", BatchRenameArgs, group="collections", light=True)
def _profile_rename_batch(svc: Service, args: BatchRenameArgs) -> dict[str, Any]:
    """Rename a batch. Its place in the run order and its search stay. Its folder takes
    the new name with it, and so does its reports' folder. The files in the folder, the
    record of what was saved there and the batches sharing it go with it, so nothing is
    fetched again. Or, asked to leave its folder, the folder stays as it is and the batch saves
    into a new folder of its new name, so the next run fetches everything again. Refused
    while a job works in the collection's folder, and where the folder cannot take the name
    (another folder has it, or a program has the folder open). A folder shared with another
    batch, or one inside another folder, stays as it is unless the batch is asked to leave
    it."""
    profile = _load_profile(svc, args.db, args.profile)
    old, new = args.batch, args.to.strip()
    root = collection_folder(svc, args.db, profile.output_dir)
    refuse = _check_batch_name(profile, root, args, new)
    _check_not_saving(svc, root, root / profile.batch_folder(old))

    batches = dict(profile.batches)
    kept = left = False
    moved: tuple[Path, Path] | None = None
    path = _profile_path(svc, args.db, args.profile)
    done = _Renaming(before=path.read_bytes())
    if args.folder == "leave":
        batches[old], left = _leave_folder(profile, root, old, new, refuse)
    elif _folder_follows(profile, root, old):
        batches, moved, kept = _take_folder_along(profile, root, old, new, refuse)
    if moved is not None:
        done.folders.append(moved)
    if args.folder == "rename":
        _rename_reports(profile, root, old, new, done)
    batches = {(new if n == old else n): b for n, b in batches.items()}
    try:
        # Validated whole, as a profile read from its file is.
        updated = type(profile).model_validate(
            profile.model_copy(update={"batches": batches}).model_dump()
        )
        if moved is not None:
            # What was saved there is recorded under the folder: the record goes with it.
            for ledger in _ledgers(svc, args.db, profile):
                done.relabel(ledger, *moved)
        written = _write_profile(svc, args.db, args.profile, updated)
    except BaseException:
        done.put_back()
        raise
    done.after, done.folder = path.read_bytes(), root / updated.batch_folder(new)
    # Only a rename the collection still stands as can be undone, after those since.
    earlier = svc.renames.get(path, [])
    svc.renames[path] = [*(earlier if earlier and earlier[-1].after == done.before else []), done]
    return {
        **written,
        "batch": new,
        "folder": updated.batch_folder(new),
        "folder_kept": kept,
        "folder_moved": moved is not None,
        "folder_left": left,
        "rename": done.id,  # for profile_rename_undo
    }


@operation("profile_rename_undo", RenameUndoArgs, group="collections", light=True)
def _profile_rename_undo(svc: Service, args: RenameUndoArgs) -> dict[str, Any]:
    """Undo a rename of a collection's batch: the collection, the folders the rename
    renamed and their record are put back, and no other folder is touched. Later renames
    are undone first. Refused once the collection was changed again or BooruLab was closed, while a job works in the
    collection's folder, and where a folder can't take its old name back."""
    from ...paths import atomic_write

    def refuse(message: str) -> ConfigError:
        return ConfigError(message, field_path=("name",), input_value=args.name)

    path = _profile_path(svc, args.db, args.name)
    renames: list[_Renaming] = svc.renames.get(path, [])
    stands = bool(renames) and path.exists() and path.read_bytes() == renames[-1].after
    if not stands or args.rename not in [r.id for r in renames]:
        # Of the rename, not the name: it's too late, where the other refusals may pass.
        raise ConfigError(
            msg("the rename can't be undone any more; rename the batch again instead"),
            field_path=("rename",),
            input_value=args.rename,
        )
    done = renames[-1]
    if done.id != args.rename:
        raise refuse(msg("a later rename in this collection has to be undone first"))
    root = collection_folder(svc, args.db, _load_profile(svc, args.db, args.name).output_dir)
    _check_not_saving(svc, root, done.folder, undo=True)
    back = _Renaming()
    try:
        for was, now in reversed(done.folders):
            why = _rename_folder(now, was)
            if why is not None:
                raise refuse(why)
            back.folders.append((now, was))
        for ledger, was, now, there in done.records:
            back.relabel(ledger, now, was, there)
        with atomic_write(path) as handle:
            handle.write(done.before)
    except BaseException:
        back.put_back()
        raise
    renames.pop()
    return {"name": args.name, "path": str(path)}


@operation("profile_set_batch_dest", BatchDestArgs, group="collections", light=True)
def _profile_set_batch_dest(svc: Service, args: BatchDestArgs) -> dict[str, Any]:
    """Move a batch to another folder: another batch's, to share it, or its own."""
    profile = _load_profile(svc, args.db, args.profile)
    if args.batch not in profile.batches:
        raise ConfigError(
            msg("{profile!r} has no batch {batch!r}", profile=args.profile, batch=args.batch),
            field_path=("batch",),
            input_value=args.batch,
        )
    batches = dict(profile.batches)
    # Checked as the batch is read: a folder outside the collection's is refused, the
    # message naming dest, the argument given.
    batches[args.batch] = type(batches[args.batch]).model_validate(
        {**batches[args.batch].model_dump(exclude_defaults=True), "dest": args.dest or None}
    )
    return _write_profile(
        svc, args.db, args.profile, profile.model_copy(update={"batches": batches})
    )


@operation("profile_set_batch_query", BatchQueryArgs, group="collections", light=True)
def _profile_set_batch_query(svc: Service, args: BatchQueryArgs) -> dict[str, Any]:
    """Change a batch's search. Its folder, its sites and how they combine stay as they
    are, and so do the files it saved; the profile's shared query still applies to it."""
    profile = _load_profile(svc, args.db, args.profile)
    if args.batch not in profile.batches:
        raise ConfigError(
            msg("{profile!r} has no batch {batch!r}", profile=args.profile, batch=args.batch),
            field_path=("batch",),
            input_value=args.batch,
        )
    batches = dict(profile.batches)
    batches[args.batch] = batches[args.batch].model_copy(update={"query": _data(svc.query(args))})
    # Validated whole, as a profile read from its file is.
    updated = type(profile).model_validate(
        profile.model_copy(update={"batches": batches}).model_dump()
    )
    return _write_profile(svc, args.db, args.profile, updated)


def _trash(svc: Service, db: str | None) -> Path:
    return _profiles_dir(svc, db) / ".trash"


@operation("profile_delete", NameArgs, group="collections", light=True)
def _profile_delete(svc: Service, args: NameArgs) -> dict[str, Any]:
    """Delete a collection. Its file is moved aside, so it can be restored; the files it
    saved stay where they are."""
    path = _profile_path(svc, args.db, args.name)
    if not path.exists():
        raise ConfigError(
            msg("no collection named {name!r}", name=args.name),
            field_path=("name",),
            input_value=args.name,
        )
    trash = _trash(svc, args.db)
    trash.mkdir(parents=True, exist_ok=True)
    path.replace(trash / path.name)
    return {"deleted": args.name}


@operation("profile_restore", NameArgs, group="collections", light=True)
def _profile_restore(svc: Service, args: NameArgs) -> dict[str, Any]:
    """Bring back a deleted collection."""
    target = _profile_path(svc, args.db, args.name)
    kept = _trash(svc, args.db) / target.name
    if not kept.exists():
        raise ConfigError(
            msg("no deleted collection named {name!r}", name=args.name),
            field_path=("name",),
            input_value=args.name,
        )
    if target.exists():
        raise ConfigError(
            msg("a collection named {name!r} exists", name=args.name),
            field_path=("name",),
            input_value=args.name,
        )
    kept.replace(target)
    return {"restored": args.name}


@operation("profile_set_query", SharedQueryArgs, group="collections", light=True)
def _profile_set_query(svc: Service, args: SharedQueryArgs) -> dict[str, Any]:
    """Replace a profile's shared query: what every batch uses unless it says otherwise."""
    profile = _load_profile(svc, args.db, args.profile)
    return _write_profile(
        svc, args.db, args.profile, profile.model_copy(update={"query": _data(svc.query(args))})
    )
