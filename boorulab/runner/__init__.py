"""Running a whole job: every batch of a profile through its stages, in one call.

The stages have always been ordinary functions -- ``ws.collect``, ``ws.download``,
``ws.write_tag_files``, ``ws.resize``, ``ws.history(...).record`` -- and a recipe can
still call them one at a time. This module is the wiring between them, written once
so that neither a recipe nor a GUI has to re-derive it:

* **Everything is checked before anything runs.** Every batch's query is validated
  against the database and every stage's options are checked, so a misspelt tag in
  the fifth batch fails before the first byte of the first is downloaded -- the
  virtue of collecting every batch before downloading any, without its cost.
* **Batches run one at a time, all the way through.** The criteria the batches share
  are filtered once (``collect_many``'s trick, kept in the filter cache), then each
  batch narrows that, goes through every stage, and is let go before the next starts.
  Only one batch's posts are in memory at once, and a cancelled run leaves whole
  batches behind.
* **Each stage gets what the earlier ones produced.** The tag writer names sidecars
  after the files that actually landed, the resize stage takes exactly those files,
  and the ledger records the downloader's own verdict rather than the selection.

Stages are a registry, like filters. A stage nobody has thought of yet -- a caption
model, a manifest for another tool, an archive step -- is one
:func:`register_stage` call; a profile then lists it by name and carries its options
as plain data in ``stage_options``, so a GUI renders its form from the options model.

The parts: :mod:`.stages` (the registry), :mod:`.builtin` (the built-in stages),
:mod:`.plan` (a dry run) and :mod:`.report` (what a run did); this module prepares and
runs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

import polars as pl

from ..diagnostics import Diagnostic
from ..engine import with_seed
from ..errors import Cancelled, ConfigError, RunFailed, message_arg
from ..events import (
    NEVER_CANCELLED,
    BatchReporter,
    Cancellation,
    NullReporter,
    Reporter,
    RunStarted,
    Stage,
)
from ..options import Profile
from . import builtin  # noqa: F401 -- registers the built-in stages
from .stages import (
    SELECT,
    STAGES,
    StageContext,
    StageSpec,
    chosen_stages,
    describe_stages,
    register_stage,
    stage,
)
from .report import BatchResult, RunReport, _save_quietly, _save_table, _write_post_ids
from .plan import BatchPlan, RunPlan, space_diagnostics
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..catalog import Translation
    from ..collect import PostSet
    from ..options import QueryBase
    from ..workspace import Workspace
    from ..sites.base import Site
    from ..history import History


# ------------------------------------------------------------------ preparation


@dataclass
class _Prepared:
    queries: dict[str, QueryBase]
    stages: list[tuple[StageSpec, Any]]


def _reraised(exc: ConfigError, message: str, field_path: tuple) -> ConfigError:
    """The same kind of error -- an UnknownTagError stays one -- with a new path."""
    try:
        return type(exc)(message, field_path=field_path, input_value=exc.input_value)
    except TypeError:  # pragma: no cover - a subclass with its own constructor
        return ConfigError(message, field_path=field_path, input_value=exc.input_value)


def _batch_error(profile: Profile, batch: str, exc: ConfigError) -> ConfigError:
    """The same error, its field path pointing into the profile rather than a query."""
    path = profile.query_field_path(batch, tuple(exc.field_path))
    message = (
        msg("batch {batch!r}: {error}", batch=batch, error=message_arg(exc))
        if profile.batches
        else message_arg(exc)
    )
    return _reraised(exc, message, path)


def resolve_stages(profile: Profile) -> list[tuple[StageSpec, Any]]:
    """The stages a profile runs, in registered order, each with its checked options."""
    chosen: list[tuple[StageSpec, Any]] = []
    for index, name in enumerate(profile.stages):
        if name not in STAGES:
            raise ConfigError(
                msg(
                    "unknown step {name!r}; available: {stages}",
                    name=name,
                    stages=", ".join(STAGES.names()),
                ),
                field_path=("stages", index),
                input_value=name,
            )
        spec = STAGES.lookup(name)
        if spec.enabled is not None and not spec.enabled(profile):
            continue
        chosen.append((spec, spec.options_for(profile)))
    return sorted(chosen, key=lambda pair: (pair[0].order, pair[0].name))


def prepare(
    workspace: Workspace,
    profile: Profile,
    only: Iterable[str] | None = None,
    *,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
) -> _Prepared:
    """Check a whole profile against a loaded workspace, touching nothing on disk.

    Raises the first problem as a ConfigError whose ``field_path`` points into the
    profile -- ``("batches", "forest", "query", "require")`` -- so a UI can mark the
    widget, and a run never starts on a profile that would fail halfway.
    """
    from ..engine import validate

    workspace._require_loaded()
    site = workspace.site
    if profile.site is not None and profile.site != site.name:
        raise ConfigError(
            msg(
                "this collection is written for {site!r}, and the workspace's database was built as {name!r}; open a {site} database, or clear the collection's site to run it on any",
                site=profile.site,
                name=site.name,
            ),
            field_path=("site",),
            input_value=profile.site,
        )
    # A batch in random order gets its seed now, so the run's record can say it.
    queries = {name: with_seed(q) for name, q in profile.compile_queries(only).items()}
    for name, query in queries.items():
        try:
            validate(query, workspace.context(query))
        except ConfigError as exc:
            raise _batch_error(profile, name, exc) from None
    stages = resolve_stages(profile)
    for spec, options in stages:
        if spec.check is not None:
            try:
                _run_check(spec.check, options, profile, site)
            except ConfigError as exc:
                raise _reraised(
                    exc,
                    msg("step {name!r}: {error}", name=spec.name, error=message_arg(exc)),
                    tuple(exc.field_path),
                ) from None
    _check_other_sites(workspace, profile, queries, stages, sites, home)
    return _Prepared(queries=queries, stages=stages)


def _check_other_sites(
    workspace: Workspace,
    profile: Profile,
    queries: Mapping[str, QueryBase],
    stages: list[tuple[StageSpec, Any]],
    sites: Mapping[str, Workspace] | None,
    home: str | None,
) -> None:
    """A batch searching several sites runs every stage on each of them: each must be
    found, and each stage's options must suit each site -- an e621 attribute in a file
    name, a category another site lacks -- before anything runs."""
    from .sites import databases_for, home_name

    for name in queries:
        if not profile.batch_sites(name)[0]:
            continue
        dbs = databases_for(profile, name, workspace, sites, home_name(workspace, home))
        for db, other in dbs.items():
            # This database's own tag file options, where the profile sets some.
            own = profile.for_site(db)
            if other is workspace and own is profile:
                continue
            other._require_loaded()
            for spec, options in _for_site(_Prepared({}, stages), own).stages:
                if spec.check is None:
                    continue
                try:
                    _run_check(spec.check, options, own, other.site)
                except ConfigError as exc:
                    raise _reraised(
                        exc,
                        msg(
                            "step {name!r}, for {db!r}: {error}",
                            name=spec.name,
                            db=db,
                            error=message_arg(exc),
                        ),
                        tuple(exc.field_path),
                    ) from None


def _run_check(check: Callable, options: Any, profile: Profile, site: Site) -> None:
    """Call a stage's check, giving it the site if it takes one -- a check written
    before sites existed takes ``(options, profile)`` and still works."""
    import inspect

    try:
        takes_site = "site" in inspect.signature(check).parameters
    except (TypeError, ValueError):  # pragma: no cover - a builtin or C callable
        takes_site = False
    if takes_site:
        check(options, profile, site=site)
    else:
        check(options, profile)


def profile_diagnostics(profile: Profile) -> list[Diagnostic]:
    """What is worth saying about a profile that is not an error. Pure."""
    from ..diagnostics import naming_diagnostics

    found = (
        [
            Diagnostic(d.kind, d.message, ("download", *d.field_path), d.severity, d.detail)
            for d in naming_diagnostics(profile.download)
        ]
        if "download" in profile.stages
        else []
    )
    if (
        "resize" in profile.stages
        and "download" in profile.stages
        and profile.images.delete_original
        and profile.download.cdn.variant != "original"
        and not (profile.history.enabled and profile.history.skip_obtained)
    ):
        found.append(
            Diagnostic(
                kind="redownload",
                message=(
                    msg(
                        "the resize step deletes the downloaded files, and a resized {variant} file cannot be told apart from a stale one, so the next run fetches them again; turn on “Leave out posts saved here before” (history.skip_obtained) to leave out what an earlier run saved",
                        variant=profile.download.cdn.variant,
                    )
                    if profile.history.enabled
                    # Without a ledger nothing says the resized files are this
                    # collection's, so the download keeps them as files in its way.
                    else msg(
                        "the resize step replaces the downloaded files, and without a record of what was saved nothing says the resized {variant} files are this collection's, so the next run leaves each one and reports it as in the way; keep the record (history.enabled) and turn on “Leave out posts saved here before” (history.skip_obtained)",
                        variant=profile.download.cdn.variant,
                    )
                ),
                field_path=(
                    "history",
                    "enabled" if not profile.history.enabled else "skip_obtained",
                ),
            )
        )
    return found


# ----------------------------------------------------------------------- the run


def _obtained(
    ledger: History | None, folder: str | Path, *, unfinished: bool = False
) -> pl.Series | None:
    """Ids this ledger says an earlier run saved into this batch's folder, every step
    done -- with ``unfinished``, also those whose file landed in a save that stopped
    before its later steps (the folder's own files, though not yet "saved before"). A
    folder that is gone has nothing in it: its record is set aside, and the batch starts
    afresh -- the record is for files moved or replaced, not for a folder deleted."""
    from ..history import IN_FOLDER, ON_DISK

    if ledger is None or not ledger.exists or not Path(folder).exists():
        return None
    ids = ledger.ids_in(Path(folder).as_posix(), IN_FOLDER if unfinished else ON_DISK)
    return ids if ids.len() else None


class _Unfinished:
    """The downloads a batch has recorded as landed but not finished: each is given its
    real status only once every step of the batch has run (:meth:`finish`). A batch
    stopped, failed or killed before then leaves them unfinished in the folder's record,
    so the next save selects those posts again and finishes them, rather than leaving
    them out as saved before."""

    def __init__(self) -> None:
        self._landed: list[tuple[History, Any, str]] = []

    def record(self, ledger: History, outcome: Any, run: str) -> None:
        ledger.record(outcome, run=run, unfinished=True)
        self._landed.append((ledger, outcome, run))

    def finish(self) -> None:
        for ledger, outcome, run in self._landed:
            ledger.finish(outcome, run=run)
        self._landed.clear()


def run_profile(
    workspace: Workspace,
    profile: Profile,
    *,
    only: Iterable[str] | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> RunReport:
    """Take every batch of ``profile`` through its stages. See the module docstring.

    ``sites`` are the other databases a batch can search with this one, by name, and
    ``home`` this one's name among them (its site's name by default); a batch naming
    ``sites`` saves one part per database (:mod:`.sites`). ``written`` is a query
    already read for some of those databases -- the search text read with their own
    aliases, as the several-site grid reads it -- asked of them as it is, or the whole
    of what one is asked, as a :class:`~boorulab.catalog.Translation`.

    Raises a ConfigError, before doing anything, for a profile that cannot run. An
    error once work has started is raised as :class:`~boorulab.errors.RunFailed`,
    carrying the report of everything done until then. Cancelling returns normally
    with ``report.cancelled`` set.
    """
    rep = reporter or NullReporter()
    token = cancel or NEVER_CANCELLED
    prepared = prepare(workspace, profile, only, sites=sites, home=home)
    _refuse_without_space(workspace, profile, only, sites=sites, home=home, written=written)
    if prepared.stages:
        # A folder the system won't let us write stops the run here, with words to act
        # on, not as a PermissionError from the middle of the first download.
        from ..paths import check_writable

        for folder in dict.fromkeys(profile.batch_dest(name) for name in prepared.queries):
            check_writable(folder)
    started = time.perf_counter()
    report = RunReport(
        profile=profile.name,
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    history = profile.history
    ledger = workspace.history(history.name or profile.name) if history.enabled else None
    reports_root = (
        Path(profile.output_dir) / profile.reports.folder if profile.reports.folder else None
    )

    # What every batch shares is filtered once, and kept by the filter cache for each
    # batch to narrow -- when it is small enough to keep (Workspace._shared_base).
    workspace._shared_base(list(prepared.queries.values()))
    names = list(prepared.queries)
    # The plan, first: what a UI measures the whole run's progress by.
    rep.emit(
        RunStarted(batches=tuple(names), stages=(SELECT, *(s.name for s, _ in prepared.stages)))
    )
    for position, name in enumerate(names):
        if token.is_cancelled:
            report.cancelled = True
            report.not_run = names[position:]
            break
        result = BatchResult(name=name, dest=profile.batch_dest(name))
        report.batches.append(result)
        batch_started = time.perf_counter()
        try:
            _run_batch(
                workspace,
                profile,
                prepared,
                name,
                result,
                ledger=ledger,
                reports_root=reports_root,
                reporter=BatchReporter(rep, name),
                cancel=token,
                sites=sites,
                home=home,
                written=written,
            )
        except Cancelled:
            token_cancelled = True
        except Exception as exc:
            stage_name = exc.stage if isinstance(exc, _StageFailedError) else SELECT
            cause = exc.__cause__ if isinstance(exc, _StageFailedError) else exc
            result.elapsed = time.perf_counter() - batch_started
            report.not_run = names[position + 1 :]
            report.elapsed = time.perf_counter() - started
            _save_quietly(report, reports_root if profile.reports.summary else None)
            raise RunFailed(
                _refusal(name, stage_name, cause)
                if isinstance(cause, PermissionError)
                else msg(
                    "batch {name!r}, step {stage_name!r}: {name2}: {cause}",
                    name=name,
                    stage_name=stage_name,
                    name2=type(cause).__name__,
                    cause=cause,
                ),
                report=report,
                batch=name,
                stage=stage_name,
                field_path=tuple(getattr(cause, "field_path", ()) or ()),
            ) from cause
        else:
            token_cancelled = token.is_cancelled
        if token_cancelled:
            # Whatever this batch did not reach, and every batch after it.
            done = set(result.stages)
            result.not_run = tuple(s.name for s, _ in prepared.stages if s.name not in done)
            result.elapsed = time.perf_counter() - batch_started
            report.cancelled = True
            report.not_run = names[position + 1 :]
            break

    report.elapsed = time.perf_counter() - started
    _save_quietly(report, reports_root if profile.reports.summary else None)
    return report


def _refusal(name: str, stage_name: str, cause: PermissionError) -> str:
    """A file or folder the system would not let a step write, in words to act on: the
    folder could be written when the run began, so something has changed or holds it."""
    return msg(
        "batch {name!r}, step {stage_name!r}: the system refused access to {path}. Another program may have it open, or it may not be yours to change; close that program or choose another folder, then run this again. What was saved is kept",
        name=name,
        stage_name=stage_name,
        path=str(cause.filename or cause),
    )


class _StageFailedError(Exception):
    """Carries which stage raised, out of the batch loop; the cause is ``__cause__``."""

    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


def _run_batch(
    workspace: Workspace,
    profile: Profile,
    prepared: _Prepared,
    name: str,
    result: BatchResult,
    *,
    ledger: History | None,
    reports_root: Path | None,
    reporter: Reporter,
    cancel: Cancellation,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> None:
    if profile.batch_sites(name)[0]:
        _run_several(
            workspace,
            profile,
            prepared,
            name,
            result,
            sites=sites,
            home=home,
            written=written,
            reports_root=reports_root,
            reporter=reporter,
            cancel=cancel,
        )
        return
    started = time.perf_counter()
    query = prepared.queries[name]
    if query.sort_by == "random":
        result.seed = query.seed
    dest = Path(result.dest)

    with Stage(SELECT, reporter, unit=msg("posts"), cancel=cancel) as step:
        posts = workspace.collect(query)
        skip = _obtained(ledger, dest) if profile.history.skip_obtained else None
        if skip is not None:
            kept = posts.df.filter(~pl.col("id").cast(pl.UInt32).is_in(skip.implode()))
            result.already_obtained = posts.df.height - kept.height
            posts = posts._derive(kept)
        result.selected = len(posts)
        step.advance(result.selected)
        if result.already_obtained:
            step.note("left out: already obtained by an earlier run", count=result.already_obtained)
    if not posts:
        # Nothing selected, so nothing to fetch, describe or convert -- and no folder.
        result.elapsed = time.perf_counter() - started
        return
    batch_reports = reports_root / name if reports_root is not None else None
    unfinished = _Unfinished()
    _run_stages(
        workspace,
        profile,
        prepared,
        name,
        query,
        posts,
        dest,
        result,
        ledger=ledger,
        reports_dir=batch_reports,
        reporter=reporter,
        cancel=cancel,
        unfinished=unfinished,
    )
    if not cancel.is_cancelled:
        unfinished.finish()
    result.elapsed = time.perf_counter() - started


def _run_stages(
    workspace: Workspace,
    profile: Profile,
    prepared: _Prepared,
    name: str,
    query: QueryBase,
    posts: PostSet,
    dest: Path,
    result: BatchResult,
    *,
    ledger: History | None,
    reports_dir: Path | None,
    reporter: Reporter,
    cancel: Cancellation,
    unfinished: _Unfinished,
    site: str | None = None,
    paths: pl.DataFrame | None = None,
    scopes: tuple[str, ...] = ("posts", "folder"),
) -> None:
    """Take one batch's posts -- or one site's part of a batch -- through every stage
    of the given scopes, recording what was wanted and what landed in the folder's
    record. What landed is recorded as unfinished: the caller finishes it
    (``unfinished.finish()``) once the whole batch is done."""
    # The ledger's run label is the folder: "already obtained" means already in *this*
    # folder, so pointing a batch somewhere new starts it afresh.
    run_label = Path(dest).as_posix()
    # Read before this run records anything: what earlier runs saved into the folder,
    # finished or not -- its own files either way.
    saved_before = _obtained(ledger, dest, unfinished=True)
    if ledger is not None:
        ledger.record(posts, run=run_label)
    for spec, options in prepared.stages:
        if cancel.is_cancelled:
            break
        if spec.scope not in scopes:
            continue
        if spec.name == "download" and paths is not None:
            # Names planned across sites: one can be another site's file from before.
            options = options.model_copy(update={"check_existing_md5": True})
        ctx = StageContext(
            workspace=workspace,
            profile=profile,
            batch=name,
            query=query,
            posts=posts,
            dest=dest,
            options=options,
            results=result.stages,
            reporter=reporter,
            cancel=cancel,
            reports_dir=reports_dir,
            site=site,
            paths=paths,
            saved_before=saved_before,
        )
        try:
            outcome = spec.run(ctx)
            result.stages[spec.name] = outcome
            if spec.name == "download" and ledger is not None:
                unfinished.record(ledger, outcome, run_label)
            if reports_dir is not None:
                _save_table(outcome, reports_dir / spec.name, profile.reports.tables)
        except Cancelled:
            raise
        except Exception as exc:
            raise _StageFailedError(spec.name) from exc
    _write_post_ids(profile.reports, posts, result.stages.get("download"), reports_dir, Path(dest))


def _run_several(
    workspace: Workspace,
    profile: Profile,
    prepared: _Prepared,
    name: str,
    result: BatchResult,
    *,
    sites: Mapping[str, Workspace] | None,
    home: str | None,
    written: Mapping[str, QueryBase | Translation] | None,
    reports_root: Path | None,
    reporter: Reporter,
    cancel: Cancellation,
) -> None:
    """A batch searching several sites: every picture once, one part per database,
    each part a batch of its own site through every stage, all into one folder
    (:mod:`.sites`)."""
    from ..catalog import Catalog
    from . import sites as several

    started = time.perf_counter()
    query = prepared.queries[name]
    if query.sort_by == "random":
        result.seed = query.seed
    _, combine = profile.batch_sites(name)
    first = several.home_name(workspace, home)
    catalog = Catalog(
        several.databases_for(profile, name, workspace, sites, first), first, written=written
    )
    dest = Path(result.dest)
    ledgers = {db: several.ledger_of(ws, profile) for db, ws in catalog.workspaces.items()}

    with Stage(SELECT, reporter, unit=msg("posts"), cancel=cancel) as step:
        assignment = catalog.assign(
            query,
            combine=combine,
            ordered=False,
            prefer=profile.batch_prefer(name),
            shape_across=profile.batch_shape_across(name),
        )
        for note in assignment.notes:
            step.note(note)
        rows = assignment.rows
        if profile.history.skip_obtained:
            held = several.folder_holds(ledgers, dest)
            rows, result.already_obtained = several.still_to_save(assignment, held)
        queries = {db: catalog.translate(query, db).query or query for db in catalog.workspaces}
        if profile.batch_shape_across(name):
            # Shaped together already: each part is its site's posts as the match chose them.
            from ..merged_shaping import unshaped

            queries = {db: unshaped(q) for db, q in queries.items()}
        parts = several.parts_of(catalog, rows, queries, ledgers)
        result.selected = sum(len(p.posts) for p in parts)
        step.advance(result.selected)
        if result.already_obtained:
            step.note(
                "left out: already in the folder, from one of its sites",
                count=result.already_obtained,
            )
    if not parts:
        result.elapsed = time.perf_counter() - started
        return

    download = next((options for spec, options in prepared.stages if spec.name == "download"), None)
    paths = several.planned_paths(parts, dest, download) if download is not None else {}
    batch_reports = reports_root / name if reports_root is not None else None
    unfinished = _Unfinished()
    for part in parts:
        if cancel.is_cancelled:
            break
        sub = BatchResult(name=part.db, dest=result.dest, selected=len(part.posts))
        result.parts[part.db] = sub
        part_started = time.perf_counter()
        own = profile.for_site(part.db)
        _run_stages(
            part.workspace,
            own,
            _for_site(prepared, own),
            name,
            part.query,
            part.posts,
            dest,
            sub,
            ledger=part.ledger,
            reports_dir=batch_reports / part.db if batch_reports is not None else None,
            reporter=reporter,
            cancel=cancel,
            unfinished=unfinished,
            site=part.db,
            paths=paths.get(part.db),
            scopes=("posts",),
        )
        sub.elapsed = time.perf_counter() - part_started
    chosen = {spec.name for spec, _ in prepared.stages}
    if profile.tag_files.other_sites and "tag_files" in chosen and not cancel.is_cancelled:
        try:
            report = several.other_sites_tag_files(
                catalog,
                {db: sub.stages.get("download") for db, sub in result.parts.items()},
                {p.db: p.posts for p in parts},
                {
                    db: profile.tag_pipeline or profile.tag_files_for(db)
                    for db in catalog.workspaces
                    # A site whose own tag files are off writes none for others either.
                    if profile.tag_files_for(db).enabled
                },
                dest,
                reporter=reporter,
                cancel=cancel,
                name_template=profile.tag_files.other_sites_name,
            )
        except Cancelled:
            raise
        except Exception as exc:
            raise _StageFailedError(OTHER_SITES_TAG_FILES) from exc
        if report is not None:
            result.stages[OTHER_SITES_TAG_FILES] = report
    if not cancel.is_cancelled and parts:
        _run_folder_stages(
            catalog.workspaces[catalog.home],
            profile,
            prepared,
            name,
            query,
            parts,
            dest,
            result,
            reports_dir=batch_reports,
            reporter=reporter,
            cancel=cancel,
        )
    if not cancel.is_cancelled:
        # Every site's part, the other sites' tag files and the folder's own steps.
        unfinished.finish()
    result.elapsed = time.perf_counter() - started


def _for_site(prepared: _Prepared, profile: Profile) -> _Prepared:
    """``prepared`` as one site's part runs it: each stage whose options are a profile's
    field (tag_files) with ``profile``'s, and one that profile turns off left out."""
    stages = [
        (spec, spec.options_for(profile) if spec.profile_field else options)
        for spec, options in prepared.stages
        if spec.enabled is None or spec.enabled(profile)
    ]
    return _Prepared(queries=prepared.queries, stages=stages)


