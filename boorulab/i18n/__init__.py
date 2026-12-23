"""Languages: what BooruLab says, in yours.

A language is a JSON file named by its code -- ``ja.json``, ``zh-Hans.json`` -- whose keys
are the English texts and whose values are their translations::

    {"@meta": {"name": "日本語", "english": "Japanese"},
     "Save posts…": "投稿を保存…",
     "{n} posts": {"other": "{n} 件の投稿"},
     "[layout] Save": "保存"}

* An empty value, or a text the file lacks, shows in English.
* ``{name}`` is a placeholder, kept as it is; a translation may leave out Python's
  ``!r`` and quote it its own way.
* A value may be an object by plural category (CLDR: ``one``, ``few``, ``many``,
  ``other``), chosen by the ``n`` the text is given.
* ``[context] text`` tells apart two meanings of one English text; the context is never
  shown.
* Keys starting with ``@`` are about the file: ``@meta`` (``name``, ``english``, ``dir``,
  ``machine`` -- translated by a program, not yet read by a person) and ``@glossary``.

Files are read from :data:`BUILT_IN`, then the ``locales`` folder of every extension
loaded, then the user's ``<config>/locales``: a later file wins text by text, so a user
corrects one translation, or adds a language, by dropping a file there. Nothing here
runs a file's content; a file that cannot be read is reported and skipped.

The library speaks English. A text meant to be translated is made with :func:`msg`,
which is a ``str`` -- the English -- remembering its template and values, so the
service translates it at its boundary into the language of the request
(:func:`using`, :func:`translate`). Labels and help registered in the library are
plain strings, translated as keys. ``boorulab locale`` makes, checks and lists
language files (:mod:`boorulab.i18n.tools`).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import string
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..text_input import ENCODING

__all__ = [
    "BUILT_IN",
    "ENGLISH",
    "PSEUDO",
    "Catalog",
    "Message",
    "catalog",
    "current",
    "display",
    "extension_keys",
    "folders",
    "languages",
    "localize",
    "msg",
    "msgn",
    "plural_category",
    "pseudo",
    "request_language",
    "resolve",
    "set_user_folder",
    "add_folder",
    "remove_folder",
    "template_keys",
    "translate",
    "using",
]

log = logging.getLogger(__name__)

#: The language files that come with BooruLab, and its template of every text.
BUILT_IN = Path(__file__).resolve().parents[1] / "locales"
ENGLISH = "en"
#: A made-up language for finding texts left untranslated: each one shows as
#: ⟦Ŝåvé…⟧, longer than English; never listed among the languages.
PSEUDO = "qps"

_CODE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_CONTEXT = re.compile(r"^\[[^\]\n]{1,40}\] ")
_language: contextvars.ContextVar[str] = contextvars.ContextVar(
    "boorulab_language", default=ENGLISH
)


# ------------------------------------------------------------------------ messages


def display(key: str) -> str:
    """A key as English shows it: without its ``[context]``."""
    return _CONTEXT.sub("", key, count=1)


class _Values(dict):
    """Format values that leave a placeholder as it is when a translation names one
    the text was not given, rather than failing."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _format(text: str, params: Mapping[str, Any]) -> str:
    if not params:
        return text
    try:
        return string.Formatter().vformat(text, (), _Values(params))
    except (ValueError, IndexError, AttributeError, TypeError) as exc:
        log.warning("cannot fill %r: %s", text, exc)
        return text


class Message(str):
    """A text to translate: the English (it is that ``str``), with the ``template`` it was
    made from -- the key -- its ``params``, and for a plural its English ``one``."""

    template: str
    params: dict[str, Any]
    one: str | None

    def __new__(
        cls, template: str, params: Mapping[str, Any] | None = None, one: str | None = None
    ) -> Message:
        params = dict(params or {})
        chosen = (
            one
            if one is not None and plural_category(ENGLISH, params.get("n")) == "one"
            else template
        )
        self = super().__new__(cls, _format(display(chosen), params))
        self.template, self.params, self.one = template, params, one
        return self

    def __reduce__(self) -> tuple:
        return (Message, (self.template, self.params, self.one))


