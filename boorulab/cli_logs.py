"""The command line's side of BooruLab's log -- what it says about its work besides
progress events, for finding out why something failed.

Library code logs under ``boorulab.*`` and sets nothing up, as a library should. The
command line shows warnings on stderr; ``-v`` adds what it is doing, ``--debug``
everything with tracebacks, and ``--log FILE`` keeps all of it in a file.
"""

from __future__ import annotations

import logging
import sys

from ._log_switches import add_log_flags, take_log_flags

#: The logger every module's own (``boorulab.download``, ...) sits under.
log = logging.getLogger("boorulab")

#: The switches themselves are defined beneath (``_log_switches``), where ``_threads`` can
#: read them too; the commands take them from here.
__all__ = ["add_log_flags", "configure", "log", "report_error", "take_log_flags"]


def configure(*, verbose: bool = False, debug: bool = False, file: str | None = None) -> None:
    """Show BooruLab's log on stderr -- warnings, plus what it is doing with ``verbose``,
    plus everything with ``debug`` -- and write all of it to ``file`` if given."""
    level = logging.DEBUG if debug else logging.INFO if verbose else logging.WARNING
    for handler in [h for h in log.handlers if not isinstance(h, logging.NullHandler)]:
        log.removeHandler(handler)
    shown = logging.StreamHandler(sys.stderr)
    shown.setLevel(level)
    shown.setFormatter(
        logging.Formatter("%(levelname)s %(name)s: %(message)s" if debug else "%(message)s")
    )
    log.addHandler(shown)
    if file:
        kept = logging.FileHandler(file, encoding="utf-8")
        kept.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(kept)
    log.setLevel(logging.DEBUG if file else level)
    log.propagate = False


def report_error(exc: BaseException) -> None:
    """Say a command's error the way every command does, keeping its traceback in the log
    (shown with ``--debug``)."""
    print(f"error: {exc}", file=sys.stderr)
    log.debug("where it was raised", exc_info=exc)
