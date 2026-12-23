"""A site's API, as data: where its JSON keeps each column, how it pages, how its search
is written, and how fast and how it may be asked.

The exports are a site's bulk route; its API is the other one, for a user who has no
export or wants posts newer than the last one. Every site's API returns the same facts
in a different shape -- e621 nests a post's file under ``files.meta`` and lists its tags
as names, Danbooru keeps them flat as ``tag_string_<category>``, Gelbooru gives one
space-separated string and pages with a search term -- so the shape is declared here, as
the export headers are, and :mod:`boorulab.api` reads any site that declares one.

JSON values become text the way an export writes them -- true and false as ``t`` and
``f``, a list one item per line -- and are read by the same parsers
(:mod:`boorulab.sites.parsers`), so a column is cast in one place whichever route it came
by.

Nothing here is secret. The login and key live in the credential store
(:mod:`boorulab.credentials`); this says only how the site wants them sent.
"""

from __future__ import annotations

import string
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)

from .parsers import Parser, parser_from

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class ApiField(BaseModel):
    """One canonical column in an API response: the dotted path to its value
    (``file.md5``), and how the value, as text, is read."""

    model_config = _FROZEN

    path: str = Field(min_length=1, pattern=r"^[^.\s][^\s]*$")
    parse: SerializeAsAny[Parser] = Field(default_factory=lambda: parser_from("text"))

    @field_validator("parse", mode="before")
    @classmethod
    def _parser(cls, value: Any) -> dict | Parser:
        return parser_from(value)


def api_field(path: str, parse: Any = "text") -> ApiField:
    """``api_field("file.md5")`` -- the short way to write one."""
    return ApiField(path=path, parse=parse)


def _fields(value: Any) -> Any | dict[str, Any]:
    """A column mapping whose values may be written as a bare path."""
    if isinstance(value, dict):
        return {k: ({"path": v} if isinstance(v, str) else v) for k, v in value.items()}
    return value


class ApiTags(BaseModel):
    """Where a post's tags are.

    ``groups`` maps each tag category to the path holding that category's tags -- a JSON
    list (``tags.general``, as e621 answered until late 2026) or one string split on ``sep`` (Danbooru's
    ``tag_string_general``) -- which gives every tag its category as it arrives. ``path``
    is for a site whose posts list their tags without categories (Gelbooru's ``tags``, a
    string, or e621's, a list); the categories then come from the tags endpoint.
    """

    model_config = _FROZEN

    groups: dict[str, str] = Field(default_factory=dict)
    path: str | None = None
    sep: str = Field(default=" ", min_length=1)
    #: The site writes tag names HTML-escaped in JSON (``&#039;`` for an apostrophe).
    unescape_html: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> ApiTags:
        if bool(self.groups) == (self.path is not None):
            raise ValueError("tags: give either groups (category -> path) or path")
        return self


class Paging(BaseModel):
    """How to ask for the page below -- or above -- the posts already seen.

    Every site here can list posts newest first and continue from the lowest id seen,
    or oldest first and continue from the highest, which -- unlike page numbers -- is
    stable while posts are added and has no depth limit (e621 refuses page numbers
    above 750; Gelbooru answers "Too deep!" past 20,000 posts). ``"param"`` sends the
    cursor as a query parameter (``page=b123``, ``page=a123``); ``"search"`` adds it to
    the search (``id:<123``), for a site whose API has no cursor parameter.

    Measured on 2026-10-24: e621 and Danbooru answer ``page=a<id>`` with the posts
    just above that id, newest first within the page (so the next page starts above
    the page's highest id); Gelbooru lists upward with ``id:>N`` plus ``sort:id:asc``
    (``ascending``), the term that orders it so.

    ``"cursor"`` is for a site that pages its own way: by an offset, or by a text only it
    can read. Each answer says where the next page starts, at ``next`` (a dotted path,
    ``next_offset``), and that is sent back as ``param``; ``more``, where the site has
    one, is the path to its "there is more" flag. Such a site is read in the order it
    lists, which need not be its ids': it has no oldest first, and a top-up reads the
    whole search, keeping the posts newer than those held.
    """

    model_config = _FROZEN

    kind: Literal["param", "search", "cursor"] = "param"
    param: str = "page"
    before: str = "b{id}"
    after: str = "a{id}"
    #: A search term that makes the site list oldest first ("sort:id:asc" on Gelbooru).
    #: A site paged by a search term needs it to be read upward: without it the site
    #: answers ``id:>N`` with its newest posts, so it has no oldest first, and a database
    #: of it is brought up to date newest first. Empty where the paging parameter is
    #: enough, as on e621 and Danbooru.
    ascending: str = ""
    #: For ``"cursor"``: where an answer says the next page starts, and its flag for more.
    next: str | None = None
    more: str | None = None

    @property
    def upward(self) -> bool:
        """Whether the site can be asked for the posts just above an id, oldest first: by
        its paging parameter, or by ``ascending``, the term that orders a search so. A
        site paged by a search term alone answers with its newest posts instead, and one
        paged its own way has no such question."""
        return self.kind == "param" or (self.kind == "search" and bool(self.ascending))

    @model_validator(mode="after")
    def _cursor_has_next(self) -> Paging:
        if (self.kind == "cursor") != (self.next is not None):
            raise ValueError(
                "paging: kind 'cursor' needs next, the path in an answer to where the next "
                "page starts; the other kinds take none"
            )
        return self

    @field_validator("before", "after")
    @classmethod
    def _has_id(cls, value: str) -> str:
        if "{id}" not in value:
            raise ValueError("paging.before and paging.after must contain {id}")
        return value


