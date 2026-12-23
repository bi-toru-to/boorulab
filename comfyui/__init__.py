"""
@author: BooruLab
@title: BooruLab
@nickname: BooruLab
@description: Booru posts in your workflows: search a local catalogue or a site's API, load the pictures, turn their tags into prompts, check a prompt against a site's tags.
"""

# Install this folder as custom_nodes/comfyui-boorulab -- not "boorulab", which would
# hide the BooruLab library itself from ComfyUI's Python.

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import shutil
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from aiohttp import web

from . import bridge

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .nodes import BooruLabExtension

#: Seconds to wait for the library's answer to a quick question.
_REPLY_SECONDS = 30

log = logging.getLogger("boorulab")

WEB_DIRECTORY = "./web"

#: What ComfyUI's page may ask BooruLab through this pack; everything else stays with
#: the app itself.
PAGE_OPERATIONS = frozenset({"jobs", "job", "job_cancel", "prompt_check", "shared_search"})
_LOCAL = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}$")
BACKUP_SUFFIX = ".before-boorulab"


def _settings_path() -> Path:
    import folder_paths

    return Path(folder_paths.get_user_directory()) / "boorulab.json"


def _setup() -> None:
    from comfy.cli_args import args

    # ComfyUI's page, under either name for this computer: let in to call BooruLab.
    origins = [f"http://{host}:{args.port}" for host in ("127.0.0.1", "localhost")]
    bridge.configure(_settings_path(), origins)


async def _off_loop(fn: Callable) -> Any:
    return await asyncio.get_running_loop().run_in_executor(None, fn)


def _from_this_computer(request: web.Request) -> bool:
    """A request from this computer, sent by a page on it or by no page at all. ComfyUI
    may listen on the network (--listen), and some settings name a program to start."""
    try:
        address = ipaddress.ip_address(request.remote or "")
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    local = address.is_loopback or bool(mapped and mapped.is_loopback)
    origin = request.headers.get("Origin")
    return local and (origin is None or bool(_LOCAL.match(origin)))


def _error(exc: Exception, status: int = 502) -> web.Response:
    return web.json_response({"message": str(exc)}, status=status)


async def _body(request: web.Request) -> dict:
    """The request's JSON object; a 400 for anything else."""
    try:
        data = await request.json() if request.can_read_body else {}
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(
            text=json.dumps({"message": "expected a JSON object"}), content_type="application/json"
        )
    return data


def _unavailable(exc: Exception) -> web.Response:
    """An error, not an empty list: a list the page fetched is kept, so an empty one
    would stay until refreshed; an error is asked again."""
    log.warning("BooruLab: %s", exc)
    return web.json_response({"message": str(exc)}, status=HTTPStatus.SERVICE_UNAVAILABLE)


def _autocomplete_file() -> Path | None:
    """custom-scripts' autocomplete list, if that pack is loaded."""
    import nodes

    for name, folder in nodes.LOADED_MODULE_DIRS.items():
        if re.search(r"custom.?scripts", name, re.IGNORECASE):
            return Path(folder) / "user" / "autocomplete.txt"
    return None


