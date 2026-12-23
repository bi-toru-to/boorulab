"""The app itself: what this server offers, settings, themes, jobs, post lists, file
pickers, opening folders, memory and the thumbnail cache.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any
from ...errors import ConfigError
from ...operations import OPERATIONS, jsonable, operation

if TYPE_CHECKING:
    from .. import Service
    from ...events import Cancellation, Reporter
from .args import (
    DbArgs,
    JobArgs,
    ListAddArgs,
    ListArgs,
    ListFromFilesArgs,
    ListLinkArgs,
    LocaleArgs,
    NoArgs,
    PickArgs,
    RevealArgs,
    SettingsArgs,
)
from .collections import _load_profile, collection_folder
from ... import i18n
from ...i18n import msg


@operation("info", NoArgs, group="app", light=True, words=frozenset({"help"}))
def _info(svc: Service, args: NoArgs) -> dict[str, Any]:
    """What this server offers: its version, its databases (``default_db`` is None
    until one is added) and its extensions."""
    from ... import __version__
    from ...extension_api import API_VERSION

    from ...extension_api import extensions_dir

    return {
        "version": __version__,
        "api": API_VERSION,
        "databases": svc.databases(),
        "default_db": svc.default_db,
        "live": svc.live_sources(),
        "extensions_dir": str(extensions_dir()),
        "config_dir": str(svc.config_dir),
        # An extension's name and description in the user's language, from its own
        # locales (``boorulab locale update --extension`` collects them).
        "extensions": [
            i18n.localize(e.as_dict(), fields=frozenset({"name", "description"}))
            for e in svc.extensions
        ],
        "operations": [
            {"name": o.name, "help": o.help, "job": o.job, "group": o.group} for o in OPERATIONS
        ],
        # Settings extensions brought from Python, each with the extension it is whose:
        # the app shows them in Settings as their own.
        "settings": _extension_settings(svc),
    }


def _extension_settings(svc: Service) -> list[dict[str, Any]]:
    from ..extension_settings import SETTINGS

    owners = {name: e.id for e in svc.extensions for name in e.contributed.get("settings", [])}
    return [
        i18n.localize(
            s.as_dict(owners.get(s.name)), fields=frozenset({"label", "help", "sectionLabel"})
        )
        for s in SETTINGS
    ]


@operation("operations", NoArgs, group="app", light=True)
def _operations(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """Every operation with the JSON Schema of its input."""
    return [op.describe() for op in OPERATIONS]


@operation("settings", NoArgs, group="app", light=True)
def _settings(svc: Service, args: NoArgs) -> dict[str, Any]:
    """The app's settings, and a note if their file could not be read."""
    settings = svc.settings.load()
    return {"settings": settings.model_dump(), "problem": svc.settings.problem}


@operation("settings_update", SettingsArgs, group="app", light=True)
def _settings_update(svc: Service, args: SettingsArgs) -> dict[str, Any]:
    """Change some of the app's settings. One an extension registered is checked first."""
    from ..extension_settings import check_patch

    check_patch(args.patch)
    return {"settings": svc.settings.update(args.patch).model_dump(), "problem": None}


@operation("locale", LocaleArgs, group="app", light=True)
def _locale(svc: Service, args: LocaleArgs) -> dict[str, Any]:
    """The app's language and its texts: the one asked for or chosen in the settings, or
    with "system" the first of the browser's there is a file of; English otherwise.
    Only translated texts are sent: the app shows the rest in English."""
    from ... import i18n

    lang = i18n.resolve(args.want or svc.settings.load().language, args.accept)
    about = next((x for x in i18n.languages() if x["code"] == lang), None) or {}
    strings = {} if lang in (i18n.ENGLISH, i18n.PSEUDO) else i18n.catalog(lang).strings
    return {
        "lang": lang,
        "dir": about.get("dir", "ltr"),
        "name": about.get("name", lang),
        "machine": about.get("machine", False),
        "strings": strings,
    }


