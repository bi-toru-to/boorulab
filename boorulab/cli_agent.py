"""``boorulab mcp``, ``boorulab tools``, ``boorulab tool`` and ``boorulab skill``: the
tools for language models (:mod:`boorulab.service.agent`), for a chat app through MCP
and for an agent with a shell through the command line, and the skill that teaches the
latter."""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path
from .cli_logs import report_error
from .errors import ConfigError
from .units import EXIT_INTERRUPTED
from typing import TYPE_CHECKING, Any
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .service import Service
    from .service.agent.registry import Tool

SKILL = Path(__file__).parent / "skill"


def _service(args: argparse.Namespace) -> Service:
    """The service the app would open: the databases given and those remembered, with
    the extensions, so an extension's filters and tools are there too."""
    from .cli_app import _databases, configured_extensions
    from .diagnostics import BooruLabWarning
    from .service import Service
    from .service.settings import SettingsStore

    warnings.simplefilter("ignore", BooruLabWarning)
    settings = SettingsStore(Service.settings_path()).load()
    service = Service(_databases(args), remembered=True, cache_budget=f"{settings.cache_mb}MB")
    # Loaded already, for every command; failures were said then.
    service.extensions = [] if args.no_extensions else configured_extensions()
    return service


def _stop_jobs(service: Service) -> None:
    """Cancel what still runs, so the process ends with its client; a save goes on
    where it stopped when run again."""
    for job in service.jobs.list():
        if job.state in ("queued", "running"):
            service.jobs.cancel(job.id)
    service.close()


