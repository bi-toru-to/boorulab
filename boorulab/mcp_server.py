"""An MCP server on stdio: BooruLab's tools for chat apps that run no shell.

The chat app (Claude Desktop, an editor…) starts ``boorulab mcp`` and speaks JSON-RPC
2.0 with it a line at a time on stdin and stdout: the Model Context Protocol's stdio
transport, written here on the standard library, so the server needs nothing beyond
BooruLab. It offers the tools of :mod:`boorulab.service.agent` -- the reading ones
always, the saving ones only with ``--allow-save``. A save needs its plan's confirmation,
and where the client can put a question to its user (elicitation), the user is asked too.

Tool calls run one at a time on a worker, so a scan of the catalogue never doubles up,
while pings and the user's answers are read as they come.
"""

from __future__ import annotations

import itertools
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, BinaryIO, Callable

from . import __version__
from .service.agent import ToolContext, ToolError, run_tool, tools
import logging

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .service import Service

log = logging.getLogger(__name__)

__all__ = ["PROTOCOLS", "McpServer", "instructions"]

#: Protocol versions spoken, newest first; a client asking another is answered in the
#: newest, as the protocol says.
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

_PARSE_ERROR, _INVALID_REQUEST, _NO_METHOD, _INVALID_PARAMS = -32700, -32600, -32601, -32602


class _NoAnswerError(Exception):
    """The client did not answer a question the server put to it."""


def instructions(writes: bool) -> str:
    """What a model is told about the server as a whole, once."""
    text = (
        "BooruLab answers questions about imageboard (booru) posts -- e621, Danbooru, "
        "Gelbooru and any board the user added -- from databases on this computer that "
        "hold a site's whole catalogue, and from the sites' APIs (live:<site>). "
        "sources lists what can be searched; search_syntax says how to write a search for "
        "a site, whose rating words and tags are its own (e621 says safe, Danbooru "
        "general). A search is booru text: tags, -tag, ~either ~or, and metatags such as "
        "rating:, score:>=, date:, order:. count_posts, top_tags, related_tags, "
        "describe_posts and compare_databases answer from the whole catalogue at once; "
        "find_posts and get_post show posts. A term that cannot be read is refused with "
        "suggestions: correct it rather than leaving it out, which would widen the search."
    )
    if writes:
        return text + (
            " Saving: plan_save first, show the user the plan -- posts, size, folder -- and "
            "only once they agree call save_posts with the plan's confirmation; never save "
            "on your own initiative. To save only some posts, end the search with limit:N: "
            "the N newest, as find_posts lists them, or the first N of its order (order:score "
            "limit:10, the ten best). A save goes into the database's folder or "
            "one the user allowed. job_status follows a save."
        )
    return text + (
        " Saving files is not offered here, so offer no save to the user; plan_save "
        "still shows what a save would do. The user can allow saving (boorulab mcp "
        "--allow-save)."
    )