class Endpoint(BaseModel):
    """One API route: its path, where the list sits in the response, and its page size.

    ``path`` may carry fixed query parameters (Gelbooru's
    ``/index.php?page=dapi&s=post&q=index&json=1``). ``items`` is the dotted path to the
    list; empty when the response is the list itself.
    """

    model_config = _FROZEN

    path: str = Field(pattern=r"^/")
    items: str = ""
    limit: int = Field(ge=1, description="The most items one request returns.")
    limit_param: str = "limit"
    params: dict[str, str] = Field(default_factory=dict)
    columns: dict[str, ApiField] = Field(default_factory=dict)

    @field_validator("columns", mode="before")
    @classmethod
    def _bare_paths(cls, value: Any) -> dict:
        return _fields(value)


class PostsEndpoint(Endpoint):
    """The post search: what it is called with, how it pages, and where each column is."""

    search_param: str = "tags"
    paging: Paging = Field(default_factory=Paging)
    tags: ApiTags
    #: The path to a post's pool ids, for a site whose posts list them (e621).
    pools: str | None = None


class LookupEndpoint(Endpoint):
    """A route that looks up many things in one request: tags by name, pools by id.

    ``by`` is the parameter taking the list and ``sep`` what joins it. Requests are cut
    so the URL stays under ``max_url`` characters, whatever ``limit`` allows.

    ``paging`` is for a lookup that can answer one key with many rows -- the aliases
    of a tag: a popular one has dozens, so 230 names can match more than a page holds.
    A full page is then followed by the next, below its lowest id. Measured on e621:
    without it, 200 forest posts' tags found 3,897 aliases, and not ``woods``. A lookup
    paged by the site's own cursor (``kind="cursor"``) follows each answer's ``next``.
    """

    by: str
    sep: str = Field(default=",", min_length=1)
    max_url: int = Field(default=3_500, ge=200)
    paging: Paging | None = None


class Account(BaseModel):
    """Where a logged-in user's details are, for a site that wants them: Danbooru's
    user agent carries the user's id, and its search-term limit depends on the account."""

    model_config = _FROZEN

    path: str = Field(pattern=r"^/")
    user_id: str | None = None
    term_limit: str | None = None


class Total(BaseModel):
    """How to ask the site how many posts it has, which is the population a related-tag
    ranking compares against when only a slice of the site was fetched."""

    model_config = _FROZEN

    path: str = Field(pattern=r"^/")
    value: str
    params: dict[str, str] = Field(default_factory=dict)


class SearchSyntax(BaseModel):
    """How a query's simple filters are written in the site's search.

    Each is a template; ``None`` means the site has no way to say it, so that filter is
    applied locally only. ``free`` lists the kinds that do not count towards the term
    limit -- on Danbooru a rating term is free (measured: two tags plus ``rating:g``
    are accepted on an account limited to two).
    """

    model_config = _FROZEN

    require: str = "{tag}"
    exclude: str | None = "-{tag}"
    rating: str | None = "rating:{code}"
    exclude_rating: str | None = "-rating:{code}"
    min_score: str | None = "score:>={value}"
    max_score: str | None = "score:<={value}"
    min_date: str | None = "date:>={value}"
    max_date: str | None = "date:<={value}"
    free: tuple[str, ...] = ()
    max_terms: int | None = Field(
        default=None,
        ge=1,
        description="Search terms an ordinary account may use; None when unlimited or "
        "unknown. A logged-in account's own limit replaces it where the site says.",
    )


