"""The ``run`` and ``profile`` subcommands: a saved profile, executed.

The hybrid the library was built for. A profile is plain JSON that a recipe
(``profile.save(...)``), a GUI or a text editor writes; ``boorulab run`` executes it --
every batch through its stages, with the same progress display and the same report
``ws.run(profile)`` gives a recipe. ``boorulab profile init`` writes a starting point.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import sys
from pathlib import Path

from .cli_logs import report_error
from .units import EXIT_INTERRUPTED
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .events import Reporter
    from .workspace import Workspace
    from .gallery import GallerySet
    from .options.profile import Profile
    from .runner.plan import RunPlan
    from .runner.report import RunReport


def _where(exc: BaseException) -> str:
    path = getattr(exc, "field_path", ())
    return f"\n  at {'.'.join(map(str, path))}" if path else ""


def _load(path: str) -> tuple:
    from pydantic import ValidationError

    from .options import Profile

    try:
        return Profile.load(path), None
    except FileNotFoundError:
        return None, f"no profile at {path}; 'boorulab profile init {path}' writes one"
    except ValidationError as exc:
        item = exc.errors()[0]
        where = ".".join(str(p) for p in item.get("loc", ())) or "profile"
        message = str(item.get("msg", exc)).removeprefix("Value error, ")
        return None, f"{path}: {where}: {message}"
    except ValueError as exc:  # malformed JSON
        return None, f"{path} is not valid JSON: {exc}"


def _cmd_run(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .workspace import Workspace

    profile, problem = _load(args.profile)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    if args.gallery and not args.dry_run:
        print(
            "error: --gallery shows what a run would take; use it with --dry-run", file=sys.stderr
        )
        return 2
    try:
        workspace = Workspace(args.root).load_db()
        args.sites, args.home = _other_sites(args, profile)
        if args.dry_run:
            _dry_run(args, workspace, profile)
            return 0
        _warn(args, workspace, profile)
    except BooruLabError as exc:
        print(f"error: {exc}{_where(exc)}", file=sys.stderr)
        return 2
    report, code = _execute(args, workspace, profile)
    if report is None:
        return code
    _print_report(args, profile, report)
    return 0 if report.ok else 1


def _other_sites(args: argparse.Namespace, profile: Profile) -> tuple[dict, str | None]:
    """The other databases the profile's batches search, loaded, and this one's name
    among them. Found in the app's list of databases, or given with ``--db NAME=PATH``,
    which wins; this one's name is ``--home``, else its name in that list, else its
    site's. Only the databases a batch names are loaded; one that can't be found is
    left for the run's check to name."""
    from ._config import config_dir
    from .cli_app import _databases
    from .service.databases import DatabaseList
    from .workspace import Workspace

    wanted = {site for batch in profile.batches.values() for site in batch.sites}
    known: dict[str, Path] = DatabaseList(config_dir() / "app" / "databases.json").load()
    if args.db:
        known.update({name: Path(path) for name, path in _databases(args).items()})
    home = args.home
    if home is None:
        here = Path(args.root).resolve()
        home = next((name for name, path in known.items() if Path(path).resolve() == here), None)
    loaded = {name: Workspace(known[name]).load_db() for name in sorted(wanted) if name in known}
    return loaded, home


def _dry_run(args: argparse.Namespace, workspace: Workspace, profile: Profile) -> None:
    """Print what a run would take, and write its galleries if asked."""
    plan = workspace.plan(profile, only=args.only, sites=args.sites, home=args.home)
    galleries = _write_galleries(args, workspace, profile, plan) if args.gallery else None
    if args.json:
        data = plan.as_dict()
        if galleries is not None:
            data["galleries"] = galleries.as_dict()
        print(json.dumps(data, indent=2, default=str))
        return
    print(plan.describe())
    if galleries is not None:
        print(galleries.describe())


def _warn(args: argparse.Namespace, workspace: Workspace, profile: Profile) -> None:
    """Check the profile as the run will, so an error names its place in it; then
    print the warnings a dry run lists, so a run is not quieter."""
    from .runner import prepare, profile_diagnostics

    prepared = prepare(workspace, profile, args.only, sites=args.sites, home=args.home)
    warnings = [item.message for item in profile_diagnostics(profile)]
    for name, query in prepared.queries.items():
        where = f"batch {name!r}: " if profile.batches else ""
        warnings += [where + item.message for item in workspace.diagnose(query)]
    if not args.json:
        for message in warnings:
            print(f"warning: {message}", file=sys.stderr)


def _execute(args: argparse.Namespace, workspace: Workspace, profile: Profile) -> tuple:
    """Run the profile with a progress display: (its report, None), or (None, the exit
    status) when it was stopped or failed."""
    from .errors import BooruLabError, RunFailed
    from .events import Cancellation
    from .reporters import PlainReporter, RichReporter

    reporter = PlainReporter() if args.plain else RichReporter()
    cancel = Cancellation()
    try:
        with reporter if isinstance(reporter, RichReporter) else nullcontext():
            report = workspace.run(
                profile,
                only=args.only,
                reporter=reporter,
                cancel=cancel,
                sites=args.sites,
                home=args.home,
            )
            return report, None
    except KeyboardInterrupt:
        cancel.cancel()
        print(
            "\ninterrupted; partial files are kept, and running the profile again resumes them",
            file=sys.stderr,
        )
        return None, EXIT_INTERRUPTED
    except RunFailed as exc:
        if exc.report is not None and not args.json:
            print(exc.report.describe())
        print(f"error: {exc}{_where(exc)}", file=sys.stderr)
        return None, 1
    except BooruLabError as exc:
        print(f"error: {exc}{_where(exc)}", file=sys.stderr)
        return None, 2


