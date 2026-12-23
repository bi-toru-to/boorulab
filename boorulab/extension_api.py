"""What an extension and the app agree on: the extension API's version, the entry-point
group an installed extension registers under, and the folder extensions are found in.

A module of its own so the service can say these without importing the loader
(:mod:`boorulab.extensions`), which imports the service.
"""

from __future__ import annotations

from pathlib import Path

#: The version of the extension API this BooruLab offers.
API_VERSION = 1
#: The entry-point group an installed extension declares itself under.
ENTRY_POINT_GROUP = "boorulab.extensions"


def extensions_dir() -> Path:
    """The config folder's ``extensions``, where extensions are found by folder."""
    from ._config import config_dir

    return config_dir() / "extensions"