def msg(template: str, /, **params: Any) -> Message:
    """A text the app shows in the user's language: ``msg("no folder at {path}",
    path=p)``. It is the English text; :func:`translate` renders it in another."""
    return Message(template, params)


def msgn(one: str, other: str, n: int, /, **params: Any) -> Message:
    """A text with a count: ``msgn("{n} post", "{n} posts", n)``; ``other`` is its key."""
    return Message(other, {"n": n, **params}, one)


# ------------------------------------------------------------------------ plurals

_NONE = {"ja", "zh", "ko", "th", "vi", "id", "ms", "lo", "my", "km"}
_SLAVIC = {"ru", "uk", "be", "sr", "hr", "bs"}
#: The plural categories each kind of language uses: what a checker asks a file for.
PLURAL_FORMS = {
    "none": ("other",),
    "slavic": ("one", "few", "many", "other"),
    "polish": ("one", "few", "many", "other"),
    "french": ("one", "many", "other"),
    "english": ("one", "other"),
}


def plural_family(lang: str) -> str:
    base = lang.split("-")[0].lower()
    if base in _NONE:
        return "none"
    if base in _SLAVIC:
        return "slavic"
    if base == "pl":
        return "polish"
    if base == "fr":
        return "french"
    return "english"


def plural_category(lang: str, n: Any) -> str:
    """The CLDR plural category of ``n`` in ``lang``: one, few, many or other. Rules
    for the languages' families; an unlisted language follows English."""
    if not isinstance(n, int) or isinstance(n, bool):
        return "other"
    family = plural_family(lang)
    n = abs(n)
    if family == "none":
        return "other"
    if family in ("slavic", "polish"):
        if n % 10 == 1 and n % 100 != 11:
            return "one" if family == "slavic" or n == 1 else "many"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return "few"
        return "many"
    if family == "french":
        return "one" if n in (0, 1) else "many" if n and n % 1_000_000 == 0 else "other"
    return "one" if n == 1 else "other"


# ------------------------------------------------------------------------ catalogs

_folders: list[Path] = []
_user: list[Path] = []
_lock = threading.Lock()
_cache: dict[str, tuple[tuple, Catalog]] = {}


def folders() -> list[Path]:
    """Where language files are read, first to last: built in, extensions', yours."""
    return [BUILT_IN, *_folders, *_user]


def add_folder(path: str | Path) -> None:
    """An extension's ``locales`` folder, read while it is loaded."""
    with _lock:
        if Path(path) not in _folders:
            _folders.append(Path(path))


def remove_folder(path: str | Path) -> None:
    with _lock:
        if Path(path) in _folders:
            _folders.remove(Path(path))


def set_user_folder(path: str | Path | None) -> None:
    """The user's own ``locales`` folder (the app's config folder has one)."""
    with _lock:
        _user[:] = [Path(path)] if path else []


@dataclass
class Catalog:
    """One language's texts, from every file of it: ``strings`` by key, translated ones
    only; ``meta`` from ``@meta``; the files read and any that could not be."""

    lang: str
    strings: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _read(path: Path) -> dict[str, Any]:
    # A translator's editor may have saved the file with a byte-order mark.
    data = json.loads(path.read_text(encoding=ENCODING))
    if not isinstance(data, dict):
        raise ValueError("a language file holds one JSON object")
    return data


def _usable(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value)
    return (
        isinstance(value, dict)
        and bool(value)
        and all(isinstance(k, str) and isinstance(v, str) and v for k, v in value.items())
    )


def _files(lang: str) -> list[Path]:
    return [folder / f"{lang}.json" for folder in folders() if (folder / f"{lang}.json").is_file()]


