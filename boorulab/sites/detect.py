"""Which site an export came from, by how well its header fits each site's tables."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, Sequence

from .. import schema
from ..errors import ConfigError, MalformedExportError
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .base import Site


def header_fit(site: Site, header: Sequence[str], table: str = "posts") -> tuple[int, list[str]]:
    """How well a header suits a site: (declared columns found, required ones missing)."""
    spec = site.table_spec(table)
    if spec is None:
        return 0, list(schema.required(table))
    present = set(header)
    canon = schema.TABLES[table]
    found, missing = 0, []
    for name, col in spec.columns.items():
        if any(h in present for h in col.sources):
            found += 1
        elif col.required if col.required is not None else canon[name].required:
            missing.append(name)
    return found, missing


def detect_site(
    header: Sequence[str], sites: Iterable[Site], *, default: str = "", path: str = ""
) -> Site:
    """The site whose posts export has this header, or an error naming the closest.

    A site fits when every required column it declares is present. Several may fit --
    two profiles of one site, say -- and then the one that finds the most of its
    declared columns wins, the default site on a tie.
    """
    candidates = []
    for site in sites:
        if site.exports is None:
            continue  # it publishes no exports, so this cannot be one of them
        found, missing = header_fit(site, header)
        candidates.append((not missing, found, site.name == default, site.name, site, missing))
    if not candidates:
        raise ConfigError(msg("no sites are registered"), field_path=("site",))
    candidates.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
    fits, _found, _default, _name, site, missing = candidates[0]
    if fits:
        return site
    closest = min(candidates, key=lambda c: (len(c[5]), -c[1]))
    raise MalformedExportError(
        msg(
            "the posts export {path} matches no registered site. Closest is {site!r}, which "
            "needs {columns}, read from {sources}. Headers present: {headers}. Pass --site, "
            "or register a Site that reads this export",
            path=f"({path})" if path else "",
            site=closest[3],
            columns=", ".join(closest[5]),
            sources="; ".join(
                f"{name}: {' or '.join(closest[4].export_spec().posts.columns[name].sources)}"
                for name in closest[5]
            ),
            headers=", ".join(list(header)[:20]) + ("..." if len(header) > 20 else ""),
        ),
        path=path,
    )
