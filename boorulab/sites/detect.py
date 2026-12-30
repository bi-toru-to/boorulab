"""Which site an export came from, by how well its header fits each site's tables."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, Sequence

from .. import schema
from ..errors import ConfigError, MalformedExportError
from ..i18n import msg
from .tables import _new_names, _where_to_change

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
    two profiles of one site, say -- and then one that finds the column of its row rule
    comes first, as an export without it isn't built; then the one that finds the most of
    its declared columns, and the default site on a tie.
    """
    candidates = []
    for site in sites:
        if site.exports is None:
            continue  # it publishes no exports, so this cannot be one of them
        found, missing = header_fit(site, header)
        rule = site.exports.posts.drop_rows
        ruled = rule is None or any(h in header for h in rule.sources)
        rank = (not missing, ruled, found, site.name == default)
        candidates.append((rank, found, site.name, site, missing))
    if not candidates:
        raise ConfigError(msg("no sites are registered"), field_path=("site",))
    candidates.sort(key=lambda c: c[0], reverse=True)
    (fits, *_), _found, _name, site, missing = candidates[0]
    if fits:
        return site
    *_, name, site, missing = min(candidates, key=lambda c: (len(c[4]), -c[1]))
    spec = site.export_spec().posts
    sources = {column: spec.columns[column].sources for column in missing}
    raise MalformedExportError(
        msg(
            "the posts export {path} matches no registered site. Closest is {site!r}, which "
            "needs {columns}, read from {sources}{hint}. If this is another site's export, "
            "that site needs a profile of its own. If {site} renamed a column, add the new "
            "name to its profile. {where}",
            path=f"({path})" if path else "",
            site=name,
            columns=", ".join(missing),
            sources="; ".join(f"{c}: {' or '.join(headers)}" for c, headers in sources.items()),
            hint=_new_names([h for s in sources.values() for h in s], header, spec.known_headers()),
            where=_where_to_change(name),
        ),
        path=path,
    )
