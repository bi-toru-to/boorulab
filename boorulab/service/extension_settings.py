"""Settings an extension brings from Python: shown in the app's Settings beside the app's
own, kept in the same file, checked when saved, and read back by the extension's code.

    from boorulab.service.extension_settings import SettingSpec, register_setting, setting_value

    register_setting(SettingSpec(
        name="checksums_default", label="Checksum to write", type="select",
        choices=(("sha256", "SHA-256"), ("md5", "MD5")), default="sha256",
        section="saving", section_label="Saving",
    ))
    algorithm = setting_value("checksums_default")   # what the person chose, or the default

A name is shared with every other setting -- the app's and other extensions' -- so it
starts with the extension's own name; one already registered is refused. An extension
with a web part may register its settings there instead (``app.registerSetting``); this
is for one that has none, or code that runs where the app is not open.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from .._registry import Registry
from ..errors import ConfigError
from ..i18n import msg

Kind = Literal["bool", "number", "range", "text", "select"]


@dataclass(frozen=True)
class SettingSpec:
    """One setting: how the app shows it, and what it may hold.

    ``type`` is ``bool`` (a check box), ``number`` or ``range`` (with ``min``, ``max``,
    ``step`` and a ``unit``), ``text``, or ``select`` (``choices``: value and label
    pairs). ``section`` places it in Settings: one of the app's (``display``,
    ``performance``) or a section of its own, titled ``section_label``.
    """

    name: str
    label: str
    type: Kind = "bool"
    default: Any = None
    help: str = ""
    choices: tuple[tuple[Any, str], ...] = ()
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str = ""
    section: str = ""
    section_label: str = ""
    restart: bool = False
    order: int = 50
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.type == "select" and not self.choices:
            raise ConfigError(
                msg("a select setting needs its choices: {name}", name=self.name),
                field_path=("choices",),
            )
        if self.default is not None:
            self.check(self.default)

    def check(self, value: Any) -> Any:
        """``value`` if this setting may hold it; else a ConfigError naming the setting."""
        if value is None:
            return value
        ok = {
            "bool": lambda v: isinstance(v, bool),
            "text": lambda v: isinstance(v, str),
            "select": lambda v: any(v == c for c, _ in self.choices),
        }.get(self.type, lambda v: isinstance(v, (int, float)) and not isinstance(v, bool))(value)
        if ok and self.type in ("number", "range"):
            ok = (self.min is None or value >= self.min) and (self.max is None or value <= self.max)
        if not ok:
            raise ConfigError(
                msg(
                    "{label}: {value!r} is not one it can hold ({allowed})",
                    label=self.label,
                    value=value,
                    allowed=self._allowed(),
                ),
                field_path=("patch", self.name),
                input_value=value,
            )
        return value

    def _allowed(self) -> str:
        if self.type == "select":
            return ", ".join(repr(c) for c, _ in self.choices)
        if self.type in ("number", "range"):
            low = self.min if self.min is not None else "..."
            high = self.max if self.max is not None else "..."
            return msg("a number from {low} to {high}", low=low, high=high)
        return msg("true or false") if self.type == "bool" else msg("text")

    def as_dict(self, owner: str | None = None) -> dict[str, Any]:
        """The setting as the app's ``registerSetting`` takes it."""
        out: dict[str, Any] = {
            "id": self.name,
            "label": self.label,
            "help": self.help,
            "type": self.type,
            "default": self.default,
            "order": self.order,
            "restart": self.restart,
            "owner": owner,
        }
        if self.choices:
            out["choices"] = [list(c) for c in self.choices]
        for key in ("min", "max", "step"):
            if getattr(self, key) is not None:
                out[key] = getattr(self, key)
        if self.unit:
            out["unit"] = self.unit
        if self.section:
            out["section"] = self.section
        if self.section_label:
            out["sectionLabel"] = self.section_label
        return {**out, **self.extra}


#: Every setting extensions brought from Python, by name.
SETTINGS: Registry[SettingSpec] = Registry("setting")


def register_setting(spec: SettingSpec) -> SettingSpec:
    """Offer ``spec`` in the app's Settings. A name already registered is refused."""
    return SETTINGS.add(spec)


def check_patch(patch: dict[str, Any]) -> None:
    """Refuse a change to a registered setting that it cannot hold."""
    for name, value in patch.items():
        if name in SETTINGS:
            SETTINGS.lookup(name).check(value)


def setting_value(name: str, config_dir: str | Path | None = None) -> Any:
    """A registered setting's value: what was saved, or its default when nothing was,
    or what was saved can no longer be held (a choice since withdrawn, say)."""
    from . import Service
    from .settings import SettingsStore

    spec = SETTINGS.lookup(name)
    saved = getattr(SettingsStore(Service.settings_path(config_dir)).load(), name, None)
    try:
        return spec.default if saved is None else spec.check(saved)
    except ConfigError:
        return spec.default


__all__ = ["SETTINGS", "SettingSpec", "check_patch", "register_setting", "setting_value"]
