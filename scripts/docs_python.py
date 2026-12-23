"""The Python library's reference pages (docs/reference/python/), for docs_reference.py.

Each page is written from the public names' own signatures and docstrings, so a changed
function shows in the page the next time the script runs. Every name in
``boorulab.__all__`` belongs to one group below. A name in no group is a problem, and so
is a public method with no docstring: ``problems()`` lists them, and docs_reference.py
stops on them.
"""

from __future__ import annotations

import dataclasses
import functools
import importlib
import inspect
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

#: The pages: file, title, what the page covers, and the names on it, in order.
GROUPS: list[tuple[str, str, str, list[str]]] = [
    (
        "workspace.md",
        "Workspaces",
        "A workspace is a folder that holds one built database. `Workspace` opens it, and "
        "its methods count, explain, collect and save what a query selects.",
        ["Workspace"],
    ),
    (
        "queries.md",
        "Queries and selections",
        "A query says which posts or pools to select. Collecting one gives a selection: a "
        "`PostSet` or a `PoolSet`.",
        [
            "Query",
            "PoolQuery",
            "QueryBase",
            "ScopedBlock",
            "build_query_model",
            "PostSet",
            "PoolSet",
            "Page",
        ],
    ),
    (
        "saving.md",
        "Saving files",
        "Downloading a selection's files, what a save's options are, the record a folder "
        "keeps of what was saved, and a page of thumbnails to look at first.",
        [
            "download",
            "download_async",
            "plan_downloads",
            "DownloadOptions",
            "CdnLayout",
            "DownloadReport",
            "History",
            "TagFileOptions",
            "ImagePolicy",
            "write_gallery",
            "GalleryReport",
        ],
    ),
    (
        "prompts.md",
        "Prompts",
        "Reading a prompt's terms, checking them against a site's tags, and writing tags "
        "as a prompt.",
        ["check_prompt", "format_prompt", "parse_prompt"],
    ),
    (
        "collections.md",
        "Collections and runs",
        "A collection is a whole job as data: several searches, each saved to its own "
        "folder. The library calls it a `Profile`, each search in it a `Batch`, and each "
        "step of a run a stage.",
        [
            "Profile",
            "Batch",
            "HistoryOptions",
            "RunPlan",
            "RunReport",
            "STAGES",
            "StageSpec",
            "StageContext",
            "register_stage",
            "stage",
        ],
    ),
    (
        "sites.md",
        "Sites and their APIs",
        "A `Site` tells BooruLab about one booru. `fetch` and `sync` ask a site's API for "
        "posts and write them as an export that builds into a database. Where a site "
        "lists its export files, `plan_exports` says what a folder lacks of them, "
        "`download_database` downloads them and builds, and `update_database` brings a "
        "database up to date, using whatever its site offers. All of these bring each "
        "post's tags and details, never its image or video.",
        [
            "Site",
            "SITES",
            "E621",
            "DANBOORU",
            "GELBOORU",
            "get_site",
            "register_site",
            "Credentials",
            "fetch",
            "sync",
            "FetchReport",
            "plan_exports",
            "ExportPlan",
            "download_database",
            "update_database",
            "UpdateReport",
        ],
    ),
    (
        "databases.md",
        "Databases and exports",
        "Building a database from an export, adding to one, writing part of one out as an "
        "export, and where a workspace keeps its files.",
        [
            "build_from_export",
            "append_export",
            "write_database_export",
            "ExportReport",
            "Manifest",
            "read_manifest",
            "DbPaths",
            "ensure_dirs",
            "safe_name",
            "MemoryBudget",
            "FilterCache",
            "CacheStats",
        ],
    ),
    (
        "filters.md",
        "Filters",
        "Every filter a query takes is an entry in a registry. An extension adds one with "
        "`register_filter`, and the query classes gain its field.",
        ["REGISTRY", "FilterSpec", "FieldSpec", "register_filter", "POST", "POOL"],
    ),
    (
        "progress.md",
        "Progress and cancelling",
        "Long work reports what it is doing as events, to any `Reporter`, and stops at a "
        "safe point when its `Cancellation` is set.",
        [
            "Reporter",
            "BatchReporter",
            "NullReporter",
            "CollectingReporter",
            "Cancellation",
            "Stage",
            "StageStarted",
            "Progress",
            "ItemFailed",
            "StageFinished",
            "Note",
        ],
    ),
    (
        "errors.md",
        "Errors",
        "Every error BooruLab raises on purpose is a `BooruLabError`, so one `except` "
        "catches them all.",
        [
            "BooruLabError",
            "ConfigError",
            "UnknownTagError",
            "UnknownFilterError",
            "DbNotFoundError",
            "PoolsNotBuiltError",
            "MalformedExportError",
            "RunFailed",
            "Cancelled",
            "ApiError",
            "AuthError",
            "SearchTooLongError",
        ],
    ),
]