def catalog(lang: str) -> Catalog:
    """Every file of ``lang`` merged, later ones winning; read again when one changes."""
    paths = _files(lang) if _CODE.match(lang or "") else []
    stamp = tuple((str(p), p.stat().st_mtime_ns) for p in paths)
    with _lock:  # read from the server's threads and job threads at once
        held = _cache.get(lang)
    if held and held[0] == stamp:
        return held[1]
    out = Catalog(lang)
    for path in paths:
        try:
            data = _read(path)
        except (OSError, ValueError) as exc:
            out.problems.append(f"{path}: {exc}")
            log.warning("language file %s cannot be read: %s", path, exc)
            continue
        out.files.append(str(path))
        meta = data.get("@meta")
        if isinstance(meta, dict):
            out.meta.update(meta)
        for key, value in data.items():
            if not key.startswith("@") and _usable(value):
                out.strings[key] = value
    with _lock:
        _cache[lang] = (stamp, out)
    return out


def template_keys() -> dict[str, dict[str, Any]]:
    """Every text BooruLab can show, by key (``boorulab locale update`` writes them)."""
    try:
        data = _read(BUILT_IN / "template.json")
    except (OSError, ValueError) as error:  # a damaged install: every text falls back
        log.warning("the translation template could not be read: %s", error)
        return {}
    return {k: v for k, v in data.items() if not k.startswith("@")}


def extension_keys(lang: str) -> set[str]:
    """Every text of the extensions loaded, by key: their templates', and their own files'
    of ``lang``. A language's merged files hold these beside BooruLab's own."""
    keys: set[str] = set()
    for path in [folder / f"{name}.json" for folder in _folders for name in ("template", lang)]:
        if not path.is_file():
            continue
        try:
            keys.update(k for k in _read(path) if not k.startswith("@"))
        except (OSError, ValueError) as exc:
            log.warning("language file %s cannot be read: %s", path, exc)
    return keys


def languages() -> list[dict[str, Any]]:
    """Every language there is a file of, English first: its code, names, direction,
    whether a program translated it, and how much of the template it covers."""
    codes = {
        p.stem
        for folder in folders()
        if folder.is_dir()
        for p in folder.glob("*.json")
        if p.stem != "template" and _CODE.match(p.stem)
    }
    keys = template_keys()
    out = [
        {
            "code": ENGLISH,
            "name": "English",
            "english": "English",
            "dir": "ltr",
            "machine": False,
            "coverage": 1.0,
            "files": [],
        }
    ]
    for code in sorted(codes - {ENGLISH}):
        cat = catalog(code)
        done = sum(1 for k in keys if k in cat.strings)
        out.append(
            {
                "code": code,
                "name": cat.meta.get("name") or code,
                "english": cat.meta.get("english") or code,
                "dir": "rtl" if cat.meta.get("dir") == "rtl" else "ltr",
                "machine": bool(cat.meta.get("machine")),
                "coverage": round(done / len(keys), 4) if keys else 0.0,
                "files": cat.files,
                "problems": cat.problems,
            }
        )
    return out


def resolve(setting: str | None, accept: list[str] | tuple[str, ...] = ()) -> str:
    """The language to use: the one chosen, or with "system" (or none) the first of the
    browser's ``accept`` there is a file of -- ``ja-JP`` is ``ja``; ``zh-CN`` and
    ``zh-SG`` are ``zh-Hans``, ``zh-TW`` and ``zh-HK`` ``zh-Hant`` -- else English."""
    have = {lang["code"].lower(): lang["code"] for lang in languages()}
    if setting == PSEUDO:
        return PSEUDO
    if setting and setting != "system":
        return have.get(setting.lower(), ENGLISH)
    for wanted in accept:
        tag = str(wanted).split(";")[0].strip().lower()
        if not tag:
            continue
        candidates = [tag]
        if tag.startswith("zh"):
            candidates.insert(
                0, "zh-hant" if any(x in tag for x in ("hant", "-tw", "-hk", "-mo")) else "zh-hans"
            )
        candidates.append(tag.split("-")[0])
        for code in candidates:
            if code in have:
                return have[code]
    return ENGLISH


def request_language(chosen: str | None, accept_header: str = "") -> str:
    """The language a request asks for: ``chosen`` (the app sends what it resolved) if
    there is a file of it, else the first of the ``Accept-Language`` header's."""
    if chosen == PSEUDO or chosen == ENGLISH:
        return chosen
    if chosen and _CODE.match(chosen) and catalog(chosen).files:
        return chosen
    accept = [part.strip() for part in accept_header.split(",") if part.strip()]
    return resolve(None, accept) if accept else ENGLISH


