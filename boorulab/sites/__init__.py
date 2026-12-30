"""Site profiles: what the library knows about each imageboard, as data.

The core speaks the canonical schema (:mod:`boorulab.schema`); a :class:`Site` says how one
booru's exports map onto it and supplies its own words -- rating names, tag categories,
which tags name an artist, how its CDN lays files out. Safebooru, e621, Danbooru and
Gelbooru are built in (:mod:`boorulab.sites.safebooru` and the rest). A database records the site it was built from, and a
workspace asks that site whenever something depends on it.

How to add a site
-----------------

1. Describe its exports. For each canonical column, the header(s) that may hold it and
   how the text is read::

       from boorulab.sites import Site, Exports, TableSpec, Cdn, UrlRule, column
       from boorulab.sites.parsers import SplitParser, TimestampParser

       MYBOORU = Site(
           name="mybooru",
           exports=Exports(
               posts=TableSpec(stem="posts", columns={
                   "id": column("post_id", parse="int"),
                   "md5": column("hash"),
                   "rating": column("rating", parse="rating"),
                   "tags": column("tags", parse=SplitParser(sep=" ")),
                   "file_ext": column("extension", parse="text"),
                   "score": column("points", parse="int"),
                   "created_at": column("created", parse=TimestampParser(
                       formats=("%Y-%m-%d %H:%M:%S",))),
               }),
               tags=TableSpec(stem="tags", columns={
                   "name": column("name", parse={"kind": "text", "strip": False}),
                   "category": column("type", parse="category"),
                   "post_count": column("count", parse="int"),
               }),
           ),
           ratings=(("g", "general"), ("s", "sensitive"), ("q", "questionable"),
                    ("e", "explicit")),
           tag_categories=((0, "general"), (1, "artist"), (3, "copyright"),
                           (4, "character"), (5, "meta")),
           cdn=Cdn(base_url="https://cdn.mybooru.example", variants={
               "original": UrlRule(url="{base_url}/{md5|slice:0:2}/{md5}.{file_ext}"),
           }),
       )

   Columns it does not declare are left blank, and every filter keeps working: an
   unknown value is not grounds for exclusion. Parsers are a registry too
   (:func:`boorulab.sites.parsers.register_parser`) for a format none of them reads.

2. Give it its vocabulary: ``tag_attributes`` for ``{artist}``-style names and
   artist groupings, ``tag_order`` for the default tag file, ``media_by_ext``. If the
   site makes thumbnails, declare them as a CDN variant and name it in
   ``cdn.thumbnail`` (``unavailable`` lists media types it makes none for, and
   ``alt_sources=False`` keeps a missing one from being fetched as an original); give
   ``post_page`` to link each post to its page. Galleries and a GUI show both.

3. Register it -- ``register_site(MYBOORU)`` -- in a module your recipe imports, then
   ``boorulab db build --site mybooru`` (or let the build recognise it from the posts
   header). From then on the database says which site it is, and everything follows.
   Or put it in the sites folder (:func:`sites_dir`, ``<config>/sites``), which every
   command and the app read as they start: the site as JSON (``MYBOORU.to_json()``), or
   a module that registers it. A file there of a built-in site's name replaces it.

4. If it has an API, declare it as ``api=ApiSpec(...)`` (:mod:`boorulab.sites.api`): the
   JSON path of each column, how tags are grouped, how pages continue, how its search
   writes a tag or a rating, its term limit and its rate. A site with no exports at all
   declares only that -- Safebooru, Danbooru and Gelbooru are built in that way
   (:mod:`boorulab.sites.safebooru`, :mod:`boorulab.sites.danbooru`,
   :mod:`boorulab.sites.gelbooru`) -- and is reached with
   ``boorulab api fetch --site NAME``. Credentials are never part of a site.

For what data cannot say, four hooks take Python callables: ``transform_posts`` (a
frame after parsing), ``url_expr`` (a URL layout no template can express),
``api_request`` (one request of the API, asked another way: a web page or a feed read
for its posts, or a question sent in a request's body) and ``file_address`` (a file's
address asked of the site as the file is saved). A site using them cannot be
saved as JSON, as a tag op holding a callback cannot.

The same site after a header rename is one line: ``E621.with_columns(tags=("tag_string",
"tags"))`` reads the tag list from whichever header the export has.
"""

from __future__ import annotations

import logging
import os

from pathlib import Path

from typing import Any, Iterable

from ..errors import ConfigError, UsageError
from ..i18n import msg
from ..text_input import ENCODING
from .api import (
    Account,
    ApiField,
    ApiSpec,
    ApiTags,
    LookupEndpoint,
    Paging,
    PostsEndpoint,
    SearchSyntax,
    Total,
    api_field,
)
from .base import (
    BUILD_FIELDS,
    TABLE_NAMES,
    Category,
    Cdn,
    Column,
    Exports,
    HeaderMap,
    MediaUrl,
    Rating,
    RowRule,
    Site,
    TableSpec,
    TagAttribute,
    UrlRule,
    column,
    detect_site,
    header_fit,
)
from .parsers import PARSERS, Parser, parser_from, register_parser
from .tables import (
    EXTRA_TABLES,
    ExportList,
    ExtraColumn,
    ExtraTable,
    SiteTable,
    register_extra_table,
)

