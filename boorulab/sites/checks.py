"""What a site definition is checked against when it is made: distinct names, canonical
columns with parsers of the right kind, an API that maps what the library needs, and
templates that read.
"""

from __future__ import annotations

import difflib
from typing import TYPE_CHECKING, Any, Sequence

from .. import schema
from ..errors import ConfigError
from .tables import TableSpec
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .base import Site


def _unique(what: str, values: Sequence[Any]) -> None:
    seen = [v for v in values if values.count(v) > 1]
    if seen:
        raise ConfigError(
            msg(
                "{what}s must be distinct; {seen} repeat",
                what=what,
                seen=sorted(set(map(str, seen))),
            )
        )


def _check_table(table: str, spec: TableSpec) -> None:
    canon = schema.TABLES[table]
    for name, col in spec.columns.items():
        if name not in canon:
            close = difflib.get_close_matches(name, list(canon), n=1)
            hint = f"; did you mean {close[0]!r}?" if close else ""
            raise ConfigError(
                msg(
                    "exports.{table}: {name!r} is not a canonical column{hint} (canonical: {canon})",
                    table=table,
                    name=name,
                    hint=hint,
                    canon=", ".join(canon),
                )
            )
        family = type(col.parse).produces
        if family != canon[name].family and not (
            # A float column may take integers: they are a float's subset.
            family == "int" and canon[name].family == "float"
        ):
            raise ConfigError(
                msg(
                    "exports.{table}.{name}: a {kind!r} parser produces {family} values, but {name} holds {family2}",
                    table=table,
                    name=name,
                    kind=col.parse.kind,
                    family=family,
                    family2=canon[name].family,
                )
            )
    absent = [n for n in schema.required(table) if n not in spec.columns]
    if absent:
        raise ConfigError(
            msg(
                "exports.{table} must declare {absent}; the library cannot work without them",
                table=table,
                absent=", ".join(absent),
            )
        )


#: Which API endpoint supplies each canonical table.
_API_ENDPOINTS = {"posts": "posts", "tags": "tags", "pools": "pools", "tag_aliases": "aliases"}


def _api_columns(site: Site, table: str) -> set[str] | None:
    """The canonical columns ``site``'s API maps for ``table``; None if it has no route."""
    if site.api is None:
        return None
    endpoint = getattr(site.api, _API_ENDPOINTS[table])
    if endpoint is None:
        return None
    columns = set(endpoint.columns)
    if table == "posts":
        columns.add("tags")
    return columns


def _check_api(site: Site) -> None:
    """The API's mappings name canonical columns, with parsers of the right family,
    and cover the required ones -- so a typo fails when the site is defined."""
    api = site.api_spec()
    names = {c.name for c in site.tag_categories}
    unknown = [c for c in api.posts.tags.groups if c not in names]
    if unknown:
        raise ConfigError(
            msg(
                "api.posts.tags: unknown tag categories {unknown}; this site has {names}",
                unknown=unknown,
                names=sorted(names),
            )
        )
    for table, attr in _API_ENDPOINTS.items():
        endpoint = getattr(api, attr)
        if endpoint is None:
            continue
        canon = schema.TABLES[table]
        for name, field_ in endpoint.columns.items():
            where = f"api.{attr}.columns.{name}"
            if table == "posts" and name == "tags":
                raise ConfigError(
                    msg("{where}: a post's tags come from api.posts.tags", where=where)
                )
            if name not in canon:
                raise ConfigError(
                    msg(
                        "{where}: not a canonical {table} column; canonical: {canon}",
                        where=where,
                        table=table,
                        canon=", ".join(canon),
                    )
                )
            family = type(field_.parse).produces
            if family != canon[name].family and not (
                family == "int" and canon[name].family == "float"
            ):
                raise ConfigError(
                    msg(
                        "{where}: a {kind!r} parser produces {family} values, but {name} holds {family2}",
                        where=where,
                        kind=field_.parse.kind,
                        family=family,
                        name=name,
                        family2=canon[name].family,
                    )
                )
        mapped = _api_columns(site, table) or set()
        missing = [n for n in schema.required(table) if n not in mapped]
        if missing:
            raise ConfigError(
                msg(
                    "api.{attr} must map {missing}; the library cannot work without them",
                    attr=attr,
                    missing=", ".join(missing),
                )
            )


def _check_template(text: str, where: tuple) -> None:
    from ..template_syntax import TemplateSyntax

    try:
        TemplateSyntax(text, field_path=where, path=False)
    except ConfigError as exc:
        raise ConfigError(msg("{where}: {exc}", where=".".join(where), exc=exc)) from None
