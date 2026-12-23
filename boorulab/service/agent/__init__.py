"""Tools for language models: the service's operations as a few plain calls that take
booru search text and give short answers.

The MCP server (:mod:`boorulab.mcp_server`) offers them to chat apps, and ``boorulab
tool`` to agents with a shell, which the skill teaches. Every tool only reads, except
those marked ``writes``: they save files, are offered only where saving is allowed, and
run only with the confirmation their plan gave -- the plan being what the user agrees
to. An extension adds a tool with :func:`tool`, and both ways in offer it.

The tools live in :mod:`.reading` and :mod:`.saving`, each registering its own on import;
their arguments are in :mod:`.inputs`.
"""

from __future__ import annotations

from . import reading, saving  # noqa: F401 -- each registers its tools
from .registry import TOOLS, Tool, ToolContext, ToolError, run_tool, tool, tools

__all__ = ["TOOLS", "Tool", "ToolContext", "ToolError", "run_tool", "tool", "tools"]
