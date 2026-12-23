"""Updating BooruLab from the app (:mod:`boorulab.updates`): whether a newer one is out,
and for the portable zip, fetching it and handing over to update.bat. And whether newer
versions of the installed extensions are out (:mod:`boorulab.extension_updates`)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...errors import ConfigError
from ...i18n import msg
from ...operations import operation
from .args import NoArgs

if TYPE_CHECKING:
    from .. import Service
    from ...events import Cancellation, Reporter


@operation("update_check", NoArgs, group="app", light=True)
def _update_check(svc: Service, args: NoArgs) -> dict[str, Any]:
    """Ask GitHub for the latest release: this version, the latest, whether it is newer,
    and whether this BooruLab (the portable zip) can update itself. Nothing else is
    sent, and nothing is asked unless this is called."""
    from ...updates import check

    return check()


@operation("extensions_check", NoArgs, group="app", light=True)
def _extensions_check(svc: Service, args: NoArgs) -> dict[str, Any]:
    """Ask GitHub whether newer versions of the installed extensions are out: for each,
    the version here, the latest released where it says it is published, and whether
    that is newer. Nothing is downloaded or installed, and nothing is asked unless this
    is called."""
    from ... import i18n
    from ...extension_updates import check

    return {"extensions": i18n.localize(check(svc.extensions), fields=frozenset({"name"}))}


@operation(
    "update_stage",
    NoArgs,
    job=True,
    group="app",
    title=lambda a: msg("Get the latest BooruLab"),
)
def _update_stage(
    svc: Service, args: NoArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Portable zip: download the latest release, check it against its SHA256SUMS and
    unpack it beside this one, ready to put in place. Nothing of this copy changes."""
    from ...events import Stage
    from ...updates import stage

    with Stage(msg("download"), reporter=reporter, unit=msg("MB"), cancel=cancel) as step:
        seen = [0]

        def progress(done: int, total: int | None) -> None:
            step.total = total // 1_000_000 if total else None
            mb = done // 1_000_000
            if mb > seen[0]:
                step.advance(mb - seen[0])
                seen[0] = mb

        return stage(progress=progress, cancel=cancel)


@operation("update_finish", NoArgs, group="app", light=True)
def _update_finish(svc: Service, args: NoArgs) -> dict[str, Any]:
    """Portable zip, with an update ready: close BooruLab and let update.bat put the new
    version in place and start it again. Refused while a job runs."""
    from ...updates import finish, portable_root, staged

    root = portable_root()
    if root is None or staged(root) is None:
        raise ConfigError(msg("no update is waiting; download it first"), field_path=("staged",))
    busy = [j for j in svc.jobs.list() if j.state in ("queued", "running")]
    if busy:
        raise ConfigError(
            msg("let the running jobs finish, or stop them, first ({n} running)", n=len(busy)),
            field_path=("jobs",),
        )
    stop = getattr(svc, "stop_app", None)
    if stop is None:
        raise ConfigError(
            msg("only the app can restart itself; close BooruLab and run update.bat"),
            field_path=("app",),
        )
    finish(root, restart=True)
    stop()
    return {"restarting": True}
