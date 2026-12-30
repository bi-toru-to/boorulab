"""The registry of every site the library can build and query, by name.

A module of its own, so the parts of ``sites`` that read it -- a rating word's meaning
across sites (``naming``), the profile an error asks to change (``tables``) -- need not
import the package that registers the sites.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._registry import Registry

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .base import Site

#: Every site the library can build and query, by name.
SITES: Registry[Site] = Registry("site")

#: Site name -> the file in the sites folder it came from.
SITE_FILES: dict[str, str] = {}