#: Names described on the index page only.
INDEX_ONLY = ["__version__"]

#: What a name that is a value is. A value has no docstring of its own to read.
NOTES = {
    "STAGES": "Every step a run can go through, by name. `register_stage` and `stage` add to it.",
    "SITES": "Every site BooruLab knows, by name. `register_site` adds one, and `get_site` "
    "reads one.",
    "E621": "The built-in profile of e621, a `Site`.",
    "DANBOORU": "The built-in profile of Danbooru, a `Site`.",
    "GELBOORU": "The built-in profile of Gelbooru, a `Site`.",
    "REGISTRY": "Every filter, by what it filters. `REGISTRY.for_entity(POST)` lists the "
    "post filters, and `register_filter` adds one.",
    "POST": '`"post"`: what a post filter and `Query` work on.',
    "POOL": '`"pool"`: what a pool filter and `PoolQuery` work on.',
    "__version__": "BooruLab's version, as text.",
}

#: Where a model's fields are listed already: the page and the words of the link.
FIELDS_AT = {
    "Profile": ("../settings.md#a-collection", "A collection"),
    "Batch": ("../settings.md#a-batch", "A batch"),
    "DownloadOptions": ("../settings.md#downloading", "Downloading"),
    "TagFileOptions": ("../settings.md#tag-files", "Tag files"),
    "ImagePolicy": ("../settings.md#images", "Images"),
    "HistoryOptions": ("../settings.md#the-folders-record", "The folder's record"),
    "Site": ("../site-profiles.md", "Site profiles"),
}

#: The page of names reached by a dotted path: each name, and the module to import it from.
#: They are what the public names take and return.
MORE_FILE = "more.md"
MORE = {
    "TagVocab": "boorulab.db.tags",
    "PoolIndex": "boorulab.db.pools",
    "ExtraTables": "boorulab.db.extra",
    "DbStatus": "boorulab.db.resolve",
    "BuildReport": "boorulab.db.common",
    "FilterStep": "boorulab.registry",
    "FilterContext": "boorulab.registry",
    "TagPipeline": "boorulab.tagfiles",
    "TagFileReport": "boorulab.tag_writer",
    "ResizeReport": "boorulab.images",
    "PromptSyntax": "boorulab.prompts",
    "PromptTerm": "boorulab.prompts",
    "PromptCheck": "boorulab.prompts",
    "CheckedTerm": "boorulab.prompts",
    "Diagnostic": "boorulab.diagnostics",
    "BatchPlan": "boorulab.runner.plan",
    "BatchResult": "boorulab.runner.report",
    "fetch_async": "boorulab.api.fetch",
    "sync_async": "boorulab.api.fetch",
    "plan_exports_async": "boorulab.api.site_exports",
    "PlannedExport": "boorulab.api.site_exports",
    "RemoteExport": "boorulab.api.site_exports",
    "ExportDownload": "boorulab.api.site_exports",
    "ExportListing": "boorulab.api.site_exports",
    "UpdateWay": "boorulab.api.update",
    "register_extra_table": "boorulab.sites.tables",
}
MORE_LEAD = (
    "What the library's main names take and return, and a few functions beside them. Each "
    "is imported from its own module, which its entry names. These may change between "
    "versions more freely than the names `from boorulab import ...` gives."
)

#: Names for a choice of values, which signatures use: the module each is written in, and
#: what it means.
ALIASES = {
    "Event": ("boorulab.events", "Any of the events a `Reporter` takes."),
    "MissingPolicy": (
        "boorulab.registry",
        'What a filter does with a row whose value is unknown: `"keep"` or `"drop"`.',
    ),
    "SortBy": ("boorulab.options.query", "The orders a query can sort by."),
    "TagCounts": (
        "boorulab.api.fetch",
        "Where a fetch takes its tag counts from: the site, or the posts it fetched.",
    ),
    "ExportFormat": ("boorulab.exchange", "The file formats an export can be written in."),
    "Thumbnails": (
        "boorulab.gallery",
        "Whether a gallery's thumbnails are files beside the page, or the site's own addresses.",
    ),
}

