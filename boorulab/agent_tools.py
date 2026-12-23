"""The registry of tools for language models: what a tool is, and adding one.

A core module, as :mod:`boorulab.operations` is: the service's agent tools
(:mod:`boorulab.service.agent`) register here, and so may an extension, which the
extension loader then tracks -- and rolls back if it fails -- without importing the
service. Running a tool is the service's (:func:`boorulab.service.agent.run_tool`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel

from ._registry import Registry

__all__ = ["TOOLS", "Tool", "ToolContext", "ToolError", "tool", "tools"]


class ToolError(Exception):
    """What a model is told when a call cannot be answered: plain words it can act on."""


@dataclass
class ToolContext:
    """What a tool may ask of whoever runs it. ``ask`` puts a yes-or-no question to the
    user where the way in can (an MCP client that asks its user), else answers yes: the
    user has then seen the plan through the model, or approved the command. It gives
    True for yes, False for the user's no, and None when the question went unanswered:
    the client closed it, perhaps without showing it.
    ``save_roots`` are the folders the user lets a save go into besides the database's
    own (``--save-root``). ``can_save`` is False where the tools that save are not
    offered, so a plan says it cannot be run here."""

    ask: Callable[[str], bool | None] = field(default=lambda message: True)
    save_roots: tuple[str, ...] = ()
    can_save: bool = True


@dataclass(frozen=True)
class Tool:
    """A tool for language models: its input model, what it runs, and whether it writes files."""

    name: str
    title: str
    help: str
    input: type[BaseModel]
    run: Callable[..., dict[str, Any]]
    #: Saves files; offered only where saving is allowed.
    writes: bool = False
    #: May reach a site over the network (a live source), not only this computer.
    open_world: bool = False
    #: Where it is listed: in the order registered, so the first to reach for comes first.
    order: int = 0

    def schema(self) -> dict[str, Any]:
        """The input's JSON Schema, plainly written for a model to read."""
        return _plain_schema(self.input.model_json_schema())

    def describe(self) -> dict[str, Any]:
        """The tool as plain data: name, title, help, whether it writes, and its input schema."""
        return {
            "name": self.name,
            "title": self.title,
            "help": self.help,
            "writes": self.writes,
            "input": self.schema(),
        }


class _Tools(Registry[Tool]):
    def _order(self, spec: Tool) -> tuple:
        return (spec.order, spec.name)


TOOLS: Registry[Tool] = _Tools("tool")


def tool(
    name: str,
    input: type[BaseModel],
    *,
    title: str,
    writes: bool = False,
    open_world: bool = False,
    help: str | None = None,
) -> Callable:
    """Register ``fn(service, args, context) -> dict`` as a tool. Its docstring is its
    help: what a model reads to choose it, so say what it answers."""

    def register(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        text = help or (fn.__doc__ or "")
        TOOLS.add(
            Tool(
                name=name,
                title=title,
                help=" ".join(text.split()),
                input=input,
                run=fn,
                writes=writes,
                open_world=open_world,
                order=len(TOOLS),
            )
        )
        return fn

    return register


def tools(*, writes: bool = False) -> list[Tool]:
    """The tools offered: the reading ones, and the saving ones when ``writes``."""
    return [t for t in TOOLS if writes or not t.writes]


def _plain_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A JSON Schema without pydantic's titles, which only repeat the names."""
    if isinstance(schema, dict):
        return {
            k: _plain_schema(v)
            for k, v in schema.items()
            if not (k == "title" and isinstance(v, str))
        }
    if isinstance(schema, list):
        return [_plain_schema(v) for v in schema]
    return schema
