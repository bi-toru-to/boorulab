"""Where BooruLab keeps its configuration, found with the standard library only: the
earliest module (``_threads``, which must run before polars loads) asks too.

``BOORULAB_CONFIG_DIR`` if set, else ``%APPDATA%\\boorulab`` on Windows and
``$XDG_CONFIG_HOME/boorulab`` (or ``~/.config/boorulab``) elsewhere. Outside every
workspace, so a shared or synced workspace never carries a key. (The ComfyUI pack keeps a
copy of this rule: it cannot import BooruLab.)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def config_dir() -> Path:
    """The user's BooruLab configuration folder."""
    override = os.environ.get("BOORULAB_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "boorulab"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "boorulab"