#: Types a signature names that have no entry here, and where each is described instead.
ELSEWHERE = {
    # The parts of a site profile: reference/site-profiles.md and reference/site-modules.md.
    "ApiSpec",
    "Exports",
    "ExtraTable",
    "TableSpec",
    "TagAttribute",
    "UrlRule",
    # Internal to a fetch and to a search of several sites; given, never made, by a caller.
    "ExportWriter",
    # A tag step's base class, which an extension's step is a kind of, and the record
    # register_extra_table gives back: docs/extending.md and docs/sites/add-a-site.md.
    "TagOp",
    "SiteTable",
    "Translation",
}

REPO_BLOB = "https://github.com/bi-toru-to/boorulab/blob/main/"
WIDTH = 88
_PROBLEMS: list[str] = []
#: Each capitalised name an annotation used, and where: checked once the pages are written.
_USED: dict[str, str] = {}


def _problem(text: str) -> None:
    if text not in _PROBLEMS:
        _PROBLEMS.append(text)


# -- the names ----------------------------------------------------------------------------------


def _boorulab() -> Any:
    return importlib.import_module("boorulab")


@functools.cache
def resolve(name: str) -> Any:
    """The object a public name stands for, read from the module that defines it:
    ``boorulab.download`` is a package too, and which of the two the attribute gives
    depends on what has been imported."""
    package = _boorulab()
    if name in MORE:
        return getattr(importlib.import_module(MORE[name]), name)
    if name in ("Query", "PoolQuery"):
        return getattr(package, name)
    return getattr(importlib.import_module(package._WHERE[name], "boorulab"), name)  # noqa: SLF001


def groups() -> list[tuple[str, str, str, list[str]]]:
    """Every page of names: the public ones, then the page of dotted-path names."""
    return [*GROUPS, (MORE_FILE, "More names", MORE_LEAD, list(MORE))]


def _public_classes() -> dict[type, str]:
    return {
        resolve(name): name
        for _, _, _, names in groups()
        for name in names
        if inspect.isclass(resolve(name))
    }


def _is_model(cls: type) -> bool:
    return hasattr(cls, "model_fields") and hasattr(cls, "model_json_schema")


def _field_names(cls: type) -> set[str]:
    names: set[str] = set()
    if dataclasses.is_dataclass(cls):
        names |= {f.name for f in dataclasses.fields(cls)}
    if _is_model(cls):
        names |= set(cls.model_fields)
        marked = getattr(cls, "__pydantic_decorators__", None)
        for kind in ("validators", "field_validators", "root_validators", "model_validators"):
            names |= set(getattr(marked, kind, {}) or {})
    return names


def base_of(cls: type) -> str | None:
    """The nearest public class ``cls`` is a kind of."""
    public = _public_classes()
    return next((public[b] for b in cls.__mro__[1:] if b in public), None)


@dataclasses.dataclass
class Member:
    name: str
    kind: str  # "method", "classmethod", "staticmethod", "property" or "attribute"
    target: Any
    doc: str
    owner: type


@functools.cache
def members(name: str) -> tuple[Member, ...]:
    """The public members ``name`` adds to its public base, in the order they are written."""
    cls = resolve(name)
    public = _public_classes()
    fields = _field_names(cls)
    base = resolve(base_of(cls) or name)
    found: dict[str, Member] = {}
    for klass in cls.__mro__:
        if klass is not cls and klass in public:
            break
        if klass.__module__.split(".")[0] != "boorulab":
            continue
        for key, raw in vars(klass).items():
            if key.startswith("_") or key in found or key in fields or key == "model_config":
                continue
            member = _member(key, raw, klass)
            if member is None:
                continue
            if member.kind == "attribute" and base is not cls and hasattr(base, key):
                continue  # the base's page lists it
            if not member.doc and member.kind != "attribute":
                if base is not cls and hasattr(base, key):
                    continue  # the base's page says what it does
                _problem(f"{name}.{key} has no docstring")
            found[key] = member
    return tuple(found.values())


