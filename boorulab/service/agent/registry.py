"""Running a tool by name, with the errors a model can act on. What a tool is, and the
registry of them, are core (:mod:`boorulab.agent_tools`), re-exported here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from ...agent_tools import TOOLS, Tool, ToolContext, ToolError, tool, tools
from ...errors import ConfigError

if TYPE_CHECKING:
    from .. import Service

__all__ = ["TOOLS", "Tool", "ToolContext", "ToolError", "run_tool", "tool", "tools"]


def run_tool(
    svc: Service,
    name: str,
    arguments: dict[str, Any] | None = None,
    context: ToolContext | None = None,
    *,
    writes: bool = False,
) -> dict[str, Any]:
    """Run a tool by name. Raises :class:`ToolError` with words for the model for
    anything it can correct: a wrong argument, a term that cannot be read, a stale plan."""
    from .. import FAULT, ServiceError, error_payload

    try:
        spec = TOOLS.get(name)
    except ConfigError:
        raise ToolError(f"no tool named {name!r}") from None
    if spec.writes and not writes:
        raise ToolError(
            f"{name} saves files, and saving is not allowed here: the user "
            "can allow it (boorulab mcp --allow-save)"
        )
    try:
        args = spec.input.model_validate(dict(arguments or {}))
        return spec.run(svc, args, context or ToolContext())
    except ToolError:
        raise
    except ServiceError as exc:
        raise ToolError(exc.payload.get("message") or str(exc)) from None
    except Exception as exc:  # a bad argument or value, in words; a fault is raised
        body, status = error_payload(exc)
        if status >= FAULT:
            raise
        raise ToolError(body.get("message") or str(exc)) from None