def _run_folder_stages(
    workspace: Workspace,
    profile: Profile,
    prepared: _Prepared,
    name: str,
    query: QueryBase,
    parts: list[Any],
    dest: Path,
    result: BatchResult,
    *,
    reports_dir: Path | None,
    reporter: Reporter,
    cancel: Cancellation,
) -> None:
    """A several-site batch's ``scope="folder"`` stages, once, after every site's part:
    each sees what the whole folder got -- every site's reports merged -- and each site's
    posts in ``ctx.parts``."""
    merged = _merged_results(result)
    for spec, options in prepared.stages:
        if cancel.is_cancelled:
            break
        if spec.scope != "folder":
            continue
        ctx = StageContext(
            workspace=workspace,
            profile=profile,
            batch=name,
            query=query,
            posts=parts[0].posts,
            dest=dest,
            options=options,
            results=merged,
            reporter=reporter,
            cancel=cancel,
            reports_dir=reports_dir,
            parts={part.db: part.posts for part in parts},
        )
        try:
            outcome = spec.run(ctx)
        except Cancelled:
            raise
        except Exception as exc:
            raise _StageFailedError(spec.name) from exc
        result.stages[spec.name] = outcome
        merged[spec.name] = outcome
        if reports_dir is not None:
            _save_table(outcome, reports_dir / spec.name, profile.reports.tables)