@functools.cache
def comments(cls: type) -> dict[str, str]:
    """What the ``#:`` comments above a class's attributes and fields say, by name, each as
    one paragraph. Its bases' are included; the class's own win."""
    found: dict[str, str] = {}
    for klass in reversed(cls.__mro__):
        if klass.__module__.split(".")[0] != "boorulab":
            continue
        try:
            lines = inspect.getsource(klass).splitlines()
        except (OSError, TypeError):
            continue
        held: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("#:"):
                held.append(stripped[2:].strip())
                continue
            named = re.match(r"(\w+)\s*(?::[^=]*)?(?:=|$)", stripped)
            if held and named:
                found[named.group(1)] = " ".join(" ".join(held).split())
            held = []
    return found


def in_package(file: str, package: str) -> str:
    """``file`` as it is under the folder of the module file ``package``. Not by looking for
    the folder's name: a clone of the repository, and GitHub's own, is a ``boorulab`` too."""
    return Path(file).resolve().relative_to(Path(package).resolve().parent).as_posix()


def source_link(target: Any) -> str:
    """A link to the file on GitHub that defines ``target`` (a module's name for a value)."""
    if isinstance(target, str):
        module = importlib.import_module(target, "boorulab")
        file = module.__file__ or ""
    else:
        file = inspect.getsourcefile(inspect.unwrap(target)) or ""
    shown = in_package(file, sys.modules["boorulab"].__file__ or "")
    return f"\nSource: [`boorulab/{shown}`]({REPO_BLOB}boorulab/{shown})\n"


def _member(key: str, raw: Any, owner: type) -> Member | None:
    if isinstance(raw, classmethod):
        kind, target = "classmethod", raw.__func__
    elif isinstance(raw, staticmethod):
        kind, target = "staticmethod", raw.__func__
    elif isinstance(raw, property):
        kind, target = "property", raw.fget
    elif isinstance(raw, functools.cached_property):
        kind, target = "property", raw.func
    elif inspect.isclass(raw) or type(raw).__name__.endswith("_descriptor"):
        return None
    elif callable(raw):
        kind, target = "method", raw
    else:
        return Member(key, "attribute", raw, "", owner)
    # Its own docstring, not one inspect finds on a base: an override that says nothing new
    # is left to the base's page.
    return Member(key, kind, target, inspect.cleandoc(target.__doc__ or ""), owner)


def anchor(name: str) -> str:
    return name.replace(".", "-")


@functools.cache
def places() -> dict[str, tuple[str, str]]:
    """Every documented name and member: where it is, as (file, anchor)."""
    found: dict[str, tuple[str, str]] = {name: (MORE_FILE, anchor(name)) for name in ALIASES}
    for file, _, _, names in groups():
        for name in names:
            found[name] = (file, anchor(name))
            if inspect.isclass(resolve(name)):
                for member in members(name):
                    if member.kind != "attribute":
                        full = f"{name}.{member.name}"
                        found[full] = (file, anchor(full))
    return found


# -- signatures ---------------------------------------------------------------------------------


def _annotation(value: Any, where: str) -> str:
    if isinstance(value, str):
        for word in re.findall(r"[A-Za-z_][\w.]*", value):
            _USED.setdefault(word.split(".")[-1], where)
        return value.replace("'", '"')  # quoted as a default beside it is
    if value is None:
        return "None"
    if isinstance(value, type):
        return value.__name__
    _problem(
        f"{where}: an annotation that is not text ({value!r}); its module needs "
        "`from __future__ import annotations`"
    )
    return "Any"


def _default(value: Any, scope: dict[str, Any]) -> str:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (tuple, list)) and value and type(value) in (tuple, list):
        inner = ", ".join(_default(v, scope) for v in value)
        if isinstance(value, list):
            return f"[{inner}]"
        return f"({inner},)" if len(value) == 1 else f"({inner})"
    if isinstance(value, (set, frozenset)) and value:
        inner = ", ".join(sorted(_default(v, scope) for v in value))
        return f"frozenset({{{inner}}})" if isinstance(value, frozenset) else f"{{{inner}}}"
    text = repr(value)
    if text.startswith("<"):
        # An object with no written form: the constant that names it, where there is one.
        named = [k for k, v in scope.items() if v is value and k.isupper()]
        return sorted(named)[0].lstrip("_") if named else "..."
    return text


def _factory(cls: type, name: str) -> str:
    if dataclasses.is_dataclass(cls):
        for field in dataclasses.fields(cls):
            if field.name == name and field.default_factory is not dataclasses.MISSING:
                made = field.default_factory
                plain = {list: "[]", dict: "{}", set: "set()", tuple: "()"}
                if made in plain:
                    return plain[made]  # type: ignore[index]
                made_name = getattr(made, "__name__", "")
                return f"{made_name}()" if made_name.isidentifier() else "..."
    return "..."