# ------------------------------------------------------------------------ translating


def current() -> str:
    """The language of what is being done now (:func:`using`); English by default."""
    return _language.get()


@contextlib.contextmanager
def using(lang: str | None) -> Iterator[str]:
    """Translate into ``lang`` for the duration -- a request, a job."""
    token = _language.set(lang or ENGLISH)
    try:
        yield _language.get()
    finally:
        _language.reset(token)


_PSEUDO_MAP = str.maketrans("aceinosuyzACEINOSUYZ", "åçéîñöšûýžÅÇÉÎÑÖŠÛÝŽ")
_PLACEHOLDER = re.compile(r"\{[^{}]*\}")


def pseudo(text: str) -> str:
    """``text`` in the made-up language: accented, a third longer, in ⟦⟧, its
    placeholders left as they are."""
    parts = _PLACEHOLDER.split(text)
    holes = _PLACEHOLDER.findall(text)
    out = "".join(
        p.translate(_PSEUDO_MAP) + (holes[i] if i < len(holes) else "") for i, p in enumerate(parts)
    )
    return f"⟦{out}{'·' * (len(text) // 3)}⟧"


def translate(text: Any, lang: str | None = None) -> Any:
    """``text`` in ``lang`` (by default :func:`current`): a :class:`Message` from its
    template, a plain string as a key; anything else, or a text not translated, as it
    was. Never fails: a broken translation shows the English."""
    if not isinstance(text, str) or not text:
        return text
    lang = lang or current()
    if lang == ENGLISH:
        return str(text)
    message = text if isinstance(text, Message) else None
    key = message.template if message is not None else text
    if lang == PSEUDO and key.startswith("⟦"):
        return str(text)  # marked already
    if lang == PSEUDO:
        value: Any = pseudo(
            display(key)
            if message is None or message.one is None
            else display(
                message.one if plural_category(ENGLISH, message.params.get("n")) == "one" else key
            )
        )
    else:
        value = catalog(lang).strings.get(key)
        if value is None:
            return str(text)
    if isinstance(value, dict):
        n = message.params.get("n") if message is not None else None
        value = (
            value.get(plural_category(lang, n)) or value.get("other") or next(iter(value.values()))
        )
    if message is None:
        return value
    return _format(value, {k: _inner(v, lang) for k, v in message.params.items()})


def _inner(value: Any, lang: str) -> Any:
    """A message's value in the same language: another message, or an error made of
    one ("cannot read {path}: {error}")."""
    if isinstance(value, Message):
        return translate(value, lang)
    if (
        isinstance(value, BaseException)
        and len(value.args) == 1
        and isinstance(value.args[0], Message)
    ):
        return translate(value.args[0], lang)
    return value


#: The fields of an answer that hold words for a person, translated at the boundary;
#: ``x-empty`` is what a settings schema says an optional setting left empty means.
TEXT_FIELDS = frozenset(
    {"label", "help", "description", "title", "message", "group_label", "unit", "x-empty"}
)
#: A settings schema's words for its choices -- ``{"x-choice-labels": {value: words}}``,
#: through pydantic's ``json_schema_extra`` -- which a form shows in place of the value.
CHOICE_LABELS = "x-choice-labels"


def localize(value: Any, lang: str | None = None, fields: frozenset[str] = TEXT_FIELDS) -> Any:
    """An answer with its words translated: every :class:`Message` anywhere, and plain
    strings under ``fields`` as keys. Returns new containers; leaves the rest alone."""
    lang = lang or current()
    if lang == ENGLISH:
        return value
    if isinstance(value, Message):
        return translate(value, lang)
    if isinstance(value, dict):
        return {
            k: (
                translate(v, lang)
                if k in fields and isinstance(v, str)
                else {c: translate(w, lang) for c, w in v.items()}
                if k == CHOICE_LABELS and fields and isinstance(v, dict)
                else localize(v, lang, fields)
            )
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [localize(v, lang, fields) for v in value]
    return value
