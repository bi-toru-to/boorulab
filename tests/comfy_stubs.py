"""Stand-ins for the ComfyUI modules the pack imports, so the pack loads in a test.

ComfyUI is not installed where the tests run: these give the pack what it asks of it --
the server's route table, the user and input folders, the port ComfyUI listens on.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

from aiohttp import web

PACK = Path(__file__).resolve().parent.parent / "comfyui"


def load_pack(user_dir: Path, monkeypatch) -> tuple[types.ModuleType, web.RouteTableDef]:
    """Import the pack as ComfyUI would, against stub modules: the pack and its routes."""
    routes = web.RouteTableDef()
    server = types.ModuleType("server")
    server.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=routes))
    folder_paths = types.ModuleType("folder_paths")
    folder_paths.get_user_directory = lambda: str(user_dir)
    folder_paths.get_input_directory = lambda: str(user_dir / "input")
    cli_args = types.ModuleType("comfy.cli_args")
    cli_args.args = types.SimpleNamespace(port=8188)
    comfy = types.ModuleType("comfy")
    comfy.cli_args = cli_args
    stubs = {
        "server": server,
        "folder_paths": folder_paths,
        "comfy": comfy,
        "comfy.cli_args": cli_args,
    }
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location(
        "comfyui_boorulab", PACK / "__init__.py", submodule_search_locations=[str(PACK)]
    )
    pack = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, pack)
    spec.loader.exec_module(pack)
    return pack, routes


class _Declared(types.SimpleNamespace):
    """What a schema call declared: its arguments, kept to be read back."""


class _Kind:
    """An ``io`` type (``io.Int``, ``io.Custom("X")``): its Input and Output declare."""

    def __init__(self, name: str = ""):
        self.name = name

    def Input(self, *args, **kwargs):  # noqa: N802 -- ComfyUI's spelling
        return _Declared(kind=self.name, args=args, **kwargs)

    def Output(self, *args, **kwargs):  # noqa: N802 -- ComfyUI's spelling
        return _Declared(kind=self.name, args=args, **kwargs)


def stub_comfy_api(monkeypatch) -> None:
    """``comfy_api.latest`` as far as the nodes use it: schemas and outputs are records."""
    io = types.ModuleType("comfy_api.latest.io")
    for kind in ("Int", "String", "Boolean", "Combo", "Image", "Mask", "Video"):
        setattr(io, kind, _Kind(kind))
    io.Custom = _Kind
    io.ComfyNode = type("ComfyNode", (), {})
    io.Schema = lambda **kwargs: _Declared(**kwargs)
    io.RemoteOptions = lambda **kwargs: _Declared(**kwargs)
    io.NodeOutput = lambda *values, ui=None: _Declared(values=values, ui=ui)
    ui = types.ModuleType("comfy_api.latest.ui")
    ui.PreviewText = lambda text: _Declared(text=text)
    latest = types.ModuleType("comfy_api.latest")
    latest.io, latest.ui = io, ui
    latest.ComfyExtension = type("ComfyExtension", (), {})
    package = types.ModuleType("comfy_api")
    package.latest = latest
    for name, module in {"comfy_api": package, "comfy_api.latest": latest}.items():
        monkeypatch.setitem(sys.modules, name, module)


def route(routes: web.RouteTableDef, method: str, path: str):
    """The handler the pack registered for ``method path``."""
    return next(r.handler for r in routes if r.method == method and r.path == path)
