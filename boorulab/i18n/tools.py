"""Making, checking and listing language files: what ``boorulab locale`` runs.

:func:`collect` finds every text BooruLab can show, with where it comes from: the app's
``t("…")`` and ``tn("…", "…", n)`` calls, the library's ``msg("…")`` and ``msgn(…)``,
and the labels and help of what is registered (:func:`registry_texts`). The template
(``locales/template.json``) is their keys; :func:`check` measures a language file
against it, and :func:`new_file` starts one.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Container, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import BUILT_IN, CHOICE_LABELS, PLURAL_FORMS, _CODE, plural_family, template_keys

__all__ = [
    "Problem",
    "Text",
    "check",
    "collect",
    "new_file",
    "registry_texts",
    "template",
    "write_template",
]

PACKAGE = BUILT_IN.parent
#: The app's scripts, where its texts are written.
SCRIPTS = PACKAGE / "gui" / "static" / "js"

_JS_STRING = r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\$]|\\.)*`'
#: A text in the app: literals, joined with + across lines if long, as the first
#: arguments of t(), tn() or N_() (which marks a text kept in a constant, translated
#: where it is shown).
_JS_TEXT = rf"(?:{_JS_STRING})(?:\s*\+\s*(?:{_JS_STRING}))*"
_JS_CALL = re.compile(
    rf"(?<![\w.$])(?:app\.|a\.)?(tn|t|N_)\(\s*({_JS_TEXT})(?:\s*,\s*({_JS_TEXT}))?"
)
_JS_PIECE = re.compile(_JS_STRING)
_PLACEHOLDER = re.compile(r"\{(\w+)(?:![rsa])?(?::[^{}]*)?\}")
#: A command's option, such as --site, which a translation copies as it is.
_OPTION = re.compile(r"(?<![\w-])--[a-z][\w-]*")


@dataclass
class Text:
    """One text BooruLab can show: its key, and each place it is written."""

    key: str
    plural: bool = False
    one: str | None = None
    places: list[dict[str, Any]] = field(default_factory=list)

    @property
    def placeholders(self) -> list[str]:
        return sorted(
            set(_PLACEHOLDER.findall(self.key)) | set(_PLACEHOLDER.findall(self.one or ""))
        )


def _js_literal(token: str) -> str:
    body = token[1:-1]
    if token[0] == "'":
        body = body.replace('\\"', '"').replace('"', '\\"').replace("\\'", "'")
    elif token[0] == "`":
        body = body.replace('"', '\\"').replace("\\`", "`").replace("\n", "\\n")
    return json.loads(f'"{body}"')


def _js_text(joined: str) -> str:
    """The text of literals joined with +."""
    return "".join(_js_literal(piece) for piece in _JS_PIECE.findall(joined))


def _where(path: Path, base: Path) -> str:
    """A file's place for a translator: under BooruLab, or under an extension's folder."""
    return path.relative_to(base).as_posix()


def _js_texts(root: Path, base: Path = PACKAGE) -> Iterator[tuple[str, str | None, dict[str, Any]]]:
    for path in sorted(root.rglob("*.js")):
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        for match in _JS_CALL.finditer(source):
            kind, first, second = match.groups()
            number = source.count("\n", 0, match.start()) + 1
            place = {
                "source": _where(path, base) + f":{number}",
                "code": lines[number - 1].strip()[:160],
            }
            if kind == "tn" and second:
                yield _js_text(second), _js_text(first), place
            elif kind in ("t", "N_"):
                yield _js_text(first), None, place


def _py_texts(root: Path, base: Path = PACKAGE) -> Iterator[tuple[str, str | None, dict[str, Any]]]:
    for path in sorted(root.rglob("*.py")):
        if "i18n" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        if "msg" not in source:
            continue
        lines = source.splitlines()
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else ""
            )
            args = [
                a.value
                for a in node.args[:2]
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
            ]
            place = {
                "source": _where(path, base) + f":{node.lineno}",
                "code": lines[node.lineno - 1].strip()[:160],
            }
            if name == "msg" and args:
                yield args[0], None, place
            elif name == "msgn" and len(args) == 2:
                yield args[1], args[0], place


#: The keys of an answer that hold words for a person (see the operations' ``words``).
_WORDS = frozenset(
    {
        "label",
        "help",
        "description",
        "title",
        "group_label",
        "unit",
        "bulk_note",
        "key_help",
        "login_label",
        "where",
    }
)


def _walk(
    value: Any, where: str, keys: frozenset[str] = _WORDS
) -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(value, Mapping):
        # A JSON Schema object's title is its class's name (TagFileOptions), which no one
        # sees; its fields' titles are what a form shows.
        model = "properties" in value
        for k, v in value.items():
            if model and k == "title":
                continue
            if k in keys and isinstance(v, str) and re.search(r"[A-Za-z]{2}", v):
                yield v, {"source": where, "code": f"{k}: {v[:120]}"}
            elif k == CHOICE_LABELS and isinstance(v, Mapping):
                # A choice's words, beside the value a form sends.
                for choice, label in v.items():
                    yield label, {"source": where, "code": f"{choice}: {label[:120]}"}
            else:
                yield from _walk(v, where, keys)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _walk(v, where, keys)


def registry_texts() -> Iterator[tuple[str, dict[str, Any]]]:
    """The labels and help of what BooruLab registers, as the app is shown them: the
    filters, metatags, shaping steps, attributes, template filters, tag steps, save
    steps, file handlers, suggestion sources and option forms of the catalogue; the
    sites' own texts; the operations', collection templates' and prompt syntaxes'
    help; the built-in themes' names. Read from the registries, so what this process
    has registered is what is found -- run without extensions for BooruLab's own."""
    from .. import syntax
    from ..attributes import attribute_rows
    from ..file_handlers import handler_rows
    from ..operations import OPERATIONS
    from ..options import DownloadOptions, ImagePolicy, ReportOptions, TagFileOptions
    from ..profile_templates import PROFILE_TEMPLATES
    from ..prompts import SYNTAXES
    from ..registry import POOL, POST, REGISTRY, schema_rows
    from ..runner import describe_stages
    from ..service.ops.query import FILTER_GROUPS
    from ..service.sources import _site_row
    from ..service.themes import _STATIC, _theme_label
    from ..shaping import GROUPINGS, SHAPERS
    from ..sites import SITES
    from ..suggest import suggester_rows
    from ..tagfiles import tag_op_rows
    from ..template import filter_rows

    yield from _walk(schema_rows(POST), "registry: filters")
    yield from _walk(
        [{"label": s.field.label, "help": s.field.help} for s in REGISTRY.for_entity(POOL)],
        "registry: pool filters",
    )
    yield from _walk(
        [{"label": label} for _, label, _ in FILTER_GROUPS] + [{"label": "Other"}],
        "registry: filter groups",
    )
    yield from _walk(syntax.catalog(), "registry: metatags")
    yield from _walk(
        [
            {
                "label": s.label,
                "help": s.help,
                "fields": [{"label": f.label, "help": f.help} for f in s.fields.values()],
            }
            for s in SHAPERS
        ],
        "registry: shaping steps",
    )
    yield from _walk([{"label": g.label} for g in GROUPINGS], "registry: groupings")
    from ..prefer import prefer_rows

    yield from _walk(
        [{"label": r["label"], "help": r["help"]} for r in prefer_rows()],
        "registry: copy preferences",
    )
    from ..combine import combine_rows

    yield from _walk(
        [{"label": r["label"], "help": r["help"]} for r in combine_rows()],
        "registry: combine rules",
    )
    for site in SITES:
        yield from _walk(attribute_rows("post", site=site), "registry: attributes")
        yield from _walk(_site_row(site), f"site profile: {site.name}", _WORDS - {"title", "where"})
    yield from _walk(filter_rows(), "registry: template filters")
    yield from _walk(tag_op_rows(), "registry: tag steps")
    # A step's name and help, and its settings' form (titles and help), as the Save dialog shows them.
    yield from _walk(describe_stages(), "registry: save steps")
    yield from _walk(handler_rows(), "registry: file handlers")
    yield from _walk(suggester_rows(), "registry: suggestion sources")
    for model in (TagFileOptions, ImagePolicy, ReportOptions, DownloadOptions):
        yield from _walk(
            model.model_json_schema(),
            f"option form: {model.__name__}",
            frozenset({"title", "description"}),
        )
    yield from _walk([{"help": op.help} for op in OPERATIONS], "registry: operations")
    # Points extensions opened for each other: their entries' labels and help.
    from ..contribution_points import point_rows

    yield from _walk(point_rows(), "registry: points for other extensions")
    yield from _walk(
        [{"help": getattr(t, "help", "")} for t in PROFILE_TEMPLATES],
        "registry: collection templates",
    )
    yield from _walk(
        [{"help": getattr(s, "help", "")} for s in SYNTAXES], "registry: prompt syntaxes"
    )
    yield from _walk(
        [{"label": _theme_label(p)} for p in sorted((_STATIC / "themes").glob("*.css"))]
        + [{"label": "System"}],
        "built-in themes",
    )