def _cmd_mcp(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .mcp_server import McpServer

    try:
        service = _service(args)
    except BooruLabError as exc:
        report_error(exc)
        return 2
    print(
        f"boorulab mcp: {len(service.databases())} database(s); saving "
        f"{'allowed' if args.allow_save else 'not offered'}",
        file=sys.stderr,
    )
    try:
        McpServer(service, writes=args.allow_save, save_roots=tuple(args.save_root or ())).serve()
    finally:
        _stop_jobs(service)
    return 0


def _cmd_tools(args: argparse.Namespace) -> int:
    from .service.agent import tools

    found = tools(writes=True)
    if args.json:
        print(json.dumps([t.describe() for t in found], indent=1, ensure_ascii=False))
        return 0
    said = set()  # an argument many tools share (db, search) is explained once
    for spec in found:
        mark = "  (saves files)" if spec.writes else ""
        print(f"{spec.name}{mark}\n  {spec.help}")
        schema = spec.schema()
        required = set(schema.get("required", ()))
        for key, prop in schema.get("properties", {}).items():
            default = "" if key in required else f" = {json.dumps(prop.get('default'))}"
            text = prop.get("description", "")
            print(f"    {key}{default}" + ("" if (key, text) in said else f": {text}"))
            said.add((key, text))
        print()
    return 0


def _value(spec: Tool, key: str, raw: str) -> Any:
    """A ``key=value`` argument's value: text for a text field, else JSON when it reads
    as JSON (numbers, true, a list), else text -- or, for a list, its comma-separated
    items, since a shell may strip the quotes inside JSON."""
    from typing import get_origin

    field = spec.input.model_fields.get(key)
    if field is not None and field.annotation in (str, str | None):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        listed = field is not None and list in (
            get_origin(field.annotation),
            *map(get_origin, getattr(field.annotation, "__args__", ())),
        )
        return [item.strip() for item in raw.split(",") if item.strip()] if listed else raw


def _arguments(spec: Tool, items: list[str]) -> dict:
    if len(items) == 1 and items[0].lstrip().startswith("{"):
        return json.loads(items[0])
    out = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ConfigError(msg("expected key=value, got {item!r}", item=item))
        out[key.strip()] = _value(spec, key.strip(), raw)
    return out


def _follow(service: Service, job_id: int) -> None:
    """Wait for a job, saying its progress on stderr now and then."""
    from .service.agent import run_tool

    said = None
    while True:
        status = run_tool(service, "job_status", {"id": job_id})
        if status["state"] not in ("queued", "running"):
            print(json.dumps(status, ensure_ascii=False))
            return
        if status.get("progress") and status["progress"] != said:
            said = status["progress"]
            print(said, file=sys.stderr)
        time.sleep(1)


def _cmd_tool(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .service.agent import TOOLS, ToolContext, ToolError, run_tool

    try:
        spec = TOOLS.get(args.name)
    except BooruLabError:
        print(f"error: no tool named {args.name!r}; 'boorulab tools' lists them", file=sys.stderr)
        return 2
    try:
        arguments = _arguments(spec, args.arguments)
    except ValueError as exc:
        report_error(exc)
        return 2
    try:
        service = _service(args)
    except BooruLabError as exc:
        report_error(exc)
        return 2
    try:
        context = ToolContext(save_roots=tuple(args.save_root or ()))
        result = run_tool(service, args.name, arguments, context, writes=args.allow_save)
        if spec.writes and result.get("started") and result.get("job"):
            # A command's save is the command: it ends when the save does.
            print(f"{result['title']}: job {result['job']}", file=sys.stderr)
            _follow(service, result["job"])
        else:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except ToolError as exc:
        report_error(exc)
        return 1
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    finally:
        _stop_jobs(service)


def _cmd_skill(args: argparse.Namespace) -> int:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    if not args.into:
        print(text)
        return 0
    target = Path(args.into).expanduser() / "boorulab"
    target.mkdir(parents=True, exist_ok=True)
    (target / "SKILL.md").write_text(text, encoding="utf-8")
    print(f"wrote {target / 'SKILL.md'}")
    return 0


def _service_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", help="a workspace directory to open (and remember)")
    parser.add_argument(
        "--db",
        action="append",
        metavar="NAME=PATH",
        help="open a database by name, as the app does; the databases "
        "the app remembers are open anyway",
    )
    parser.add_argument(
        "--no-extensions",
        action="store_true",
        default=argparse.SUPPRESS,
        help="load no extensions (as boorulab --no-extensions)",
    )


def _save_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--allow-save",
        action="store_true",
        help="let the tools save files: save_posts, run_collection, "
        "cancel_job (each save still needs its plan's confirmation)",
    )
    parser.add_argument(
        "--save-root",
        action="append",
        metavar="DIR",
        help="a folder saves may go into besides the database's own (repeatable)",
    )


def add_agent_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab mcp``, ``tools``, ``tool`` and ``skill`` to the command line."""
    mcp = subparsers.add_parser(
        "mcp",
        help="serve BooruLab's tools to a chat app over MCP (stdio)",
        description="Started by a chat app (Claude Desktop, an editor) as an MCP server: "
        "searches, counts, tags and posts from your databases and the sites. "
        "Read-only unless --allow-save; a save always needs its plan first.",
    )
    _service_flags(mcp)
    _save_flags(mcp)
    mcp.add_argument(
        "--threads",
        type=int,
        metavar="N",
        help="cap the polars thread pool, which bounds the memory of each search "
        "(default 4, as for the app; more threads are faster and use more memory)",
    )
    mcp.set_defaults(func=_cmd_mcp)

    listed = subparsers.add_parser("tools", help="list the tools for language models")
    listed.add_argument("--json", action="store_true", help="with their JSON Schemas")
    listed.set_defaults(func=_cmd_tools)

    one = subparsers.add_parser(
        "tool",
        help="run one tool for language models and print its JSON answer",
        description="For agents with a shell: boorulab tool count_posts "
        '"search=forest rating:safe". Arguments are key=value pairs, or one '
        "JSON object. Saving needs --allow-save; a save runs until it is done.",
    )
    one.add_argument("name", help="the tool; 'boorulab tools' lists them")
    one.add_argument("arguments", nargs="*", help="key=value pairs, or one JSON object")
    _service_flags(one)
    _save_flags(one)
    one.set_defaults(func=_cmd_tool)

    skill = subparsers.add_parser(
        "skill", help="print the skill that teaches agents BooruLab, or write it to a skills folder"
    )
    skill.add_argument(
        "--into",
        metavar="DIR",
        help="write <DIR>/boorulab/SKILL.md: ~/.claude/skills for Claude Code",
    )
    skill.set_defaults(func=_cmd_skill)