@operation("languages", NoArgs, group="app", light=True)
def _languages(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """Every language there is a file of (built in, an extension's, or in the config
    folder's locales), with how much of BooruLab each translates."""
    from ... import i18n

    return i18n.languages()


@operation("themes", NoArgs, group="app", light=True, words=True)
def _themes(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """The colour themes: the built-in ones and any CSS file in the user's themes
    folder."""
    return svc.themes()


@operation("jobs", NoArgs, group="app", light=True)
def _jobs(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """Every job still remembered, newest first."""
    return [jsonable(job.as_dict()) for job in svc.jobs.list()]


@operation("lists", NoArgs, group="lists", light=True)
def _lists(svc: Service, args: NoArgs) -> list[dict[str, Any]]:
    """The post lists: name, file, how many posts, whether linked."""
    from ...lists import PostLists

    return PostLists().names()


@operation("list_add", ListAddArgs, group="lists", light=True)
def _list_add(svc: Service, args: ListAddArgs) -> dict[str, Any]:
    """Add posts to a list, creating it."""
    from ...lists import PostLists

    return {"name": args.name, "count": PostLists().add(args.name, args.entries)}


def _folder_of(svc: Service, args: ListFromFilesArgs) -> Path:
    """The folder to read, or a ConfigError before the job starts."""
    folder = Path(args.folder).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ConfigError(
            msg("no folder at {folder}; give the whole path", folder=folder),
            field_path=("folder",),
            input_value=args.folder,
        )
    return folder


@operation(
    "list_from_files",
    ListFromFilesArgs,
    job=True,
    group="lists",
    title=lambda a: msg("Find the posts for {folder}", folder=a.folder),
    check=lambda svc, args: _folder_of(svc, args) and None,
)
def _list_from_files(
    svc: Service, args: ListFromFilesArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Make a post list of the files in a folder, by their md5s, and count the posts
    the database has for them. list:NAME then searches the posts they are, and
    -list:NAME leaves them out."""
    from ...events import Stage
    from ...filehash import files_in
    from ...lists import PostLists
    from ...options.query import query_model
    from ...registry import POST

    paths = files_in(_folder_of(svc, args), recursive=args.recursive)
    with Stage(
        msg("hash"), reporter=reporter, total=len(paths), unit=msg("files"), cancel=cancel
    ) as stage:
        made = PostLists().from_files(args.name, paths, progress=stage.advance, cancel=cancel)
    found = svc.workspace(args.db).count(query_model(POST)(in_lists=[args.name]))
    return {"name": args.name, **made, "found": found}


@operation("list_link", ListLinkArgs, group="lists", light=True)
def _list_link(svc: Service, args: ListLinkArgs) -> dict[str, Any]:
    """Name a file kept elsewhere as a list; it is read in place on every search."""
    from ...lists import PostLists

    return {"name": args.name, "path": str(PostLists().link(args.name, args.path))}


@operation("list_delete", ListArgs, group="lists", light=True)
def _list_delete(svc: Service, args: ListArgs) -> dict[str, Any]:
    """Forget a list. A linked file stays where it is."""
    from ...lists import PostLists

    return {"deleted": PostLists().delete(args.name)}


@operation("list_open", ListArgs, group="lists", light=True)
def _list_open(svc: Service, args: ListArgs) -> dict[str, Any]:
    """Open a list's file in the system's text editor."""
    from ...lists import list_file

    path = list_file(args.name)
    if not path.is_file():
        raise ConfigError(
            msg("no post list {name!r}", name=args.name),
            field_path=("name",),
            input_value=args.name,
        )
    return {"opened": str(open_text(path))}


@operation("job_resume", JobArgs, group="app", light=True)
def _job_resume(svc: Service, args: JobArgs) -> dict[str, Any]:
    """Start a stopped, failed or finished job's work again, as a new job. Saving
    carries on where it stopped: files already there are skipped, partial ones resumed."""
    job = svc.jobs.get(args.id)
    if job.state in ("queued", "running"):
        raise ConfigError(msg("that job is still running"), field_path=("id",), input_value=args.id)
    if job.rerun is None:
        raise ConfigError(
            msg("that job cannot be started again"), field_path=("id",), input_value=args.id
        )
    return jsonable(job.rerun().as_dict())


@operation("job_cancel", JobArgs, group="app", light=True)
def _job_cancel(svc: Service, args: JobArgs) -> dict[str, Any]:
    """Ask a running job to stop at its next checkpoint; what it saved is kept."""
    return jsonable(svc.jobs.cancel(args.id).as_dict())


def reveal(path: Path) -> Path:
    """Open a folder in the system's file manager: the nearest folder that exists.

    Only ever a folder. The path may come from a collection someone else wrote, and the
    system's "open" runs a program, a script or a shortcut it is given; so a file is
    never opened -- the folder holding it is.
    """
    import os
    import subprocess
    import sys

    path = Path(path).resolve()
    while not path.is_dir() and path.parent != path:
        path = path.parent
    if sys.platform == "win32":
        # Explorer told to open a folder shows it; given anything else it would run it.
        os.startfile(path, "explore")  # noqa: S606 - a folder, checked just above
    elif sys.platform == "darwin":
        # A folder named like a bundle (x.app) would be launched by "open"; -R shows it
        # in its own folder instead.
        subprocess.Popen(["open", "-R", str(path)] if path.suffix else ["open", str(path)])  # noqa: S603 -- a fixed system program, given a resolved path
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607 -- a fixed system program, given a resolved path; the system's own opener, by its fixed name
    return path


def open_text(path: Path) -> Path:
    """Open a text file in a text editor -- as text, never run, whatever its name says.

    A list can be a link to a file anywhere, so the file is not trusted to be what its
    name says: Notepad on Windows and TextEdit's choice on macOS show any file as text.
    Elsewhere there is no one text editor to name, so a ``.txt`` goes to the desktop's
    handler for text and anything else is shown in its folder instead.
    """
    import subprocess
    import sys

    path = Path(path).resolve()
    if sys.platform == "win32":
        subprocess.Popen(["notepad.exe", str(path)])  # noqa: S603, S607 -- a fixed system program, given a resolved path; the system's own opener, by its fixed name
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-t", str(path)])  # noqa: S603, S607 -- a fixed system program, given a resolved path; the system's own opener, by its fixed name
    elif path.suffix.lower() == ".txt":
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607 -- a fixed system program, given a resolved path; the system's own opener, by its fixed name
    else:
        return reveal(path.parent)
    return path


@operation("pick_file", PickArgs, group="app", light=True)
def _pick_file(svc: Service, args: PickArgs) -> dict[str, Any]:
    """Ask for a file in the system's own file dialog, on the computer the app runs on.
    A page cannot learn a file's path from the browser's picker; this dialog can.
    ``path`` is None when the dialog is cancelled."""
    from ..pick import pick_file

    return {"path": pick_file(args.title)}


@operation("pick_folder", PickArgs, group="app", light=True)
def _pick_folder(svc: Service, args: PickArgs) -> dict[str, Any]:
    """Ask for a folder in the system's own dialog; ``path`` is None if cancelled."""
    from ..pick import pick_folder

    return {"path": pick_folder(args.title)}


@operation("pick_close", NoArgs, group="app", light=True)
def _pick_close(svc: Service, args: NoArgs) -> dict[str, Any]:
    """Close the file or folder dialog the app has open, as its Cancel would: for one the
    person can't find, which would otherwise keep its request waiting. ``closed`` says
    whether one was open."""
    from ..pick import close_dialog

    return {"closed": close_dialog()}


@operation("reveal", RevealArgs, group="app", light=True)
def _reveal(svc: Service, args: RevealArgs) -> dict[str, Any]:
    """Open a job's, a collection's, a database's or one of the app's own folders in the
    file manager. Only folders the server itself knows are opened, never a path the
    page sends."""
    if args.folder == "database":
        path = svc.root(args.db)
    elif args.folder:
        from ...extension_api import extensions_dir
        from ...lists import lists_dir
        from ...sites import sites_dir

        path = {
            "extensions": extensions_dir(),
            "themes": svc.themes_dir(),
            "locales": svc.config_dir / "locales",
            "lists": lists_dir(),
            "sites": sites_dir(),
            "config": svc.config_dir,
        }[args.folder]
        path.mkdir(parents=True, exist_ok=True)
    elif args.job is not None:
        folder = svc.jobs.get(args.job).folder
        if not folder:
            raise ConfigError(msg("that job writes no folder"), field_path=("job",))
        path = Path(folder)
    elif args.profile:
        profile = _load_profile(svc, args.db, args.profile)
        path = collection_folder(
            svc,
            args.db,
            profile.batch_dest(args.batch) if args.batch else profile.output_dir,
        )
    else:
        raise ConfigError(msg("name a folder, a job or a collection"), field_path=("folder",))
    return {"opened": str(reveal(path))}


@operation("memory", NoArgs, group="app", light=True)
def _memory(svc: Service, args: NoArgs) -> dict[str, Any]:
    """The memory the app holds now, in bytes."""
    from ...memory import process_rss

    return {"rss": process_rss()}


@operation("thumbnail_cache", DbArgs, group="app", light=True)
def _thumbnail_cache(svc: Service, args: DbArgs) -> dict[str, Any]:
    """How much the database's thumbnail cache holds on disk."""
    folder = svc.workspace(args.db).thumbnail_dir()
    files = [p for p in folder.rglob("*") if p.is_file()] if folder.is_dir() else []
    return {
        "folder": str(folder),
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
    }


@operation("thumbnail_cache_clear", DbArgs, group="app", light=True)
def _thumbnail_cache_clear(svc: Service, args: DbArgs) -> dict[str, Any]:
    """Delete the database's cached thumbnails; they are fetched again when needed."""
    import shutil

    folder = svc.workspace(args.db).thumbnail_dir()
    removed = sum(1 for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0
    if folder.is_dir():
        shutil.rmtree(folder)
    return {"removed": removed}


@operation("release_memory", NoArgs, group="app", light=True)
def _release_memory(svc: Service, args: NoArgs) -> dict[str, Any]:
    """Let go of what is kept in memory to make repeated searches fast: searches stay
    correct and start cold. Files on disk, such as the thumbnail cache, are not touched."""
    import gc

    from ...memory import process_rss

    before = process_rss()
    svc.release_memory()
    gc.collect()
    return {"before": before, "after": process_rss()}