def _print_report(args: argparse.Namespace, profile: Profile, report: RunReport) -> None:
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, default=str))
    else:
        print()
        print(report.describe())
        if profile.reports.folder:
            print(f"  reports in {Path(profile.output_dir) / profile.reports.folder}")
        if report.failures:
            print(f"  {report.failures} item(s) failed; run the profile again to retry")


def _write_galleries(
    args: argparse.Namespace, workspace: Workspace, profile: Profile, plan: RunPlan
) -> GallerySet:
    """Each batch's first posts as a page of thumbnails, and an index of the pages."""
    from .cli_query import warn_remote_gallery
    from .gallery import write_profile_galleries
    from .reporters import PlainReporter, RichReporter

    def write(reporter: Reporter | None = None) -> GallerySet:
        return write_profile_galleries(
            workspace,
            profile,
            args.gallery,
            only=args.only,
            limit=args.gallery_limit,
            thumbnails=args.thumbnails,
            plan=plan,
            reporter=reporter,
            sites=args.sites,
            home=args.home,
        )

    warn_remote_gallery(args, workspace.site)
    if args.thumbnails == "remote":
        return write()
    if args.plain:
        return write(PlainReporter())
    with RichReporter() as reporter:  # on stderr, so --json stays clean
        return write(reporter)


def _cmd_profile_init(args: argparse.Namespace) -> int:
    from .errors import ConfigError
    from .profile_templates import profile_from_template

    path = Path(args.path)
    if path.exists() and not args.force:
        print(f"error: {path} exists; --force replaces it", file=sys.stderr)
        return 1
    try:
        profile = profile_from_template(args.template, args.name or path.stem)
    except ConfigError as exc:
        report_error(exc)
        return 2
    profile.save(path)
    print(f"wrote {path} from the {args.template!r} template. Edit it, then:")
    print(f"  boorulab run {path} --dry-run")
    return 0


def _template_lines() -> str:
    from .profile_templates import PROFILE_TEMPLATES

    return "\n".join(f"  {t.name:<16} {t.help}" for t in PROFILE_TEMPLATES)


def _stage_lines() -> str:
    from .runner import STAGES

    return "\n".join(f"  {spec.name:<10} {spec.help}" for spec in STAGES)


def add_run_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab run`` and ``profile init`` to the command line."""
    parser = subparsers.add_parser(
        "run",
        help="run a saved profile: every batch through its stages",
        description=(
            "Runs a profile saved as JSON (by a recipe's profile.save(), a GUI, or "
            "'boorulab profile init'). Every batch is checked before any starts; each then "
            "goes through the profile's stages in turn."
        ),
        epilog="stages:\n" + _stage_lines(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("profile", metavar="PROFILE", help="the profile's JSON file")
    parser.add_argument("--root", default=".", help="workspace directory")
    parser.add_argument("--only", nargs="+", metavar="BATCH", help="run only these batches")
    parser.add_argument(
        "--db",
        action="append",
        metavar="NAME=PATH",
        help="another database a batch searches, by the name its 'sites' uses; "
        "repeatable. Without it, the app's list of databases is used",
    )
    parser.add_argument(
        "--home",
        metavar="NAME",
        help="this database's name among a batch's sites; by default its name in the "
        "app's list of databases, else its site's name",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="count posts and bytes per batch and describe each stage; "
        "write nothing but --gallery's pages",
    )
    parser.add_argument(
        "--plain", action="store_true", help="line-per-event output instead of progress bars"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool; the first scan of a session holds about "
        "75 to 100 MB per thread (16 threads: +1.2 GB, 4: +0.4 GB)",
    )
    from .cli_query import add_gallery_flags

    add_gallery_flags(
        parser,
        what="with --dry-run: write each batch's first posts as an HTML page "
        "of thumbnails into this folder, with an index.html linking them",
    )
    parser.set_defaults(func=_cmd_run)

    profile = subparsers.add_parser("profile", help="create profiles")
    profile_subs = profile.add_subparsers(dest="profile_command", required=True)
    init = profile_subs.add_parser(
        "init",
        help="write a starting profile, every field shown with its default",
        epilog="templates:\n" + _template_lines(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    init.add_argument("path", metavar="PATH", help="where to write the JSON")
    init.add_argument("--name", help="the profile's name (default: the file's name)")
    init.add_argument(
        "--template",
        default="starter",
        metavar="NAME",
        help="what to start from (default: starter); listed below",
    )
    init.add_argument("--force", action="store_true", help="replace an existing file")
    init.set_defaults(func=_cmd_profile_init)