def call(prefix: str, target: Any, *, skip: int = 0, cls: type | None = None) -> str:
    """``prefix(parameters) -> result`` as Python writes it, one parameter to a line when
    it is long. ``skip`` leaves out ``self``; ``cls`` is given for a class's own call."""
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        return ""
    scope = getattr(sys.modules.get(inspect.unwrap(target).__module__), "__dict__", {})
    # A parameter whose name starts with _ is the library's own, not a caller's.
    given = [p for p in list(signature.parameters.values())[skip:] if not p.name.startswith("_")]
    parts: list[str] = []
    star = any(p.kind is p.VAR_POSITIONAL for p in given)
    for index, p in enumerate(given):
        if p.kind is p.KEYWORD_ONLY and not star:
            parts.append("*")
            star = True
        text = {p.VAR_POSITIONAL: "*", p.VAR_KEYWORD: "**"}.get(p.kind, "") + p.name
        annotated = p.annotation is not p.empty
        if annotated:
            text += ": " + _annotation(p.annotation, f"{prefix}({p.name})")
        if p.default is not p.empty:
            shown = (
                _factory(cls, p.name)
                if cls is not None and repr(p.default) == "<factory>"
                else _default(p.default, scope)
            )
            text += (" = " if annotated else "=") + shown
        parts.append(text)
        after = given[index + 1] if index + 1 < len(given) else None
        if p.kind is p.POSITIONAL_ONLY and (after is None or after.kind is not p.POSITIONAL_ONLY):
            parts.append("/")
    result = ""
    if cls is None and signature.return_annotation is not signature.empty:
        result = " -> " + _annotation(signature.return_annotation, f"{prefix}()")
    # Not unwrapped: a blocking form wraps its coroutine function (functools.wraps), and
    # is called without await.
    if inspect.iscoroutinefunction(target):
        prefix = "await " + prefix
    line = f"{prefix}({', '.join(parts)}){result}"
    if len(line) <= WIDTH:
        return line
    return f"{prefix}(\n" + "".join(f"    {part},\n" for part in parts) + f"){result}"


#: Parameters that mean one thing wherever they are taken. An entry whose docstring does
#: not name one gets this sentence, so the wording is written once.
STANDARD = {
    "reporter": "`reporter` is a {Reporter} that is told how the work is going.",
    "cancel": "`cancel` is a {Cancellation} that stops the work.",
    "field_path": (
        "`field_path` says where the checked value sits in a larger one, so that an error "
        "names the right field."
    ),
}
SAID = re.compile(r"``(.+?)``", re.S)
FORM = re.compile(r"\AThe blocking form of :func:`(\w+)`")


def whole_doc(doc: str) -> str:
    """A docstring, with the docstring of the function it is the blocking form of: the two
    take the same parameters, and the reader of one should not need the other's page."""
    form = FORM.match(doc)
    if form and form.group(1) in places():
        other = inspect.getdoc(resolve(form.group(1))) or ""
        # _aio.blocking already copies it in: once is enough.
        return doc if other in doc else doc + "\n\n" + other
    return doc


def parameters(full: str, target: Any, doc: str, here: str, *, skip: int = 0) -> str:
    """The sentences for the standard parameters ``doc`` does not name. Any other optional
    parameter it does not name is a problem: a required one is the subject of the first
    line, and an optional one is what a reader comes to look up."""
    try:
        given = list(inspect.signature(target).parameters.values())[skip:]
    except (TypeError, ValueError):
        return ""
    named = {w for span in SAID.findall(doc) for w in re.findall(r"[A-Za-z_]\w*", span)}
    out = []
    for p in given:
        if p.name in named or p.name.startswith("_"):
            continue
        if p.name in STANDARD:
            links = {name: _link(name, here, None) for name in ("Reporter", "Cancellation")}
            out.append(STANDARD[p.name].format(**links))
        elif p.default is not p.empty or p.kind in (
            p.KEYWORD_ONLY,
            p.VAR_KEYWORD,
            p.VAR_POSITIONAL,
        ):
            _problem(f"{full}: the docstring does not say what `{p.name}` is")
    return "\n" + " ".join(out) + "\n" if out else ""


def _code(text: str) -> str:
    return f"\n```python\n{text}\n```\n"


