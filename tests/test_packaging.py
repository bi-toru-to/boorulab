"""What an installed copy needs: every file the app serves is declared package data.

A wheel built without them installs and imports, and ``boorulab app`` then serves an
empty page -- so the declaration is checked against the files themselves.
"""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_app_file_is_package_data():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["boorulab"]
    package = ROOT / "boorulab"
    static = [p for p in (package / "gui" / "static").rglob("*") if p.is_file()]
    assert static, "the app's files have moved"
    missing = []
    for path in static:
        relative = path.relative_to(package).as_posix()
        # fnmatch's * crosses "/", so "dir/**/*" reads as "dir/*": anything under dir.
        if not any(fnmatch.fnmatch(relative, p.replace("**/*", "*")) for p in patterns):
            missing.append(str(relative))
    assert not missing, f"not declared as package data: {missing}"


def test_the_version_has_one_source_and_the_pack_follows_it():
    from boorulab import __version__

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" in config["project"]["dynamic"]
    assert config["tool"]["setuptools"]["dynamic"]["version"] == {
        "attr": "boorulab._version.__version__"
    }
    pack = tomllib.loads((ROOT / "comfyui" / "pyproject.toml").read_text(encoding="utf-8"))
    assert pack["project"]["version"] == __version__
