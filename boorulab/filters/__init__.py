"""Filter registrations.

Importing this package is what populates the registry, so ``boorulab/__init__.py``
imports it before building the query models. Each module groups one family; adding a
new family means adding a module and one import line here.
"""

from . import bridge, ids, media, pools, scalar, tags  # noqa: F401

__all__ = ["bridge", "ids", "media", "pools", "scalar", "tags"]