# -- docstrings as Markdown ---------------------------------------------------------------------

ROLE = re.compile(r":(?:\w+:)?\w+:`([^`]+)`")
DOUBLE = re.compile(r"``(.+?)``", re.S)
SPAN = re.compile(r"(`[^`]+`)")


def _link(target: str, here: str, context: str | None) -> str:
    short = target.startswith("~")
    path = target.lstrip("~.")
    parts = path.split(".")
    shown = parts[-1] if short else path
    tries = [path, ".".join(parts[-2:]), parts[-1]]
    if context and len(parts) == 1:
        tries.insert(0, f"{context}.{path}")
    for name in tries:
        if name in places():
            file, mark = places()[name]
            return f"[`{shown}`]({'' if file == here else file}#{mark})"
    return f"`{shown}`"


def _inline(text: str, here: str, context: str | None) -> str:
    text = DOUBLE.sub(lambda m: "`" + " ".join(m.group(1).split()) + "`", text)
    text = ROLE.sub(lambda m: _link(m.group(1), here, context), text)
    pieces = SPAN.split(text)
    return "".join(p if p.startswith("`") else p.replace("<", "&lt;") for p in pieces)


def markdown(doc: str, here: str, context: str | None = None) -> str:
    """A docstring as Markdown: its roles as code (linked where the name has a place in
    these pages), and the indented block after a ``::`` as Python."""
    out: list[str] = []
    prose: list[str] = []
    block: list[str] | None = None

    def flush() -> None:
        if prose:
            out.append(_inline("\n".join(prose), here, context))
            prose.clear()

    for line in doc.splitlines():
        if block is not None:
            if line.strip() and not line.startswith(" "):
                body = inspect.cleandoc("\n".join(block))
                out.append(f"```python\n{body}\n```\n")
                block = None
            else:
                block.append(line)
                continue
        if line.rstrip().endswith("::"):
            kept = line.rstrip()[:-2].rstrip()
            if kept.strip() != "For example":
                # The examples' test finds them by this lead-in, and runs them.
                _problem(
                    f"{context or here}: a code block led in by {kept.strip()!r}, not 'For example::'"
                )
            if kept:
                prose.append(kept if kept.endswith((":", ".")) else kept + ":")
            prose.append("")
            flush()
            block = []
            continue
        prose.append(line)
    if block is not None:
        out.append(f"```python\n{inspect.cleandoc(chr(10).join(block))}\n```\n")
    flush()
    return "\n".join(out).strip() + "\n"


def summary(name: str, here: str) -> str:
    """A name's first paragraph, on one line, for the index's table."""
    if name in NOTES:
        return NOTES[name]
    target = resolve(name)
    first = (inspect.getdoc(target) or "").split("\n\n")[0]
    text = _inline(first.removesuffix("::").rstrip(), here, None)
    return " ".join(text.split())


# -- the pages ----------------------------------------------------------------------------------


def _fields_text(name: str, cls: type, fields: Callable[[Any], list[str]]) -> str:
    head = "\n| Option | Title | Default | What it does |\n|---|---|---|---|\n"
    if name in FIELDS_AT:
        link, words = FIELDS_AT[name]
        return f"\nEvery field is a keyword argument. They are listed in [{words}]({link}).\n"
    if name == "Query":
        return (
            "\nEvery field is a keyword argument: those of [`QueryBase`](#QueryBase), and "
            "one for each post filter. The filters are listed in "
            "[Search syntax](../query-syntax.md#filters).\n"
        )
    if name == "PoolQuery":
        from boorulab.registry import POOL, REGISTRY

        rows = "".join(
            f"| `{spec.name}` | {_cell(spec.field.label or spec.name)}. "
            f"{_cell(spec.field.help)} |\n"
            for spec in REGISTRY.for_entity(POOL)
        )
        return (
            "\nEvery field is a keyword argument: those of [`QueryBase`](#QueryBase), and "
            "one for each pool filter:\n\n| Filter | What it does |\n|---|---|\n" + rows
        )
    return "\nEvery field is a keyword argument:\n" + head + "\n".join(fields(cls)) + "\n"