def _merged_results(result: BatchResult) -> dict[str, Any]:
    """Every site's stage reports, one per stage: a report holding a table (``df``) --
    the download's, the tag files', the resize's -- as one report of all their rows;
    any other kind as a mapping of database name to its report. What the batch's own
    stages made (the other sites' tag files) is added as it is."""
    from dataclasses import is_dataclass, replace

    out: dict[str, Any] = {}
    names = dict.fromkeys(n for part in result.parts.values() for n in part.stages)
    for stage_name in names:
        reports = {
            db: p.stages[stage_name] for db, p in result.parts.items() if stage_name in p.stages
        }
        first = next(iter(reports.values()))
        if all(is_dataclass(r) and hasattr(r, "df") for r in reports.values()):
            frames = [r.df for r in reports.values()]
            out[stage_name] = replace(first, df=pl.concat(frames, how="diagonal_relaxed"))
        else:
            out[stage_name] = reports
    out.update(result.stages)
    return out


#: What a several-site batch's results call the other sites' tag files.
OTHER_SITES_TAG_FILES = "other_sites_tag_files"


# ---------------------------------------------------------------------- the plan


def plan_profile(
    workspace: Workspace,
    profile: Profile,
    *,
    only: Iterable[str] | None = None,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> RunPlan:
    """What :func:`run_profile` would do, measured but not done.

    Pure (contract R1): counts come from lazy aggregate scans that read only the
    columns the filters need, nothing is materialised, and nothing is written -- not
    even the folders.
    """
    from ..collect import lazy_select

    prepared = prepare(workspace, profile, only, sites=sites, home=home)
    ledger = _skip_ledger(workspace, profile)
    batches = []
    diagnostics = profile_diagnostics(profile)
    # Earlier batches' selections, by folder: a batch sharing a folder with one before
    # it gets only what that one did not already take, as a run does.
    by_folder: dict[str, list[pl.LazyFrame]] = {}
    for name, query in prepared.queries.items():
        ctx = workspace.context(query)
        for item in workspace.diagnose(query):
            path = profile.query_field_path(name, item.field_path)
            diagnostics.append(
                Diagnostic(
                    item.kind,
                    msg("batch {name!r}: {message}", name=name, message=item.message)
                    if profile.batches
                    else item.message,
                    path,
                    item.severity,
                    item.detail,
                )
            )
        dest = profile.batch_dest(name)
        if profile.batch_sites(name)[0]:
            plan, notes = _plan_several(workspace, profile, name, query, dest, sites, home, written)
            batches.append(plan)
            diagnostics += [
                Diagnostic("sites", note, ("batches", name, "sites"), "info") for note in notes
            ]
            continue
        # Ordering only matters when top_n keeps the first rows of it.
        frame = lazy_select(workspace.scan(), query, ctx, ordered=query.top_n is not None)
        skip = _obtained(ledger, dest)
        known = (
            pl.col("id").cast(pl.UInt32).is_in(skip.implode())
            if skip is not None
            else pl.lit(False)
        )
        folder = Path(dest).as_posix()
        earlier = by_folder.get(folder)
        counted = frame.with_columns(pl.col("id").cast(pl.UInt32))
        if earlier:
            taken = pl.concat(earlier).unique().with_columns(pl.lit(True).alias("_taken"))
            counted = counted.join(taken, on="id", how="left")
            shared = pl.col("_taken").fill_null(False) & ~known
        else:
            shared = pl.lit(False)
        row = (
            counted.select(
                pl.len().alias("posts"),
                known.sum().alias("obtained"),
                shared.sum().alias("shared"),
                pl.col("file_size").cast(pl.Int64).filter(~known & ~shared).sum().alias("bytes"),
                (pl.col("file_size").is_null() & ~known & ~shared).sum().alias("unsized"),
            )
            .collect()
            .row(0, named=True)
        )
        by_folder.setdefault(folder, []).append(frame.select(pl.col("id").cast(pl.UInt32)))
        obtained = int(row["obtained"] or 0)
        overlap = int(row["shared"] or 0)
        batches.append(
            BatchPlan(
                name=name,
                dest=dest,
                query=profile.batch_query(name),
                posts=int(row["posts"]) - obtained - overlap,
                bytes=int(row["bytes"] or 0),
                already_obtained=obtained,
                shared=overlap,
                unsized=int(row["unsized"] or 0),
            )
        )
    stages = [
        (spec.name, spec.summary(options, profile) if spec.summary else spec.help)
        for spec, options in prepared.stages
    ]
    diagnostics += space_diagnostics(profile, batches)
    return RunPlan(profile=profile.name, batches=batches, stages=stages, diagnostics=diagnostics)


def _plan_several(
    workspace: Workspace,
    profile: Profile,
    name: str,
    query: QueryBase,
    dest: str,
    sites: Mapping[str, Workspace] | None,
    home: str | None,
    written: Mapping[str, QueryBase | Translation] | None,
) -> tuple[BatchPlan, list[str]]:
    """A several-site batch's plan: its pictures still to save, by database, from the
    same assignment a run makes. Reads ids, md5s and sizes only; writes nothing."""
    from ..catalog import Catalog
    from . import sites as several

    first = several.home_name(workspace, home)
    catalog = Catalog(
        several.databases_for(profile, name, workspace, sites, first), first, written=written
    )
    _, combine = profile.batch_sites(name)
    assignment = catalog.assign(
        query,
        combine=combine,
        ordered=False,
        prefer=profile.batch_prefer(name),
        shape_across=profile.batch_shape_across(name),
    )
    rows, obtained = assignment.rows, 0
    if profile.history.enabled and profile.history.skip_obtained:
        ledgers = {db: several.ledger_of(ws, profile) for db, ws in catalog.workspaces.items()}
        rows, obtained = several.still_to_save(assignment, several.folder_holds(ledgers, dest))
    counted = dict(rows.group_by("db", maintain_order=True).len().iter_rows())
    sized = "file_size" in rows.columns
    size = int(rows["file_size"].sum() or 0) if sized else 0
    plan = BatchPlan(
        name=name,
        dest=dest,
        query=profile.batch_query(name),
        posts=rows.height,
        bytes=size,
        already_obtained=obtained,
        sites={db: int(counted.get(db, 0)) for db in catalog.workspaces},
        unsized=rows["file_size"].null_count() if sized else rows.height,
    )
    return plan, assignment.notes


def _refuse_without_space(
    workspace: Workspace,
    profile: Profile,
    only: Iterable[str] | None,
    *,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> None:
    """Stop a run whose files cannot fit before its first batch, not after selecting
    millions of posts. Files already in the folders are credited in full, so only what
    certainly cannot fit is refused; the download's own check counts exactly."""
    from ..errors import NotEnoughSpaceError
    from ..paths import file_sizes
    from ..units import size_text

    if "download" not in profile.stages or not profile.download.check_free_space:
        return
    plan = plan_profile(workspace, profile, only=only, sites=sites, home=home, written=written)
    for item in (d for d in plan.diagnostics if d.kind == "space"):
        needed, free, folders = (item.detail[k] for k in ("needed", "free", "folders"))
        present = sum(sum(file_sizes(f).values()) for f in dict.fromkeys(folders))
        if needed - present > free:
            words = {"needed": size_text(needed), "free": size_text(free), "folders": folders[0]}
            raise NotEnoughSpaceError(
                msg(
                    "not enough space for this run: its files with a known size need up to {needed}, and {free} is free on the disk of {folders}; free some space, choose another folder, or turn off “Check free disk space first” (check_free_space)",
                    **words,
                )
                if item.detail["unsized"]
                else msg(
                    "not enough space for this run: its files need up to {needed}, and {free} is free on the disk of {folders}; free some space, choose another folder, or turn off “Check free disk space first” (check_free_space)",
                    **words,
                ),
                needed=needed,
                free=free,
                path=folders[0],
            )


def _skip_ledger(workspace: Workspace, profile: Profile) -> History | None:
    """The ledger whose obtained posts a run leaves out, or None if it leaves none out."""
    history = profile.history
    if not (history.enabled and history.skip_obtained):
        return None
    return workspace.history(history.name or profile.name)


def preview_batches(
    workspace: Workspace,
    profile: Profile,
    *,
    only: Iterable[str] | None = None,
    n: int = 200,
    sites: Mapping[str, Workspace] | None = None,
    home: str | None = None,
    written: Mapping[str, QueryBase | Translation] | None = None,
) -> dict[str, PostSet]:
    """Each batch's first ``n`` posts, as its run would take them, by batch name.

    The same posts in the same order -- the batch's own sort, without what an earlier
    run already obtained -- checked as a run checks the profile. Memory follows ``n``,
    not a batch's size (:func:`~boorulab.collect.first_rows`). Pure (contract R1); a
    GUI's plan view and ``run --dry-run --gallery`` show these. A batch searching
    several sites shows the posts this database gives among the first ``n`` it saves.
    """
    from ..collect import PostSet, first_rows, lazy_select

    prepared = prepare(workspace, profile, only, sites=sites, home=home)
    ledger = _skip_ledger(workspace, profile)
    out: dict[str, PostSet] = {}
    for name, query in prepared.queries.items():
        if profile.batch_sites(name)[0]:
            out[name] = _preview_several(workspace, profile, name, query, n, sites, home, written)
            continue
        base = workspace.scan()
        frame = lazy_select(base, query, workspace.context(query))
        skip = _obtained(ledger, profile.batch_dest(name))
        if skip is not None:
            frame = frame.filter(~pl.col("id").cast(pl.UInt32).is_in(skip.implode()))
        out[name] = PostSet(
            df=first_rows(base, frame, n),
            query=query,
            workspace=workspace,
            origin=f"batch {name!r} of profile {profile.name!r}",
        )
    return out


def _preview_several(
    workspace: Workspace,
    profile: Profile,
    name: str,
    query: QueryBase,
    n: int,
    sites: Mapping[str, Workspace] | None,
    home: str | None,
    written: Mapping[str, QueryBase | Translation] | None,
) -> PostSet:
    """This database's posts among the first ``n`` a several-site batch saves."""
    from ..catalog import Catalog
    from ..collect import PostSet
    from ..options.query import query_model
    from ..registry import POST
    from . import sites as several

    first = several.home_name(workspace, home)
    catalog = Catalog(
        several.databases_for(profile, name, workspace, sites, first), first, written=written
    )
    assignment = catalog.assign(
        query,
        combine=profile.batch_sites(name)[1],
        prefer=profile.batch_prefer(name),
        shape_across=profile.batch_shape_across(name),
    )
    ids = assignment.rows.head(n).filter(pl.col("db") == first)["id"].to_list()
    if not ids:
        return PostSet(
            df=pl.DataFrame(schema=workspace.scan().collect_schema()),
            query=query,
            workspace=workspace,
            origin=f"batch {name!r} of profile {profile.name!r}",
        )
    found = workspace.collect(query_model(POST)(only_ids=tuple(str(i) for i in ids)))
    return found._derive(
        found.df.join(pl.DataFrame({"id": ids}).with_row_index("_order"), on="id")
        .sort("_order")
        .drop("_order")
    )


__all__ = [
    "SELECT",
    "STAGES",
    "BatchPlan",
    "BatchResult",
    "RunPlan",
    "RunReport",
    "StageContext",
    "StageSpec",
    "chosen_stages",
    "describe_stages",
    "plan_profile",
    "prepare",
    "preview_batches",
    "profile_diagnostics",
    "register_stage",
    "resolve_stages",
    "run_profile",
    "stage",
]
