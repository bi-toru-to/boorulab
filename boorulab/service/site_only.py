"""A stand-in for a workspace where only the site is known.

A module of its own, so the service's parts that need it import it rather than the
service package that is made of them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..sites.base import Site


class SiteOnly:
    """Stands in for a workspace where only the site is known -- a live search's posts,
    which have no database: what URLs, thumbnails and names need."""

    vocab = None

    def __init__(self, site: Site) -> None:
        self.site = site
