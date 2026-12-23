"""Extensions: Python packages and modules that add to BooruLab's registries.

The library is built from registries -- filters, sites, stages, tag ops, attributes,
parsers, metatags, prompt syntaxes, profile templates, service operations, agent tools,
file handlers, a site's extra tables -- so an extension is code that registers into
them. One made to be extended in turn opens a registry of its own for others to add to
(:func:`contribution_point`). Two places are looked in:

* packages declaring the ``boorulab.extensions`` entry point (``pip install`` one);
* modules and packages in ``<config_dir>/extensions/`` (drop one in).

A module may declare ``BOORULAB_EXTENSION = {"name": ..., "version": ..., "api": 1,
"description": ..., "repository": ..., "web": "web"}`` and a ``setup()`` function; both
are optional -- importing it is what registers its pieces. ``web`` names a folder of ES
modules the app loads (``index.js`` first), which is how an extension adds panels, actions
and widgets to the app (see ``boorulab/gui/static/js/core/app.js``). ``repository`` is
where it is published -- ``https://github.com/<owner>/<repository>`` -- which is what a
check for a newer version asks (:mod:`boorulab.extension_updates`).

One that fails to load, or targets a newer API, is reported and rolled back: what it
registered before failing is removed again, so a broken extension never leaves half of
itself behind. Extensions are local code with the app's own rights; loading them fetches
nothing from the network.

Every ``boorulab`` command runs with them (``cli_app.configured_extensions``), so a
profile, a search or an operation an extension makes possible works from the command
line as it does in the app; ``boorulab --no-extensions`` runs without.
"""

from __future__ import annotations

import logging

import importlib
import importlib.util
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable

from . import contribution_points as _points
from .contribution_points import POINTS, ContributionPoint, contribution_point
from .errors import ConfigError, UsageError
from .i18n import msg

log = logging.getLogger(__name__)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from types import ModuleType

__all__ = [
    "API_VERSION",
    "ENTRY_POINT_GROUP",
    "ContributionPoint",
    "Extension",
    "contribution_point",
    "extensions_dir",
    "load_extensions",
    "registries",
]

#: The extension API this library offers. An extension declaring a higher ``api`` is
#: refused rather than half-working.
from .extension_api import API_VERSION, ENTRY_POINT_GROUP, extensions_dir  # noqa: E402,F401


@dataclass
class Extension:
    """One extension: where it came from, what it added, and whether it failed."""

    id: str
    source: str
    name: str = ""
    version: str = ""
    api: int = API_VERSION
    description: str = ""
    #: Where it is published, as its manifest says: what a check for a newer version asks.
    repository: str = ""
    web: Path | None = None
    #: Its language files: a ``locales`` folder beside it (or the manifest's ``locales``).
    locales: Path | None = None
    contributed: dict[str, list[str]] = field(default_factory=dict)
    error: str | None = None
    enabled: bool = True

    @property
    def loaded(self) -> bool:
        return self.enabled and self.error is None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name or self.id,
            "version": self.version,
            "api": self.api,
            "description": self.description,
            "repository": self.repository,
            "source": self.source,
            "web": self.web is not None and self.loaded,
            "locales": self.locales is not None and self.loaded,
            "contributed": self.contributed,
            "error": self.error,
            "enabled": self.enabled,
            "loaded": self.loaded,
        }


def registries() -> dict[str, Any]:
    """Every registry an extension may add to, by what a person would call it: the
    library's own, then the contribution points extensions opened."""
    # The service's operations register when their modules are imported: imported here,
    # they are BooruLab's own before any extension loads -- not the first extension's
    # to import them, nor removed with it when it fails.
    from . import service  # noqa: F401
    from .service import ops as _ops  # noqa: F401
    from .agent_tools import TOOLS
    from .attributes import ATTRIBUTES
    from .file_handlers import HANDLERS
    from .profile_templates import PROFILE_TEMPLATES
    from .prompts import SYNTAXES
    from .registry import REGISTRY
    from .runner import STAGES
    from .operations import OPERATIONS
    from .combine import COMBINE
    from .prefer import PREFER
    from .shaping import GROUPINGS, SHAPERS
    from .sites import SITES
    from .sites.parsers import PARSERS
    from .sites.tables import EXTRA_TABLES
    from .suggest import SUGGESTERS
    from .syntax import METATAGS
    from .tagfiles.ops import OPS
    from .service.extension_settings import SETTINGS
    from .template import FILTERS

    return {
        "filters": REGISTRY,
        "sites": SITES,
        "stages": STAGES,
        "tag ops": OPS,
        "attributes": ATTRIBUTES,
        "parsers": PARSERS,
        "groupings": GROUPINGS,
        "shapers": SHAPERS,
        "copy preferences": PREFER,
        "combine rules": COMBINE,
        "metatags": METATAGS,
        "prompt syntaxes": SYNTAXES,
        "profile templates": PROFILE_TEMPLATES,
        "template filters": FILTERS,
        "operations": OPERATIONS,
        "agent tools": TOOLS,
        "file handlers": HANDLERS,
        "extra tables": EXTRA_TABLES,
        "suggestion sources": SUGGESTERS,
        "settings": SETTINGS,
        **POINTS,
    }