def _cell(text: Any) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def _class(name: str, cls: type, here: str, fields: Callable[[Any], list[str]]) -> Iterator[str]:
    base = base_of(cls)
    if base:
        file, mark = places()[base]
        yield (
            f"\nA kind of [`{base}`]({'' if file == here else file}#{mark}): it has "
            "everything that class has.\n"
        )
    if _is_model(cls):
        pass
    elif not getattr(cls, "_is_protocol", False):
        text = call(name, cls, cls=cls)
        if text:
            yield _code(text)
    doc = inspect.getdoc(cls) if "__doc__" in vars(cls) else ""
    if not doc:
        _problem(f"{name} has no docstring")
    yield "\n" + markdown(doc or "", here, name)
    if _is_model(cls):
        yield _fields_text(name, cls, fields)
    said = comments(cls)
    noted_fields = [
        f"- `{f.name}`: {_inline(said[f.name], here, name)}\n"
        for f in (dataclasses.fields(cls) if dataclasses.is_dataclass(cls) else ())
        if f.name in said
    ]
    if noted_fields:
        yield "\nMore about some of its fields:\n\n" + "".join(noted_fields)
    attributes = [m for m in members(name) if m.kind == "attribute"]
    if attributes:
        scope = vars(sys.modules[cls.__module__])
        lines = []
        for member in attributes:
            noted = getattr(member.owner, "__annotations__", {}).get(member.name)
            kind = f": {_annotation(noted, f'{name}.{member.name}')}" if noted else ""
            shown = f"{member.name}{kind} = {_default(member.target, scope)}"
            about = comments(member.owner).get(member.name, "")
            if not about:
                _problem(
                    f"{name}.{member.name} is a public attribute: say what it is in a #: comment"
                )
            lines.append(f"- `{shown}`: {_inline(about, here, name)}\n")
        yield "\nAttributes of the class:\n\n" + "".join(lines)
    yield from _methods(name, here)


def _methods(name: str, here: str) -> Iterator[str]:
    """Each method and property of a class: its heading, signature and docstring."""
    for member in members(name):
        if member.kind == "attribute":
            continue
        full = f"{name}.{member.name}"
        yield f"\n### {full} {{#{anchor(full)}}}\n"
        if member.kind == "property":
            result = inspect.signature(member.target).return_annotation
            kind = "" if result is inspect.Signature.empty else f": {_annotation(result, full)}"
            yield _code(f"{full}{kind}")
        else:
            yield _code(call(full, member.target, skip=member.kind != "staticmethod"))
        if member.kind in ("classmethod", "staticmethod"):
            yield "\nCalled on the class itself.\n"
        yield "\n" + markdown(member.doc, here, name)
        if member.kind != "property":
            yield parameters(
                full, member.target, member.doc, here, skip=member.kind != "staticmethod"
            )


#: The guide page that shows a reference page's names in use: its path from the
#: reference's folder, and its title.
GUIDE = {
    "workspace.md": ("../../python/first-script.md", "Your first script"),
    "queries.md": ("../../python/queries.md", "Build a query"),
    "saving.md": ("../../python/saving.md", "Save files"),
    "collections.md": ("../../python/collections.md", "Run a collection"),
    "sites.md": ("../../python/sites-and-data.md", "Databases and sites"),
    "databases.md": ("../../python/sites-and-data.md", "Databases and sites"),
    "filters.md": ("../../extending.md", "Writing an extension"),
    "progress.md": ("../../python/progress-errors.md", "Progress, stopping and errors"),
    "errors.md": ("../../python/progress-errors.md", "Progress, stopping and errors"),
}


def group_page(
    index: int, front: Callable[[str, str, str], str], fields: Callable[[Any], list[str]]
) -> str:
    file, title, lead, names = groups()[index]
    shown = GUIDE.get(file)
    guide = f" [{shown[1]}]({shown[0]}) shows them in use." if shown else ""
    how = (
        ""
        if file == MORE_FILE
        else f" Import each name from `boorulab`, as in `from boorulab import {names[0]}`."
    )
    out = [
        front(
            "reference",
            title,
            f"{lead}{how}{guide} This page is part of the [Python library reference](index.md).",
        )
    ]
    for name in names:
        target = resolve(name)
        out.append(f"\n## {name} {{#{anchor(name)}}}\n")
        if name in MORE:
            out.append(f"\nImport it with `from {MORE[name]} import {name}`.\n")
        if inspect.isclass(target):
            out.extend(_class(name, target, file, fields))
        elif inspect.isroutine(target) or callable(target):
            out.append(_code(call(name, target)))
            doc = inspect.getdoc(target) or ""
            if not doc:
                _problem(f"{name} has no docstring")
            doc = whole_doc(doc)
            out.append("\n" + markdown(doc, file))
            out.append(parameters(name, target, doc, file))
        elif name in NOTES:
            out.append("\n" + NOTES[name] + "\n")
        else:
            _problem(f"{name} is a value: say what it is in NOTES")
        out.append(
            source_link(
                target
                if inspect.isclass(target) or inspect.isroutine(target)
                else _boorulab()._WHERE[name]  # noqa: SLF001
            )
        )
    if file == MORE_FILE:
        for name, (module, about) in ALIASES.items():
            out.append(f"\n## {name} {{#{anchor(name)}}}\n\n{about}\n")
            out.append(_code(_written(module, name)))
            out.append(f"\nImport it with `from {module} import {name}`.\n")
            out.append(source_link(module))
    return "".join(out)


