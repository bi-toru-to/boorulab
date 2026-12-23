"""How a site's exports are read: each table's columns, the parser of each, the rows to
keep, and the header of a file matched to them.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Sequence

import polars as pl
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)

from .. import schema
from .._registry import Registry
from ..errors import MalformedExportError
from .api import ApiField, LookupEndpoint, _fields
from .parsers import Parser, parser_from
from ..i18n import msg

#: Every site model is immutable and refuses unknown keys.
_FROZEN = ConfigDict(frozen=True, extra="forbid")


class Column(BaseModel):
    """Where a canonical column comes from: the headers that may hold it, and how
    its text is read.

    ``sources`` lists header names, first preferred: ``("tag_string", "tags")`` reads
    whichever the export has, which is how a renamed header is absorbed without a
    library edit. ``required`` overrides the canonical schema's default for this site.
    """

    model_config = _FROZEN

    sources: tuple[str, ...] = Field(min_length=1)
    parse: SerializeAsAny[Parser]
    required: bool | None = None

    @field_validator("sources", mode="before")
    @classmethod
    def _one_or_many(cls, value: Any) -> dict | list | tuple:
        return (value,) if isinstance(value, str) else value

    @field_validator("parse", mode="before")
    @classmethod
    def _parser(cls, value: Any) -> dict | Parser:
        return parser_from(value)


def column(*sources: str, parse: Any = "text", required: bool | None = None) -> Column:
    """``column("tag_string", parse=SplitParser())`` -- the short way to write one."""
    return Column(sources=sources, parse=parse, required=required)


class RowRule(BaseModel):
    """Rows to leave out: those whose cell is one of ``values``.

    A blank cell is kept. On e621 a blank ``is_deleted`` means "not known to be
    deleted", and dropping it at build time would be irreversible -- no later policy
    can recover a row that never reached the parquet.
    """

    model_config = _FROZEN

    sources: tuple[str, ...] = Field(min_length=1)
    values: tuple[str, ...] = Field(min_length=1)

    @field_validator("sources", "values", mode="before")
    @classmethod
    def _one_or_many(cls, value: Any) -> dict | list | tuple:
        return (value,) if isinstance(value, str) else value

    def keep(self, column: str) -> pl.Expr:
        text = pl.col(column).str.strip_chars()
        if len(self.values) == 1:
            # ne_missing, not !=: under three-valued logic `null != 't'` is null, and a
            # filter drops a null just as surely as a False.
            return text.ne_missing(self.values[0])
        return ~text.is_in(list(self.values)).fill_null(False)


class TableSpec(BaseModel):
    """One export: its file name, and where each canonical column comes from.

    ``ignore`` lists headers the site is known to have and that are deliberately not
    read (free-text descriptions, moderation timestamps). Any other header the export
    carries is reported by the build, so a new column announces itself.
    """

    model_config = _FROZEN

    stem: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_]+$")
    columns: dict[str, Column]
    drop_rows: RowRule | None = None
    ignore: tuple[str, ...] = ()

    def known_headers(self) -> set[str]:
        known = {h for c in self.columns.values() for h in c.sources} | set(self.ignore)
        if self.drop_rows is not None:
            known |= set(self.drop_rows.sources)
        return known

    def map_header(
        self, header: Sequence[str], *, table: str, site: str, path: str = ""
    ) -> HeaderMap:
        """Which header holds each canonical column, or an error naming what is missing.

        A required column with none of its headers present stops the build, naming the
        closest headers that are there -- the usual cause is a rename. An optional one
        becomes typed nulls, with a note.
        """
        present = list(header)
        canon = schema.TABLES[table]
        sources: dict[str, str] = {}
        aliased: dict[str, str] = {}
        absent: list[str] = []
        missing: list[str] = []
        for name, col in self.columns.items():
            found = next((h for h in col.sources if h in present), None)
            if found is not None:
                sources[name] = found
                if found != col.sources[0]:
                    aliased[name] = found
                continue
            needed = col.required if col.required is not None else canon[name].required
            (missing if needed else absent).append(name)
        if missing:
            raise MalformedExportError(
                _missing_message(self, missing, present, table=table, site=site, path=path),
                path=path,
            )
        rule = None
        if self.drop_rows is not None:
            rule = next((h for h in self.drop_rows.sources if h in present), None)
        undeclared = tuple(n for n in schema.optional(table) if n not in self.columns)
        known = self.known_headers()
        return HeaderMap(
            table=table,
            sources=sources,
            absent=tuple(absent),
            undeclared=undeclared,
            unknown=tuple(h for h in present if h not in known),
            rule=rule,
            rule_declared=self.drop_rows is not None,
            aliased=aliased,
        )


def _missing_message(
    spec: TableSpec, missing: list[str], present: list[str], *, table: str, site: str, path: str
) -> str:
    where = f"the {table} export" + (f" ({path})" if path else "")
    parts = []
    for name in missing:
        wanted = spec.columns[name].sources
        close = []
        for header in wanted:
            close += difflib.get_close_matches(header, present, n=3, cutoff=0.5)
        close = list(dict.fromkeys(c for c in close if c not in spec.known_headers()))
        hint = f"; closest headers present: {', '.join(close)}" if close else ""
        parts.append(f"{name!r} (read from {' or '.join(map(repr, wanted))}){hint}")
    first = missing[0]
    table_arg = "" if table == "posts" else f"{table!r}, "
    example = (
        f".with_columns({table_arg}{first}=("
        + ", ".join(repr(h) for h in spec.columns[first].sources)
        + ", 'new_name'))"
    )
    return (
        f"{where} has no column {site} needs: {'; '.join(parts)}. If the site renamed "
        f"a header, add the new name to the {site} profile: {example}"
    )


@dataclass(frozen=True)
class HeaderMap:
    """How one export's actual header lines up with its site's declaration."""

    table: str
    #: canonical column -> the header it is read from
    sources: dict[str, str]
    #: optional columns the site declares that this export lacks: written as nulls
    absent: tuple[str, ...] = ()
    #: optional canonical columns the site does not declare at all: nulls too
    undeclared: tuple[str, ...] = ()
    #: headers the site does not know about, which are not read
    unknown: tuple[str, ...] = ()
    #: the header the row rule reads, if the site has one and the export carries it
    rule: str | None = None
    rule_declared: bool = False
    #: canonical column -> header, where it was found under a later alias
    aliased: dict[str, str] = field(default_factory=dict)

    RULE = "__drop_rule"

    def read(self) -> list[str]:
        """The headers to read, in the order of :meth:`names`."""
        return list(self.sources.values()) + ([self.rule] if self.rule else [])

    def names(self) -> list[str]:
        """The names the read columns take: canonical, plus the row rule's."""
        return list(self.sources) + ([self.RULE] if self.rule else [])

    def nulls(self) -> tuple[str, ...]:
        """Every optional canonical column this export does not supply."""
        return self.absent + self.undeclared

    def notes(self) -> dict[str, object]:
        out: dict[str, object] = {}
        prefix = f"{self.table}: "
        if self.absent:
            out[prefix + "columns missing from this export, left blank"] = list(self.absent)
        for name, header in self.aliased.items():
            out[prefix + f"{name} read from"] = header
        if self.unknown:
            out[prefix + "headers the site profile does not know (not read)"] = list(self.unknown)
        if self.rule_declared and self.rule is None:
            out[prefix + "row rule's column absent, so no rows were left out"] = True
        return out