from .known import SITE_FILES, SITES  # noqa: E402 -- in a module of its own

#: The site assumed when nothing names one: posts with no database, a site picker's
#: choice. e621, the built-in site with the most for BooruLab to use: exports as well
#: as an API, pools and aliases. Only a fallback: without it registered, the first
#: site registered stands in (:func:`default_site`).
DEFAULT_SITE = "e621"

#: The site every list of sites names first: safe for work, and needs no account.
LISTED_FIRST = "safebooru"

#: The site a database is assumed to be when it records none: every database built
#: before sites were recorded came from e621's exports.
UNRECORDED_SITE = "e621"


def register_site(site: Site, *, replace: bool = False) -> Site:
    """Make a site available to ``db build --site`` and to workspaces, by name.

    For example::

        register_site(E621.replace(name="e621_mirror", title="My mirror"))
        print(get_site("e621_mirror").title)  # My mirror

    ``replace=True`` replaces a site of the same name, for a profile edited while
    BooruLab runs, or for a test.

    Anything that is not a Site raises a UsageError.
    """
    if not isinstance(site, Site):
        raise UsageError(f"expected a Site, not {type(site).__name__}")
    if replace and site.name in SITES:
        SITES.discard(site.name)
    site = SITES.add(site)
    SITE_FILES.pop(site.name, None)  # not a file's any more; a file that is read is noted after
    return site


def get_site(site: str | Site | None = None) -> Site:
    """A registered site, by name. A Site is returned as given, and None gives the
    default site.

    ``site`` is a name, a Site, or None.

    An unknown name raises a ConfigError that lists the registered sites.
    """
    if isinstance(site, Site):
        return site
    if site is None:
        return default_site()
    try:
        return SITES.lookup(site)
    except ConfigError:
        raise ConfigError(
            msg(
                "no site named {site!r}; registered: {sites}. A site defined in a recipe must be registered (register_site) before it is used",
                site=site,
                sites=", ".join(SITES.names()),
            ),
            field_path=("site",),
            input_value=site,
        ) from None


def default_site() -> Site:
    """The site assumed when nothing says otherwise: e621 while it is registered, else
    the first site registered -- so a library with its own sites only never asks for
    one it does not have."""
    if DEFAULT_SITE in SITES.names():
        return SITES.lookup(DEFAULT_SITE)
    if not len(SITES):
        raise ConfigError(
            msg(
                "no sites are registered: add a site profile to the sites folder, or register one (sites.register_site)"
            ),
            field_path=("site",),
        )
    return SITES.specs()[0]


def site_of(owner: Any = None) -> Site:
    """The site something belongs to: a Site itself, or an object with ``.site`` -- a
    tag vocabulary, a filter context, a workspace -- falling back to the default."""
    if isinstance(owner, Site):
        return owner
    site = getattr(owner, "site", None)
    return site if isinstance(site, Site) else default_site()


def sites_dir() -> Path:
    """The user's sites folder: ``<config>/sites``. Site files here -- JSON profiles and
    modules that register sites -- are read as every command and the app start."""
    from pathlib import Path

    from ..credentials import config_dir

    return Path(config_dir()) / "sites"