def collect(
    js_root: Path = SCRIPTS, py_root: Path = PACKAGE, registries: bool = True
) -> dict[str, Text]:
    """Every text, by key, in a stable order."""
    found: dict[str, Text] = {}
    sources = [*_js_texts(js_root), *_py_texts(py_root)]
    for key, one, place in sources:
        text = found.setdefault(key, Text(key))
        if one is not None:
            text.plural, text.one = True, one
        text.places.append(place)
    if registries:
        for key, place in registry_texts():
            found.setdefault(key, Text(key)).places.append(place)
    return dict(sorted(found.items()))


def template(
    texts: Mapping[str, Text],
    about: str = "Every text BooruLab can show, in English: the "
    "keys of a language file. Made by `boorulab locale update`; not edited by hand.",
) -> dict[str, Any]:
    """The template's content: each key, marked when it is a plural."""
    out: dict[str, Any] = {"@about": about}
    for key, text in texts.items():
        out[key] = {"plural": True, "one": text.one} if text.plural else {}
    return out


def fresh_texts() -> dict[str, Text]:
    """:func:`collect` in a new Python process: BooruLab's own texts, without the
    extensions, site profiles or test registrations this one may hold."""
    import subprocess
    import sys

    code = (
        "import json, sys; from boorulab.i18n import tools; sys.stdout.write(json.dumps("
        "{k: {'plural': t.plural, 'one': t.one, 'places': t.places} for k, t in tools.collect().items()}))"
    )
    done = subprocess.run(  # noqa: S603 -- this Python, running BooruLab's own code
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=600,
    )
    return {
        k: Text(k, v["plural"], v["one"], v["places"]) for k, v in json.loads(done.stdout).items()
    }