class ExtraColumn(BaseModel):
    """A column of an extra table: the headers it may be read from, first found wins,
    and what it holds."""

    model_config = _FROZEN

    sources: tuple[str, ...] = Field(min_length=1)
    #: ``list`` reads an array field, ``{a,b,"c d"}``; ``words`` splits on whitespace
    #: (a list of URLs, say). Both make a list of strings.
    type: Literal["string", "int", "float", "bool", "datetime", "list", "words"] = "string"
    #: A required column the export lacks stops the build of this table; an optional
    #: one is left blank.
    required: bool = True

    def expr(self, name: str) -> pl.Expr:
        """The column, read as text, as its type: a value that does not read is null."""
        text = pl.col(name)
        if self.type == "int":
            return text.cast(pl.Int64, strict=False).alias(name)
        if self.type == "float":
            return text.cast(pl.Float64, strict=False).alias(name)
        if self.type == "bool":
            return text.str.to_lowercase().is_in(["t", "true", "1", "yes"]).alias(name)
        if self.type == "datetime":
            return text.str.to_datetime(strict=False, time_unit="us").alias(name)
        if self.type == "list":
            items = text.str.strip_chars("{}").str.extract_all(r'"(?:[^"\\]|\\.)*"|[^,]+')
            return items.list.eval(
                pl.element().str.strip_chars('"').str.replace_all(r"\\(.)", "$1")
            ).alias(name)
        if self.type == "words":
            return text.str.extract_all(r"\S+").alias(name)
        return text.alias(name)