def _snapshot() -> dict[str, set[tuple[str | None, str]]]:
    return {
        kind: {(entity, name) for entity, bucket in reg._items.items() for name in bucket}
        for kind, reg in registries().items()
    }


def _added(before: dict, after: dict) -> dict[str, set[tuple[str | None, str]]]:
    return {
        kind: after[kind] - before.get(kind, set())
        for kind in after
        if after[kind] - before.get(kind, set())
    }


def _roll_back(added: dict) -> None:
    regs = registries()
    for kind, keys in added.items():
        for entity, name in keys:
            regs[kind].discard(name, entity)


def _candidates(
    directory: Path | None, entry_points: bool
) -> list[tuple[str, str, Callable[[], Any]]]:
    """``(id, source, importer)`` for every extension found, in a stable order."""
    found: list[tuple[str, str, Callable[[], Any]]] = []
    if entry_points:
        from importlib.metadata import entry_points as eps

        for ep in sorted(eps(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
            found.append((ep.name, f"entry point {ep.value}", ep.load))
    if directory is not None and directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.name.startswith((".", "_")):
                continue
            if path.suffix == ".py" or (path.is_dir() and (path / "__init__.py").exists()):
                found.append((path.stem, str(path), _file_importer(path)))
    return found


def _file_importer(path: Path) -> Callable[[], Any]:
    def load() -> ModuleType:
        init = path / "__init__.py" if path.is_dir() else path
        name = f"boorulab_extension_{path.stem}"
        spec = importlib.util.spec_from_file_location(
            name, init, submodule_search_locations=[str(path)] if path.is_dir() else None
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot import {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
        return module

    return load


def load_extensions(
    *, disabled: Iterable[str] = (), directory: Path | None = None, entry_points: bool = True
) -> list[Extension]:
    """Import every extension found, except those whose id is in ``disabled``.

    ``directory`` defaults to :func:`extensions_dir`. Never raises for an extension's
    own failure: it is reported in the returned :class:`Extension` and rolled back.
    """
    off = set(disabled)
    directory = extensions_dir() if directory is None else directory
    loaded: list[Extension] = []
    for ext_id, source, importer in _candidates(directory, entry_points):
        ext = Extension(id=ext_id, source=source)
        loaded.append(ext)
        if ext_id in off:
            ext.enabled = False
            continue
        before, points = _snapshot(), set(POINTS)
        _points._loading.append(ext_id)
        try:
            module = importer()
            _read_manifest(ext, module)
            setup = getattr(module, "setup", None)
            if callable(setup):
                setup()
        except Exception as exc:  # an extension's failure is reported, never fatal
            ext.error = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            log.warning("extension %s did not load: %s", ext_id, ext.error)
            _roll_back(_added(before, _snapshot()))
            _close_points(ext_id, points)
            continue
        finally:
            _points._loading.pop()
        ext.contributed = {
            kind: sorted(name for _, name in keys)
            for kind, keys in _added(before, _snapshot()).items()
        }
        if ext.locales is not None:
            from . import i18n

            i18n.add_folder(ext.locales)
        opened = sorted(name for name, point in POINTS.items() if point.owner == ext_id)
        if opened:
            ext.contributed["contribution points"] = opened
    return loaded


def _close_points(ext_id: str, before: set[str]) -> None:
    """After a failed load: the points it opened that nothing was added to go; one
    others already added to stays, without its owner."""
    for name, point in list(POINTS.items()):
        if name not in before and not len(point):
            del POINTS[name]
        elif point.owner == ext_id:
            point.owner, point.description = None, ""


def _read_manifest(ext: Extension, module: ModuleType) -> None:
    manifest = getattr(module, "BOORULAB_EXTENSION", None) or {}
    if not isinstance(manifest, dict):
        raise UsageError("BOORULAB_EXTENSION must be a dict")
    ext.name = str(manifest.get("name") or ext.id)
    ext.version = str(manifest.get("version") or getattr(module, "__version__", ""))
    ext.description = str(
        manifest.get("description") or (module.__doc__ or "").strip().split("\n")[0]
    )
    ext.repository = str(manifest.get("repository") or "").strip()
    ext.api = int(manifest.get("api", API_VERSION))
    if ext.api > API_VERSION:
        raise ConfigError(
            msg(
                "needs extension API {api}; this BooruLab offers {api_version}",
                api=ext.api,
                api_version=API_VERSION,
            )
        )
    base = Path(getattr(module, "__file__", "") or ".").parent
    web = manifest.get("web")
    folder = base / web if web else base / "web"
    if (web or getattr(module, "__path__", None)) and folder.is_dir():
        ext.web = folder.resolve()
    words = manifest.get("locales")
    folder = base / words if words else base / "locales"
    if (words or getattr(module, "__path__", None)) and folder.is_dir():
        ext.locales = folder.resolve()