class McpServer:
    """One client's session. ``write`` takes each outgoing message as a line of bytes;
    :meth:`serve` wires it to stdout, and a test can collect them instead."""

    def __init__(
        self,
        svc: Service,
        *,
        writes: bool = False,
        save_roots: tuple[str, ...] = (),
        write: Callable[[bytes], None] | None = None,
    ) -> None:
        self.svc = svc
        self.writes = writes
        self.save_roots = tuple(save_roots)
        self.protocol = PROTOCOLS[0]
        self.client: dict[str, Any] = {}
        self._write = write
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._waiting: dict[str, list] = {}
        self._cancelled: set[Any] = set()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mcp-tool")

    # -- the transport -------------------------------------------------------------

    def serve(self, stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> None:
        """Read messages until the client closes stdin. Binary on both sides, so no
        newline is translated on Windows; anything else printed goes to stderr, since
        stdout carries only the protocol."""
        stdin = stdin or sys.stdin.buffer
        out = stdout or sys.stdout.buffer

        def write(line: bytes) -> None:
            out.write(line)
            out.flush()

        self._write = self._write or write
        saved, sys.stdout = sys.stdout, sys.stderr
        try:
            for line in stdin:
                if line.strip():
                    self.receive(line)
        finally:
            sys.stdout = saved
            self.close()

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)
        for slot in list(self._waiting.values()):
            slot[0].set()

    def receive(self, line: bytes | str) -> None:
        """Handle one incoming line: a message, or a batch of them."""
        try:
            message = json.loads(line)
        except ValueError:
            self._send(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": _PARSE_ERROR, "message": "not JSON"},
                }
            )
            return
        for one in message if isinstance(message, list) else [message]:
            self._dispatch(one)

    def _send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            if self._write is None:  # before serve() chose where: the protocol's stdout
                sys.stdout.buffer.write(line.encode("utf-8"))
                sys.stdout.buffer.flush()
            else:
                self._write(line.encode("utf-8"))

    def _reply(self, id: Any, result: Any = None, error: tuple[int, str] | None = None) -> None:
        if error is not None:
            self._send(
                {"jsonrpc": "2.0", "id": id, "error": {"code": error[0], "message": error[1]}}
            )
        else:
            self._send({"jsonrpc": "2.0", "id": id, "result": result})

    def request(self, method: str, params: dict[str, Any], timeout: float = 600) -> dict:
        """Ask the client something and wait for its answer (from the worker; the
        reading thread delivers it)."""
        id = f"boorulab-{next(self._ids)}"
        answered = threading.Event()
        slot: list[Any] = [answered, None]  # the event, then the answer once it comes
        self._waiting[id] = slot
        try:
            self._send({"jsonrpc": "2.0", "id": id, "method": method, "params": params})
            if not answered.wait(timeout) or slot[1] is None:
                raise _NoAnswerError(f"no answer to {method}")
        finally:
            self._waiting.pop(id, None)
        if "error" in slot[1]:
            raise _NoAnswerError(slot[1]["error"].get("message", "refused"))
        return slot[1].get("result") or {}

    # -- dispatch --------------------------------------------------------------------

    def _dispatch(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            id = message.get("id") if isinstance(message, dict) else None
            self._reply(id, error=(_INVALID_REQUEST, "not a JSON-RPC 2.0 message"))
            return
        method, id = message.get("method"), message.get("id")
        if method is None:  # an answer to one of our requests
            slot = self._waiting.get(id) if isinstance(id, str) else None
            if slot is not None:
                slot[1] = message
                slot[0].set()
            return
        params = message.get("params") or {}
        if id is None:
            self._notified(method, params)
            return
        if method == "tools/call":
            self._worker.submit(self._call, id, params)
            return
        handler = {
            "initialize": self._initialize,
            "ping": lambda p: {},
            "tools/list": self._tools,
            # Not offered, but some clients ask regardless: nothing, rather than an error.
            "resources/list": lambda p: {"resources": []},
            "resources/templates/list": lambda p: {"resourceTemplates": []},
            "prompts/list": lambda p: {"prompts": []},
            "logging/setLevel": lambda p: {},
        }.get(method)
        if handler is None:
            self._reply(id, error=(_NO_METHOD, f"no method {method}"))
            return
        self._reply(id, handler(params))

    def _notified(self, method: str, params: dict[str, Any]) -> None:
        if method == "notifications/cancelled":
            # The call goes on (a scan has no checkpoint), but its answer is not sent.
            self._cancelled.add(params.get("requestId"))

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        asked = params.get("protocolVersion")
        self.protocol = asked if asked in PROTOCOLS else PROTOCOLS[0]
        self.client = params.get("capabilities") or {}
        info = {"name": "boorulab", "version": __version__}
        if self.protocol >= "2025-06-18":
            info["title"] = "BooruLab"
        return {
            "protocolVersion": self.protocol,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": info,
            "instructions": instructions(self.writes),
        }

    def _tools(self, params: dict[str, Any]) -> dict[str, Any]:
        out = []
        for spec in tools(writes=self.writes):
            item = {"name": spec.name, "description": spec.help, "inputSchema": spec.schema()}
            if self.protocol >= "2025-06-18":
                item["title"] = spec.title
            if self.protocol >= "2025-03-26":
                item["annotations"] = {
                    "title": spec.title,
                    "readOnlyHint": not spec.writes,
                    "destructiveHint": False,
                    "idempotentHint": not spec.writes,
                    "openWorldHint": spec.open_world,
                }
            out.append(item)
        return {"tools": out}

    def _call(self, id: Any, params: dict[str, Any]) -> None:
        name = params.get("name")
        if name not in {t.name for t in tools(writes=self.writes)}:
            self._reply(id, error=(_INVALID_PARAMS, f"no tool named {name!r}"))
            return
        try:
            result = run_tool(
                self.svc,
                name,
                params.get("arguments") or {},
                ToolContext(ask=self._ask, save_roots=self.save_roots, can_save=self.writes),
                writes=self.writes,
            )
            text = json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)
            answer: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
            if self.protocol >= "2025-06-18" and isinstance(result, dict):
                answer["structuredContent"] = json.loads(text)
        except ToolError as exc:
            answer = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except Exception as exc:  # reported to the model; the session goes on
            from .service import fault_message

            log.exception("tool %s failed", name)
            # The model's provider sees this text: no path on the user's computer in it.
            said = f"BooruLab failed: {type(exc).__name__}: {fault_message(exc)}"
            answer = {"content": [{"type": "text", "text": said}], "isError": True}
        if id in self._cancelled:
            self._cancelled.discard(id)
            return
        self._reply(id, answer)

    def _ask(self, message: str) -> bool | None:
        """Put a yes-or-no question to the user through the client, where it can ask
        (elicitation); a client that cannot has its user approve the call itself.
        True for yes, False for the user's no ("decline"), None for no answer: the
        client closed the question ("cancel"), which a client that cannot show it does
        at once, or did not answer."""
        if "elicitation" not in self.client:
            return True
        try:
            answer = self.request(
                "elicitation/create",
                {"message": message, "requestedSchema": {"type": "object", "properties": {}}},
            )
        except _NoAnswerError as exc:  # no answer is not a yes
            log.warning("the client did not answer the question: %s", exc)
            return None
        action = answer.get("action")
        return True if action == "accept" else False if action == "decline" else None