def _written(module: str, name: str) -> str:
    """``name = ...`` as the module's source writes it."""
    import ast

    source = inspect.getsource(importlib.import_module(module))
    for node in ast.parse(source).body:
        targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
            isinstance(t, ast.Name) and t.id == name for t in targets
        ):
            return ast.get_source_segment(source, node) or ""
    _problem(f"{name} is not assigned in {module}")
    return ""


def index_page(front: Callable[[str, str, str], str]) -> str:
    out = [
        front(
            "reference",
            "Python library reference",
            "Every name `from boorulab import ...` gives: what it is, how it is called and "
            "what it does. These pages are written from the library's own signatures and "
            "docstrings. [The Python library](../../python/index.md) shows the library in "
            "use, one task at a time. A script that imports BooruLab needs it installed "
            "where the script's Python can find it: "
            "[Using it from Python](https://github.com/bi-toru-to/boorulab/blob/main/README.md#using-it-from-python).",
        )
    ]
    out.append(
        "\n## What is stable {#stable}\n\n"
        "- The names `from boorulab import ...` gives, and the registries they add to, keep "
        "their signatures within a minor version: 0.1.1 takes what 0.1.0 took.\n"
        "- The names on [More names](more.md) may change in any version. They are here "
        "because the stable names take and return them.\n"
        "- A name that starts with `_`, and a module not named on these pages, is private.\n"
    )
    for file, title, lead, names in groups():
        out.append(f"\n## [{title}]({file})\n\n{lead}\n\n| Name | What it is |\n|---|---|\n")
        for name in names:
            out.append(
                f"| [`{name}`]({file}#{anchor(name)}) | {_cell(summary(name, 'index.md'))} |\n"
            )
        if file == MORE_FILE:
            for name, (_, about) in ALIASES.items():
                out.append(f"| [`{name}`]({file}#{anchor(name)}) | {_cell(about)} |\n")
    out.append("\n## Other names\n\n| Name | What it is |\n|---|---|\n")
    for name in INDEX_ONLY:
        out.append(f"| `{name}` | {_cell(NOTES[name])} |\n")
    return "".join(out)


def pages(
    front: Callable[[str, str, str], str], fields: Callable[[Any], list[str]]
) -> dict[str, Callable[[], str]]:
    """Each page's file under docs/reference, and what writes it."""
    grouped = [name for _, _, _, names in GROUPS for name in names] + INDEX_ONLY
    public = list(_boorulab().__all__)
    for name in public:
        if grouped.count(name) != 1:
            _problem(f"{name} is public: give it one place in docs_python.py's GROUPS")
    for name in grouped:
        if name not in public:
            _problem(f"{name} has a place in GROUPS, and boorulab.__all__ does not name it")
    made: dict[str, Callable[[], str]] = {"python/index.md": lambda: index_page(front)}
    for index, (file, _, _, _) in enumerate(groups()):
        made[f"python/{file}"] = functools.partial(group_page, index, front, fields)
    return made


def problems() -> list[str]:
    """What stops the pages being complete, known once every page has been written."""
    known = set(places()) | ELSEWHERE
    modules = [m for k, m in sys.modules.items() if k.split(".")[0] == "boorulab" and m]
    for word, where in _USED.items():
        if word in known or not word[:1].isupper():
            continue
        if any(
            inspect.isclass(vars(m).get(word)) and vars(m)[word].__module__ == m.__name__
            for m in modules
        ):
            _problem(
                f"{where} names {word}, which has no entry: add it to MORE, or to ELSEWHERE "
                "with where it is described"
            )
    return list(_PROBLEMS)