class ExtraTable(BaseModel):
    """A table the library itself has no use for -- tag implications, wiki pages,
    notes -- kept as it is so an extension can read it (``Workspace.table(name)``, a
    tag step's ``ctx.tables``): its columns, and where it comes from.

    ``stem`` names the site's export file, for a database built from exports. ``api``
    says how to fetch it through the site's API, for a database fetched there: a
    lookup by the names of the tags fetched (``by``), whose ``columns`` give each
    column's path in the answer. ``posts`` reads it from the posts a fetch brings, a
    row for each post kept: each column's path in a post as the API answers it (a
    title, an author, the site's own id for the post). A table may have any of them."""

    model_config = _FROZEN

    stem: str | None = Field(default=None, min_length=1, pattern=r"^[A-Za-z0-9_]+$")
    columns: dict[str, ExtraColumn] = Field(min_length=1)
    api: LookupEndpoint | None = None
    posts: dict[str, ApiField] | None = None

    @field_validator("posts", mode="before")
    @classmethod
    def _post_paths(cls, value: Any) -> Any:
        return _fields(value)

    @model_validator(mode="after")
    def _somewhere(self) -> ExtraTable:
        if self.stem is None and self.api is None and self.posts is None:
            raise ValueError(
                "an extra table comes from an export (stem), the site's API (api), the posts "
                "a fetch brings (posts), or several of them"
            )
        if self.posts is not None:
            unknown = sorted(set(self.posts) - set(self.columns))
            if unknown:
                raise ValueError(f"posts names columns the table does not have: {unknown}")
        if self.api is not None:
            unknown = sorted(set(self.api.columns) - set(self.columns))
            if unknown:
                raise ValueError(f"the api names columns the table does not have: {unknown}")
        return self

    def map_header(
        self, header: Sequence[str], *, table: str, site: str, path: str = ""
    ) -> tuple[list[str], list[str], list[str]]:
        """``(headers, names, blank)``: the headers read, the names they take, and the
        optional columns this export lacks. A required column with none of its headers
        stops the build, naming the closest headers there are."""
        present = list(header)
        read: list[str] = []
        names: list[str] = []
        blank: list[str] = []
        missing: list[str] = []
        for name, column in self.columns.items():
            found = next((h for h in column.sources if h in present), None)
            if found is not None:
                read.append(found)
                names.append(name)
            else:
                (missing if column.required else blank).append(name)
        if missing:
            close = difflib.get_close_matches(
                self.columns[missing[0]].sources[0], present, n=3, cutoff=0.5
            )
            hint = f"; closest headers present: {', '.join(close)}" if close else ""
            raise MalformedExportError(
                msg(
                    "the {table} export{path} has no column {site} declares: {missing} (read from {missing2}){hint}",
                    table=table,
                    path=f" ({path})" if path else "",
                    site=site,
                    missing=", ".join(missing),
                    missing2=" or ".join(map(repr, self.columns[missing[0]].sources)),
                    hint=hint,
                ),
                path=path,
            )
        return read, names, blank


class Exports(BaseModel):
    """The site's exports. Pools and tag aliases are optional: a site without them still
    works, a pool question says the site has no pools export, and a tag is searched for
    under the name given. ``extra`` are further exports, by table name, built as they
    are for an extension to read (:class:`ExtraTable`)."""

    model_config = _FROZEN

    posts: TableSpec
    tags: TableSpec
    pools: TableSpec | None = None
    tag_aliases: TableSpec | None = None
    extra: dict[str, ExtraTable] = Field(default_factory=dict)

    @field_validator("extra")
    @classmethod
    def _extra_names(cls, value: dict[str, ExtraTable]) -> dict[str, ExtraTable]:
        for name in value:
            _check_extra_name(name)
        return value

    def table(self, name: str) -> TableSpec | None:
        return getattr(self, name, None) if name in TABLE_NAMES else None