_UA_FIELDS = {"version", "login", "user_id"}


class ApiSpec(BaseModel):
    """A site's API. See the module docstring."""

    model_config = _FROZEN

    base_url: str
    auth: Literal["basic", "query"] = Field(
        default="basic",
        description="How the login and key are sent: an Authorization header, or -- for "
        "a site that accepts nothing else -- query parameters.",
    )
    auth_params: tuple[str, str] = ("login", "api_key")
    login_label: str = "login"
    requires_auth: bool = False
    keys: bool = Field(
        default=True,
        description="Whether the API takes an account's key at all: False for a site that "
        "answers anyone and has nothing more for an account (Safebooru), which is then "
        "offered no key to store.",
    )
    key_help: str = Field(default="", description="Where a user makes an API key.")
    user_agent: str = "boorulab/{version}"
    user_agent_login: str | None = Field(
        default=None,
        description="The user agent with credentials, naming the account as the site "
        "asks: {login}, {user_id}.",
    )
    empty_is_none: bool = Field(
        default=False,
        description="Whether an answer with no body at all means nothing was found "
        "(Safebooru's search) rather than a fault, which it is everywhere else.",
    )
    rate: float = Field(
        default=1.0,
        gt=0,
        le=10,
        description="Requests per second, sustained: a ceiling a user may lower, never raise.",
    )
    max_requests: int = Field(
        default=200, ge=1, description="Requests one fetch may make unless told more."
    )
    bulk_note: str = ""
    posts: PostsEndpoint
    tags: LookupEndpoint | None = None
    aliases: LookupEndpoint | None = None
    pools: LookupEndpoint | None = None
    account: Account | None = None
    total: Total | None = None
    search: SearchSyntax = Field(default_factory=SearchSyntax)

    @field_validator("base_url")
    @classmethod
    def _https(cls, value: str) -> str:
        from yarl import URL

        cleaned = value.strip().rstrip("/")
        # A key travels with these requests, so never over plain http -- except to this
        # machine, where the tests run a stand-in. The host is compared whole, as the
        # client reads it: "http://localhost.example.com" and "http://localhost@example.com"
        # are other machines.
        try:
            url = URL(cleaned)
        except ValueError:
            raise ValueError(f"api base_url must be an https address, got {value!r}") from None
        if url.user is not None or url.password is not None:
            raise ValueError("api base_url may not hold a login or password")
        local = url.scheme == "http" and url.host in ("127.0.0.1", "localhost", "::1")
        if not ((url.scheme == "https" and url.host) or local):
            raise ValueError(f"api base_url must be https, got {value!r}")
        return cleaned

    @model_validator(mode="after")
    def _keys_if_required(self) -> ApiSpec:
        if self.requires_auth and not self.keys:
            raise ValueError("an API that requires an account's key must take keys (keys=True)")
        return self

    @field_validator("user_agent", "user_agent_login")
    @classmethod
    def _agent(cls, value: Any) -> Any:
        if value is None:
            return value
        names = {f for _, f, _, _ in string.Formatter().parse(value) if f}
        unknown = names - _UA_FIELDS
        if unknown:
            raise ValueError(
                f"user agent: unknown fields {sorted(unknown)}; use {', '.join(sorted(_UA_FIELDS))}"
            )
        return value

    def describe(self) -> dict[str, Any]:
        """The API as plain data, for ``boorulab site`` and a GUI's account panel."""
        return {
            "base_url": self.base_url,
            "auth": self.auth,
            "requires_auth": self.requires_auth,
            "keys": self.keys,
            "login_label": self.login_label,
            "key_help": self.key_help,
            "rate": self.rate,
            "page_size": self.posts.limit,
            "max_search_terms": self.search.max_terms,
            "tags": self.tags is not None,
            "aliases": self.aliases is not None,
            "pools": self.pools is not None,
            "site_total": self.total is not None,
        }


__all__ = [
    "Account",
    "ApiField",
    "ApiSpec",
    "ApiTags",
    "Endpoint",
    "LookupEndpoint",
    "Paging",
    "PostsEndpoint",
    "SearchSyntax",
    "Total",
    "api_field",
]
