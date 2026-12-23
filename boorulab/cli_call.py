"""The ``call`` subcommand: run any of the service's operations by name -- the app's own,
and those an extension adds -- with a JSON object in and a JSON answer out.

``boorulab call`` lists them; ``boorulab call count '{"query": {"require": "cat"}}'``
runs one; ``--schema`` prints what one takes. A job operation (a save, a build) is
followed until it ends, its progress on stderr, and Ctrl+C stops it. The databases are
the app's -- those given, and those it remembers -- and every operation is open,
writing ones included: it is for scripts and the user's own shell, not for agents,
which have ``boorulab tool``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import TYPE_CHECKING, Any

from .units import EXIT_INTERRUPTED
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .service import Service


def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def _list_operations() -> int:
    import boorulab.service  # noqa: F401 -- registers the service's operations
    from .operations import OPERATIONS

    width = max(len(op.name) for op in OPERATIONS)
    for op in sorted(OPERATIONS, key=lambda o: (o.group, o.name)):
        kind = " (job)" if op.job else ""
        print(f"{op.name:<{width}}  {op.group or '-'}: {op.help}{kind}")
    return 0


def _payload(text: str | None) -> dict[str, Any]:
    """The operation's input: a JSON object, ``-`` for one read from stdin, else none."""
    from .errors import ConfigError
    from .text_input import read_stdin

    if text is None:
        return {}
    raw = read_stdin() if text == "-" else text
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(
            msg("the input is not JSON: {exc}", exc=exc), field_path=("input",)
        ) from None
    if not isinstance(value, dict):
        raise ConfigError(
            msg('the input must be a JSON object, e.g. \'{{"db": "e621"}}\''), field_path=("input",)
        )
    return value


def _follow(service: Service, job_id: int) -> int:
    """Wait for a job, its progress on stderr as it changes; its record is the answer."""
    from .service.agent.saving import _progress

    job = service.jobs.get(job_id)
    said = None
    try:
        while job.state in ("queued", "running"):
            line = _progress(job.progress)
            if line and line != said:
                said = line
                print(line, file=sys.stderr)
            time.sleep(0.5)
    except KeyboardInterrupt:
        service.jobs.cancel(job_id)
        while job.state in ("queued", "running"):
            time.sleep(0.1)
        _print(job.as_dict())
        return EXIT_INTERRUPTED
    _print(job.as_dict())
    return 0 if job.state == "done" else 1


def _cmd_call(args: argparse.Namespace) -> int:
    from .cli_agent import _service, _stop_jobs
    from .cli_logs import report_error
    from .errors import BooruLabError
    from .operations import OPERATIONS
    from .service import ServiceError

    if args.operation is None:
        return _list_operations()
    try:
        payload = _payload(args.input)
        service = _service(args)
    except BooruLabError as exc:
        report_error(exc)
        return 2
    try:
        if args.schema:
            if args.operation not in OPERATIONS:
                raise ServiceError(
                    {
                        "message": msg(
                            "no operation named {operation!r}; 'boorulab call' lists them",
                            operation=args.operation,
                        )
                    }
                )
            _print(OPERATIONS.get(args.operation).input.model_json_schema())
            return 0
        answer = service.call(args.operation, payload)
        if OPERATIONS.get(args.operation).job:
            return _follow(service, answer["id"])
        _print(answer)
        return 0
    except ServiceError as exc:
        print(f"error: {exc.payload.get('message') or exc}", file=sys.stderr)
        if exc.payload.get("field_path"):
            print(f"  at: {'.'.join(map(str, exc.payload['field_path']))}", file=sys.stderr)
        return 2
    finally:
        _stop_jobs(service)


def add_call_parser(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab call`` to the command line."""
    from .cli_agent import _service_flags

    parser = subparsers.add_parser(
        "call",
        help="run any operation of the app's by name: JSON in, JSON out",
        description="Runs one of the service's operations (the app's, and any an "
        "extension adds) and prints its JSON answer. Without a name, lists "
        "them. A job (a save, a build) is followed until it ends; Ctrl+C stops "
        "it. Every operation is open, writing ones included.",
    )
    parser.add_argument("operation", nargs="?", help="the operation; leave it out to list them")
    parser.add_argument(
        "input", nargs="?", help="its input, as one JSON object; '-' reads it from stdin"
    )
    parser.add_argument(
        "--schema",
        action="store_true",
        help="print the operation's input JSON Schema instead of running it",
    )
    _service_flags(parser)
    parser.set_defaults(func=_cmd_call)