def _routes() -> None:  # noqa: C901 -- the pack's routes, defined together around the one bridge they share
    from server import PromptServer

    routes = PromptServer.instance.routes

    @routes.get("/boorulab/databases")
    async def databases(request: web.Request) -> web.Response:
        """The databases a node may search, for its list."""
        try:
            found = await _off_loop(
                lambda: bridge.shared().call("databases", timeout=_REPLY_SECONDS)
            )
        except bridge.BridgeError as exc:
            return _unavailable(exc)
        listed = found["databases"]
        # The default first: a new node starts on it.
        listed.sort(key=lambda d: d["name"] != found.get("default_db"))
        return web.json_response([d["name"] for d in listed if d.get("built")])

    @routes.get("/boorulab/sites")
    async def sites(request: web.Request) -> web.Response:
        """The sites that can be searched through their API, for a node's list."""
        try:
            found = await _off_loop(
                lambda: bridge.shared().call("live_sources", timeout=_REPLY_SECONDS)
            )
        except bridge.BridgeError as exc:
            return _unavailable(exc)
        return web.json_response(
            [
                s["name"].removeprefix("live:")
                for s in found
                if not s.get("requires_auth") or s.get("has_key")
            ]
        )

    @routes.get("/boorulab/collections")
    async def collections(request: web.Request) -> web.Response:
        """Every database's collections, as database/collection, for a node's list."""

        def listed() -> list[str]:
            shared = bridge.shared()
            out = []
            for db in shared.call("databases", timeout=_REPLY_SECONDS)["databases"]:
                if db.get("built"):
                    found = shared.call("profiles", {"db": db["name"]}, timeout=_REPLY_SECONDS)
                    out += [
                        f"{db['name']}/{p['name']}" for p in found["profiles"] if not p.get("error")
                    ]
            return out

        try:
            return web.json_response(await _off_loop(listed))
        except bridge.BridgeError as exc:
            return _unavailable(exc)

    @routes.get("/boorulab/suggest")
    async def suggest(request: web.Request) -> web.Response:
        """Tags for a node's search field, as the app's search box suggests them: from
        the database chosen, or a database of the site searched."""
        needle = request.query.get("q", "").strip()
        db, site = request.query.get("db", ""), request.query.get("site", "")
        syntax = request.query.get("syntax") or None
        if not needle:
            return web.json_response([])

        def found() -> list:
            # No database named: BooruLab chooses one of the site searched, or its default.
            return bridge.shared().call(
                "suggest",
                {
                    "db": db or None,
                    "site": None if db else site or None,
                    "needle": needle,
                    "limit": 12,
                    "syntax": syntax,
                },
                timeout=_REPLY_SECONDS,
            )

        try:
            return web.json_response(await _off_loop(found))
        except bridge.BridgeError as exc:
            return _unavailable(exc)

    @routes.post("/boorulab/connect")
    async def connect(request: web.Request) -> web.Response:
        """Where the sidebar finds the app: the server found or started, with this
        page let in to frame it. A POST, as it changes what is allowed and may start a
        server; and only from this computer, as the settings are."""
        if not _from_this_computer(request):
            return _error(
                PermissionError("BooruLab is connected only from the computer ComfyUI runs on"),
                HTTPStatus.FORBIDDEN,
            )
        origin = str((await _body(request)).get("origin", ""))
        if not _LOCAL.match(origin):
            return _error(
                ValueError("origin must be a page on this computer"), HTTPStatus.BAD_REQUEST
            )
        shared = bridge.shared()
        if origin not in shared.origins:
            shared.origins.append(origin)
        try:
            server = await _off_loop(shared.server)
        except bridge.BridgeError as exc:
            return _error(exc)
        return web.json_response({"url": server.url, "started_here": server.started_here})

    @routes.post("/boorulab/settings")
    async def settings(request: web.Request) -> web.Response:
        """The settings from ComfyUI's Settings dialog, kept where the pack reads them.
        Only from this computer: the Python they name is a program the pack starts."""
        if not _from_this_computer(request):
            return _error(
                PermissionError(
                    "BooruLab's settings can be changed only on the computer ComfyUI runs on"
                ),
                HTTPStatus.FORBIDDEN,
            )
        data = await _body(request)
        try:
            merged = bridge.save_settings(_settings_path(), data)
        except bridge.BridgeError as exc:
            return _error(exc, HTTPStatus.BAD_REQUEST)
        _setup()
        return web.json_response(merged)

    @routes.post("/boorulab/call/{name}")
    async def call(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        if name not in PAGE_OPERATIONS:
            return _error(PermissionError(f"{name} is the app's to do"), HTTPStatus.FORBIDDEN)
        args = await _body(request)
        try:
            return web.json_response(await _off_loop(lambda: bridge.shared().call(name, args)))
        except bridge.BridgeError as exc:
            return web.json_response(
                {"message": str(exc), "field_path": exc.field_path}, status=HTTPStatus.BAD_REQUEST
            )

    @routes.get("/boorulab/autocomplete")
    async def autocomplete_state(request: web.Request) -> web.Response:
        """Whether custom-scripts is here to take the site's tags, and whether its own
        list was kept aside."""
        file = _autocomplete_file()
        if file is None:
            return web.json_response({"available": False})
        backup = file.with_name(file.name + BACKUP_SUFFIX)
        return web.json_response(
            {
                "available": True,
                "file": str(file),
                "exists": file.is_file(),
                "backup": backup.is_file(),
            }
        )

    @routes.post("/boorulab/autocomplete")
    async def autocomplete(request: web.Request) -> web.Response:
        """Put a database's tags into custom-scripts' autocomplete -- its own list kept
        aside first, once -- or put its own list back."""
        file = _autocomplete_file()
        if file is None:
            return _error(FileNotFoundError("custom-scripts is not loaded"), HTTPStatus.NOT_FOUND)
        data = await _body(request)
        backup = file.with_name(file.name + BACKUP_SUFFIX)
        if data.get("action") == "restore":
            if not backup.is_file():
                return _error(
                    FileNotFoundError("there is no list of its own to put back"),
                    HTTPStatus.NOT_FOUND,
                )
            shutil.move(backup, file)
            return web.json_response({"restored": str(file)})
        if not backup.is_file():  # the first time only: later ones are BooruLab's own
            file.parent.mkdir(parents=True, exist_ok=True)
            if file.is_file():
                shutil.copy2(file, backup)
            else:
                backup.write_text("", encoding="utf-8")
        args = {
            "kind": "autocomplete",
            "path": str(file),
            "min_count": int(data.get("min_count") or 20),
        }
        if data.get("db"):
            args["db"] = data["db"]
        try:
            result = await _off_loop(lambda: bridge.shared().run_job("tags_export", args))
        except bridge.BridgeError as exc:
            return _error(exc)
        return web.json_response({"file": str(file), "result": result})


_setup()
_routes()


async def comfy_entrypoint() -> BooruLabExtension:
    from .nodes import BooruLabExtension

    return BooruLabExtension()
