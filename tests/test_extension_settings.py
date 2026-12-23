"""Settings an extension brings from Python: offered by the app as that extension's, kept
in the app's settings file, refused when they cannot hold a value, read back by the
extension's code -- and a name another owner has is refused."""

from __future__ import annotations

import textwrap

import pytest

from boorulab.errors import ConfigError
from boorulab.extensions import load_extensions
from boorulab.service import Service, ServiceError
from boorulab.service.extension_settings import SETTINGS, SettingSpec, setting_value

PACER = """
    from boorulab.service.extension_settings import SettingSpec, register_setting

    BOORULAB_EXTENSION = {"name": "Pacer", "version": "1.0", "api": 1}

    register_setting(SettingSpec(
        name="pacer_speed", label="Pacer speed", type="range", min=1, max=5, step=1,
        default=3, section="games", section_label="Games",
    ))
    register_setting(SettingSpec(
        name="pacer_colour", label="Pacer colour", type="select",
        choices=(("red", "Red"), ("blue", "Blue")), default="red", section="games",
    ))
"""

RIVAL = """
    from boorulab.service.extension_settings import SettingSpec, register_setting

    BOORULAB_EXTENSION = {"name": "Rival", "version": "1.0", "api": 1}

    register_setting(SettingSpec(name="rival_ok", label="Fine", type="bool", default=False))
    register_setting(SettingSpec(name="pacer_speed", label="Not mine", type="bool"))
"""


@pytest.fixture()
def svc(tmp_path):
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "pacer.py").write_text(textwrap.dedent(PACER), encoding="utf-8")
    (folder / "rival.py").write_text(textwrap.dedent(RIVAL), encoding="utf-8")
    exts = load_extensions(directory=folder, entry_points=False)
    service = Service({}, config_dir=tmp_path / "config", extensions=exts)
    yield service
    service.close()
    for name in ("pacer_speed", "pacer_colour", "rival_ok"):
        SETTINGS.discard(name)


def test_the_app_offers_them_as_the_extensions_own(svc):
    offered = {s["id"]: s for s in svc.call("info")["settings"]}
    speed = offered["pacer_speed"]
    assert speed["owner"] == "pacer" and speed["type"] == "range"
    assert (speed["min"], speed["max"], speed["default"]) == (1, 5, 3)
    assert speed["section"] == "games" and speed["sectionLabel"] == "Games"
    assert offered["pacer_colour"]["choices"] == [["red", "Red"], ["blue", "Blue"]]


def test_a_name_another_extension_has_is_refused_and_the_extension_rolled_back(svc):
    rival = next(e for e in svc.extensions if e.id == "rival")
    assert rival.error and "pacer_speed" in rival.error
    # Its setup failed as a whole: what it registered before is gone too.
    assert "rival_ok" not in SETTINGS
    assert SETTINGS.lookup("pacer_speed").label == "Pacer speed"


def test_a_value_it_cannot_hold_is_refused_and_one_it_can_is_kept(svc):
    for bad in (9, "fast", True):
        with pytest.raises(ServiceError) as refused:
            svc.call("settings_update", {"patch": {"pacer_speed": bad}})
        assert refused.value.payload["field_path"] == ["patch", "pacer_speed"]
    with pytest.raises(ServiceError):
        svc.call("settings_update", {"patch": {"pacer_colour": "green"}})
    saved = svc.call("settings_update", {"patch": {"pacer_speed": 5, "pacer_colour": "blue"}})
    assert saved["settings"]["pacer_speed"] == 5
    # The extension's code reads what was chosen; the app's own settings are untouched.
    assert setting_value("pacer_speed", svc.config_dir) == 5
    assert setting_value("pacer_colour", svc.config_dir) == "blue"
    assert (
        svc.call("settings")["settings"]["page_size"]
        == Service({}, config_dir=svc.config_dir / "elsewhere").call("settings")["settings"][
            "page_size"
        ]
    )


def test_nothing_saved_reads_as_the_default(svc):
    assert setting_value("pacer_speed", svc.config_dir) == 3


def test_a_setting_must_be_able_to_hold_its_default():
    with pytest.raises(ConfigError):
        SettingSpec(name="x_bad", label="Bad", type="range", min=1, max=2, default=7)
    with pytest.raises(ConfigError):
        SettingSpec(name="x_none", label="No choices", type="select")