class ExportList(BaseModel):
    """Where a site lists its export files, and how one entry of the list reads.

    The list is JSON: a list of entries, one per file, each naming its table, its
    address and, where the site says, its size, checksum and the time it was written.
    e621's is ``/db_exports.json``. BooruLab asks for it only when a user asks for the
    site's exports (``boorulab db download``), never by itself.

    The list is read as untrusted: an entry is taken only for a table the site's
    profile reads, its file is saved under a name BooruLab makes from the table and the
    date, and its address must be https on the list's own host or one of ``hosts``.
    """

    model_config = _FROZEN

    path: str = Field(
        description="The list's address: a path under the API's base URL, such as "
        "'/db_exports.json', or a whole https address."
    )
    hosts: tuple[str, ...] = Field(
        default=(),
        description="Hosts a file may be on besides the list's own, such as "
        "'static1.e621.net'. A file anywhere else is refused.",
    )
    items: str = Field(
        default="",
        description="Where the entries are in the answer, as a dotted path; empty when "
        "the answer is the list itself.",
    )
    name: str = Field(
        default="name",
        description="The entry's field naming its table, as the table's export is named "
        "in the profile (its stem): 'posts', 'tag_aliases'.",
    )
    url: str = Field(default="url", description="The entry's field holding the file's address.")
    size: str | None = Field(
        default="file_size", description="The entry's field holding the file's size in bytes."
    )
    checksum: str | None = Field(
        default="checksum", description="The entry's field holding the file's checksum, in hex."
    )
    checksum_kind: Literal["sha256", "md5"] = "sha256"
    updated: str | None = Field(
        default="updated_at",
        description="The entry's field holding when the file was written, as an ISO 8601 "
        "time. Its date, as the site wrote it, dates the file's name.",
    )

    @field_validator("path")
    @classmethod
    def _an_address(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned.startswith("/") and not cleaned.startswith("//"):
            return cleaned
        if cleaned.startswith("https://") or _loopback(cleaned):
            return cleaned
        raise ValueError(
            f"an export list's path is a path starting with / or an https address, got {value!r}"
        )

    @field_validator("hosts")
    @classmethod
    def _host_names(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        import re

        cleaned = tuple(host.strip().lower() for host in value)
        for host in cleaned:
            if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", host):
                raise ValueError(
                    f"an export list's hosts are host names such as 'static1.e621.net', got {host!r}"
                )
        return cleaned


def _loopback(address: str) -> bool:
    """Whether ``address`` is a plain http address of this computer, which the tests'
    stand-in for a site is. The host is compared whole, as the client reads it."""
    from yarl import URL

    try:
        url = URL(address)
    except ValueError:
        return False
    return url.scheme == "http" and url.host in ("127.0.0.1", "localhost", "::1")


#: Every table a database can hold, in build order.
TABLE_NAMES = ("posts", "tags", "pools", "tag_aliases")


def _check_extra_name(name: str) -> None:
    import re

    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name in TABLE_NAMES:
        raise ValueError(
            f"an extra table's name is lower case words joined by _, and not "
            f"one of the library's own ({', '.join(TABLE_NAMES)}): {name!r}"
        )


@dataclass(frozen=True)
class SiteTable:
    """An extra table an extension adds to a site's exports without editing the site:
    ``site`` (by name), the table's ``name``, and how its export is read."""

    site: str
    name: str
    table: ExtraTable

    def __post_init__(self) -> None:
        _check_extra_name(self.name)

    @property
    def entity(self) -> str:
        return self.site


#: Extra tables extensions add, by site.
EXTRA_TABLES: Registry[SiteTable] = Registry("extra table", by_entity=True)


def register_extra_table(site: str, name: str, table: ExtraTable | Mapping[str, Any]) -> SiteTable:
    """Have ``site``'s database build the table ``name`` from its export, as ``table``
    says. It is for a table the site's profile does not declare. A table the profile
    declares wins."""
    if not isinstance(table, ExtraTable):
        table = ExtraTable.model_validate(table)
    return EXTRA_TABLES.add(SiteTable(site=site, name=name, table=table))