def extension_texts(folder: Path) -> dict[str, Text]:
    """The texts an extension shows, by key: its own ``msg()``, ``t()`` and ``tn()``
    texts, and the labels and help of what it registers -- found by loading it in a new
    Python process, alone, and keeping what BooruLab itself does not have, registered
    or written: its own texts BooruLab translates already."""
    import subprocess
    import sys

    folder = Path(folder).resolve()
    code = (
        "import json, sys; from pathlib import Path; from boorulab.i18n import tools; "
        "from boorulab import extensions as e; "
        "before = {k for k, _ in tools.registry_texts()}; "
        "m = e._file_importer(Path(sys.argv[1]))(); "
        "callable(getattr(m, 'setup', None)) and m.setup(); "
        "found = {}; "
        "[found.setdefault(k, {'plural': False, 'one': None, 'places': []})['places'].append(p) "
        " for k, p in tools.registry_texts() if k not in before]; "
        "manifest = getattr(m, 'BOORULAB_EXTENSION', None) or {}; "
        "[found.setdefault(manifest[k], {'plural': False, 'one': None, 'places': []})['places']"
        ".append({'source': 'BOORULAB_EXTENSION', 'code': k + ': ' + manifest[k][:120]}) "
        " for k in ('name', 'description') if isinstance(manifest.get(k), str) and manifest[k]]; "
        "sys.stdout.write(json.dumps(found))"
    )
    done = subprocess.run(  # noqa: S603 -- this Python, running BooruLab's own code
        [sys.executable, "-c", code, str(folder)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=600,
    )
    texts: dict[str, Text] = {}
    for key, one, place in [*_py_texts(folder, folder.parent), *_js_texts(folder, folder.parent)]:
        text = texts.setdefault(key, Text(key))
        if one is not None:
            text.plural, text.one = True, one
        text.places.append(place)
    for key, row in json.loads(done.stdout).items():
        texts.setdefault(key, Text(key)).places.extend(row["places"])
    # BooruLab's own texts ("Saved", "Loading…") come translated with it.
    own = template_keys()
    return {key: text for key, text in texts.items() if key not in own}


def write_extension_template(folder: Path) -> int:
    """Write ``<folder>/locales/template.json``, the keys of the extension's language
    files; the number of texts."""
    data = template(
        extension_texts(folder),
        about="Every text this extension shows, in "
        "English: the keys of its language files. Made by `boorulab locale update "
        "--extension`; not edited by hand.",
    )
    path = Path(folder) / "locales" / "template.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    return len(data) - 1


def write_template(path: Path = BUILT_IN / "template.json") -> int:
    """Write the template of BooruLab's own texts; the number written."""
    data = template(fresh_texts())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return len(data) - 1


@dataclass
class Problem:
    """Something wrong with a language file: ``kind`` is missing, stale, placeholders,
    options, plural or invalid."""

    kind: str
    key: str
    detail: str = ""


def check(
    lang: str,
    data: Mapping[str, Any],
    keys: Mapping[str, Mapping[str, Any]],
    others: Container[str] = (),
) -> list[Problem]:
    """What ``data``, a file of ``lang``, lacks or gets wrong against the template ``keys``.
    A text among ``others``, an extension's, is not stale for being outside it."""
    problems: list[Problem] = []
    if not _CODE.match(lang):
        problems.append(Problem("invalid", "@meta", f"{lang!r} is not a language code"))
    forms = PLURAL_FORMS[plural_family(lang)]
    for key, about in keys.items():
        value = data.get(key)
        if value in (None, "", {}):
            problems.append(Problem("missing", key))
            continue
        if isinstance(value, dict):
            bad = [k for k, v in value.items() if k not in forms or not isinstance(v, str)]
            if bad:
                problems.append(
                    Problem("invalid", key, f"plural forms {bad}; {lang} uses " + ", ".join(forms))
                )
            lacking = [f for f in forms if f not in value]
            if about.get("plural") and lacking:
                problems.append(Problem("plural", key, "lacks " + ", ".join(lacking)))
            values = [v for v in value.values() if isinstance(v, str)]
        elif isinstance(value, str):
            if about.get("plural") and len(forms) > 1:
                problems.append(
                    Problem("plural", key, "is one text; " + lang + " needs " + ", ".join(forms))
                )
            values = [value]
        else:
            problems.append(Problem("invalid", key, "neither a text nor plural forms"))
            continue
        want = set(_PLACEHOLDER.findall(key)) | set(_PLACEHOLDER.findall(about.get("one") or ""))
        for v in values:
            have = set(_PLACEHOLDER.findall(v))
            if have - want:
                problems.append(
                    Problem(
                        "placeholders",
                        key,
                        "unknown " + ", ".join(sorted(f"{{{h}}}" for h in have - want)),
                    )
                )
            # A plural's "one" may say the number in words; every other text keeps its own.
            lost = want - have - ({"n"} if about.get("plural") else set())
            if lost:
                problems.append(
                    Problem(
                        "placeholders", key, "drops " + ", ".join(sorted(f"{{{h}}}" for h in lost))
                    )
                )
            # A command option is typed as written: a dash in its place breaks the command.
            options = sorted(set(_OPTION.findall(key)) - set(_OPTION.findall(v)))
            if options:
                problems.append(Problem("options", key, "drops " + ", ".join(options)))
    for key in data:
        if not key.startswith("@") and key not in keys and key not in others:
            problems.append(
                Problem(
                    "stale",
                    key,
                    "not in the template: its English changed or it is no longer shown",
                )
            )
    return problems


def new_file(
    lang: str, keys: Iterable[str], *, name: str = "", english: str = ""
) -> dict[str, Any]:
    """A language file to fill in: ``@meta`` and every key, empty."""
    return {
        "@meta": {"name": name or lang, "english": english or lang, "dir": "ltr", "machine": False},
        **{key: "" for key in keys},
    }