def save_site_file(site: Site | str) -> Path:
    """Write ``site``'s whole profile into the sites folder as ``<name>.json``, to change
    it there: from the next start on, that file is the site, a built-in one too. A site
    that has a file there already, whatever its name, is changed in that one: with two, the
    one read later would be the site. Returns the file."""
    from ..paths import atomic_write, safe_name

    site = get_site(site)
    text = site.to_json()
    path = sites_dir() / f"{safe_name(site.name)}.json"
    there = next((p for p in (SITE_FILES.get(site.name), path) if p and os.path.exists(p)), None)
    if there is not None:
        raise ConfigError(
            msg("{path} is there already: change it there, or delete it first", path=there),
            field_path=("name",),
            input_value=site.name,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_write(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text + "\n")
    return path


def load_site_folder(folder: Path | None = None) -> list[dict[str, Any]]:
    """Read every site file in ``folder`` (the sites folder by default): ``*.json``, a
    site saved with :meth:`Site.to_json`, and ``*.py``, a module that registers sites.
    A site of a built-in's name replaces it. Returns, per file, the sites it gave or
    the error that kept it out -- a file that does not load is said, never fatal."""
    from pathlib import Path

    folder = Path(folder) if folder is not None else sites_dir()
    report: list[dict[str, Any]] = []
    if not folder.is_dir():
        return report
    for path in sorted(folder.iterdir()):
        if path.suffix not in (".json", ".py") or path.name.startswith(("_", ".")):
            continue
        before = {name: SITES.lookup(name) for name in SITES.names()}
        try:
            if path.suffix == ".json":
                site = Site.from_json(path.read_text(encoding=ENCODING))
                register_site(site, replace=True)
                names = [site.name]
            else:
                load_site_modules([str(path)])
                names = [n for n in SITES.names() if SITES.lookup(n) is not before.get(n)]
        except Exception as exc:  # one bad file must not keep the rest out
            log.warning("site file %s was not loaded: %s: %s", path, type(exc).__name__, exc)
            report.append({"file": str(path), "sites": [], "error": f"{type(exc).__name__}: {exc}"})
            continue
        for name in names:
            SITE_FILES[name] = str(path)
        report.append({"file": str(path), "sites": names, "error": None})
    return report


def load_site_modules(specs: Iterable[str]) -> list[str]:
    """Import modules that register sites: dotted module names, or ``.py`` paths.

    How a site defined outside the library reaches the command line, where there is no
    recipe to import it: ``boorulab db build --site-module mysites.py --site mybooru``,
    or ``BOORULAB_SITE_MODULES`` for every command.
    """
    import importlib
    import importlib.util
    import sys
    from pathlib import Path

    loaded = []
    for spec in specs:
        spec = str(spec).strip()
        if not spec:
            continue
        if spec.endswith(".py") or "/" in spec or "\\" in spec:
            path = Path(spec)
            name = f"boorulab_site_module_{path.stem}"
            module_spec = importlib.util.spec_from_file_location(name, path)
            if module_spec is None or module_spec.loader is None or not path.exists():
                raise ConfigError(
                    msg("no site module at {spec}", spec=spec),
                    field_path=("site_module",),
                    input_value=spec,
                )
            module = importlib.util.module_from_spec(module_spec)
            sys.modules[name] = module
            module_spec.loader.exec_module(module)
        else:
            importlib.import_module(spec)
        loaded.append(spec)
    return loaded


def listed_sites() -> list[Site]:
    """The registered sites in the order every list shows them: :data:`LISTED_FIRST`
    first, the rest by name."""
    return sorted(SITES, key=lambda s: (s.name != LISTED_FIRST, s.name))


def site_rows() -> list[dict[str, Any]]:
    """The registered sites, for ``boorulab sites`` and a GUI's site picker:
    :data:`LISTED_FIRST` first."""
    return [
        {
            "name": s.name,
            "title": s.title or s.name,
            "ratings": [r.name for r in s.ratings],
            "categories": len(s.tag_categories),
            "pools": s.has_table("pools"),
            "exports": s.exports is not None,
            "api": s.api is not None,
            "default": s.name == DEFAULT_SITE,
        }
        for s in listed_sites()
    ]


from .danbooru import DANBOORU  # noqa: E402  -- registered below, once the registry exists
from .e621 import E621  # noqa: E402
from .gelbooru import GELBOORU  # noqa: E402
from .safebooru import SAFEBOORU  # noqa: E402
from ..credentials import api_host  # noqa: E402

log = logging.getLogger(__name__)

register_site(SAFEBOORU)
register_site(E621)
register_site(DANBOORU)
register_site(GELBOORU)

#: Each built-in site's API address, kept apart from the registry, which a site file of
#: the same name replaces: a key stored for a built-in site without an address of its
#: own is sent to this one only (:func:`boorulab.api.client.key_host`).
BUILT_IN_API_HOSTS: dict[str, str] = {
    site.name: api_host(site.api.base_url)
    for site in (SAFEBOORU, E621, DANBOORU, GELBOORU)
    if site.api is not None
}


__all__ = [
    "Account",
    "BUILT_IN_API_HOSTS",
    "EXTRA_TABLES",
    "ExtraColumn",
    "ExtraTable",
    "SiteTable",
    "register_extra_table",
    "ApiField",
    "ApiSpec",
    "ApiTags",
    "BUILD_FIELDS",
    "LookupEndpoint",
    "Paging",
    "PostsEndpoint",
    "SearchSyntax",
    "TABLE_NAMES",
    "Total",
    "api_field",
    "Category",
    "Cdn",
    "Column",
    "DANBOORU",
    "DEFAULT_SITE",
    "E621",
    "ExportList",
    "Exports",
    "LISTED_FIRST",
    "GELBOORU",
    "HeaderMap",
    "MediaUrl",
    "PARSERS",
    "Parser",
    "Rating",
    "RowRule",
    "SAFEBOORU",
    "SITES",
    "Site",
    "TableSpec",
    "TagAttribute",
    "UNRECORDED_SITE",
    "UrlRule",
    "column",
    "default_site",
    "detect_site",
    "get_site",
    "header_fit",
    "load_site_modules",
    "load_site_folder",
    "save_site_file",
    "sites_dir",
    "SITE_FILES",
    "parser_from",
    "register_parser",
    "register_site",
    "site_of",
    "listed_sites",
    "site_rows",
]
