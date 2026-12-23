"""Texts in the app's scripts that do not go through ``t()``: what a test keeps at none.

A small JavaScript reader finds every string and template literal outside comments and
regular expressions; one that reads as words for a person -- a space between letters,
or a capitalised word that is not a key or header name -- and is not an argument of
``t()``, ``tn()`` or ``N_()`` is reported. Code that only looks like words (a CSS
selector with a space, say) says so with ``// i18n: code`` on its line.
"""

from __future__ import annotations

import re
from typing import Any, cast
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Literal", "literals", "untranslated", "untranslated_py"]

_IGNORE = "i18n: code"
#: Words that are names in code, not texts: keys, headers, methods.
_NAMES = frozenset(
    """Escape Enter Tab Space Backspace Delete Insert Home End PageUp PageDown
ArrowUp ArrowDown ArrowLeft ArrowRight ContextMenu Shift Control Alt Meta AltGraph OS Ctrl
POST GET PUT DELETE Content-Type X-BooruLab-Token X-BooruLab-Channel X-BooruLab-Priority
X-BooruLab-Lang Superseded NotFound ApiError BooruLab""".split()
) | {f"F{i}" for i in range(1, 13)}
_WORD = re.compile(r"[A-Za-z]{2,}")
_REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^") | {""}
_CALL = re.compile(r"(?<![\w.$])(?:app\.|a\.)?(?:tn|t|N_)\(\s*$")


@dataclass
class Literal:
    """A string in a script: where it is, its quote, and the text outside ``${…}``."""

    start: int
    end: int
    quote: str
    text: str
    #: A template's text between its ``${…}``, in order.
    pieces: tuple[str, ...] = ()


def literals(source: str) -> list[Literal]:  # noqa: C901 -- one branch per kind of source text the scanner reads
    """Every string and template literal outside comments and regular expressions."""
    out: list[Literal] = []
    i, n = 0, len(source)
    last = ""  # the last significant character, to tell a regex from a division
    while i < n:
        c = source[i]
        if c == "/" and source.startswith("//", i):
            i = source.find("\n", i)
            i = n if i < 0 else i
            continue
        if c == "/" and source.startswith("/*", i):
            j = source.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "/" and (
            last in _REGEX_BEFORE
            or re.search(r"\b(return|typeof|case|of|in)\s*$", source[max(0, i - 10) : i])
        ):
            j, klass = i + 1, False
            while j < n and source[j] != "\n":
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == "[":
                    klass = True
                elif source[j] == "]":
                    klass = False
                elif source[j] == "/" and not klass:
                    break
                j += 1
            i, last = j + 1, "x"
            continue
        if c in "\"'":
            j = i + 1
            while j < n and source[j] != c and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            out.append(Literal(i, j + 1, c, source[i + 1 : j]))
            i, last = j + 1, "x"
            continue
        if c == "`":
            j, depth, parts, piece = i + 1, 0, [], []
            while j < n:
                ch = source[j]
                if ch == "\\":
                    piece.append(source[j : j + 2])
                    j += 2
                    continue
                if depth == 0 and ch == "`":
                    break
                if source.startswith("${", j) and depth == 0:
                    depth, j = 1, j + 2
                    parts.append("".join(piece))
                    piece = []
                    continue
                if depth:
                    if ch in "\"'":  # a string in ${…} is a literal of its own
                        k = j + 1
                        while k < n and source[k] != ch and source[k] != "\n":
                            k += 2 if source[k] == "\\" else 1
                        out.append(Literal(j, k + 1, ch, source[j + 1 : k]))
                        j = k + 1
                        continue
                    depth += ch == "{"
                    depth -= ch == "}"
                    if ch == "`":  # a template inside: skip it whole
                        k = source.find("`", j + 1)
                        j = n if k < 0 else k + 1
                        continue
                    j += 1
                    continue
                piece.append(ch)
                j += 1
            parts.append("".join(piece))
            out.append(Literal(i, j + 1, "`", " ".join(parts), tuple(parts)))
            i, last = j + 1, "x"
            continue
        if not c.isspace():
            last = c if not (c.isalnum() or c in "_$") else "x"
        i += 1
    return out


#: Values in code that read as words: attribute values.
_CODE_VALUES = frozenset({"noopener noreferrer"})


def _is_words(text: str) -> bool:
    if not _WORD.search(text):
        return False
    stripped = text.strip()
    if stripped in _CODE_VALUES:
        return False
    if " " in stripped and re.search(r"[A-Za-z]{2,}", stripped):
        return not re.fullmatch(r"[a-z][\w-]*(\.[\w-]+)*( [.#\[][\w\-=\"\[\]]+)+", stripped)
    return bool(re.fullmatch(r"[A-Z][a-z]+[A-Za-z]*[.…:!?]?", stripped)) and stripped not in _NAMES


def untranslated_py(root: Path) -> list[tuple[str, int, str]]:
    """``(file, line, kind)`` for each error the library makes with words that do not go
    through ``msg()``: a string, an f-string or a join as an error's message (or a
    ServiceError's ``message``), or ``str(exc)`` -- or the caught error in an f-string raised again -- which flattens one that did. ``UsageError`` -- a programmer's mistake -- is exempt,
    as is a line marked ``# i18n: code``."""
    import ast

    from .. import errors

    names = {
        n
        for n, c in vars(errors).items()
        if isinstance(c, type)
        and issubclass(c, errors.BooruLabError)
        and c is not errors.UsageError
    }
    names.add("ServiceError")
    out = []
    for path in sorted(root.rglob("*.py")):
        if "i18n" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            f = node.func
            if (
                f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            ) not in names:
                continue
            arg: ast.expr | None = node.args[0]
            if isinstance(arg, ast.Dict):
                arg = next(
                    (
                        v
                        for k, v in zip(arg.keys, arg.values, strict=True)
                        if isinstance(k, ast.Constant) and k.value == "message"
                    ),
                    None,
                )
            if arg is None or "i18n: code" in lines[arg.lineno - 1]:
                continue
            # str(exc) as a new error's message flattens a msg() it was made with.
            flattened = (
                isinstance(arg, ast.Call)
                and isinstance(arg.func, ast.Name)
                and arg.func.id == "str"
            )
            wordy = (
                flattened
                or (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and _WORD.search(arg.value)
                )
                or isinstance(arg, (ast.JoinedStr, ast.BinOp))
                or (
                    isinstance(arg, ast.IfExp)
                    and any(
                        isinstance(x, (ast.Constant, ast.JoinedStr)) for x in (arg.body, arg.orelse)
                    )
                )
            )
            if wordy:
                out.append((path.relative_to(root).as_posix(), arg.lineno, type(arg).__name__))
        out += _raised_in_fstring(ast.parse(source), lines, path.relative_to(root).as_posix())
    return sorted(set(out))


def _raised_in_fstring(tree: Any, lines: list[str], name: str) -> list[tuple[str, int, str]]:
    """An error raised again with the one it caught inside an f-string --
    ``raise wrap(exc, f"stage {name}: {exc}")``, whatever the helper -- flattens a msg()
    as ``str(exc)`` does."""
    import ast

    out = []
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or not handler.name:
            continue
        for raised in (n for n in ast.walk(handler) if isinstance(n, ast.Raise) and n.exc):
            for node in ast.walk(cast(ast.expr, raised.exc)):
                if (
                    isinstance(node, ast.JoinedStr)
                    and "i18n: code" not in lines[node.lineno - 1]
                    and any(
                        isinstance(v, ast.FormattedValue)
                        and isinstance(v.value, ast.Name)
                        and v.value.id == handler.name
                        for v in node.values
                    )
                ):
                    out.append((name, node.lineno, "JoinedStr"))
    return out


def untranslated(root: Path) -> list[tuple[str, int, str]]:
    """``(file, line, text)`` for each literal in ``root``'s scripts that reads as words
    and does not go through t(), tn() or N_()."""
    out = []
    for path in sorted(root.rglob("*.js")):
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        found = literals(source)
        wrapped_until = -1
        for k, lit in enumerate(found):
            before = source[max(0, lit.start - 40) : lit.start]
            # A literal opening t(…), or joined with + to one that did, is translated.
            call = _CALL.search(before)
            if call:
                wrapped_until = lit.end
                j = k + 1
                plural = re.search(r"\btn\($", call.group(0).rstrip()) is not None
                while j < len(found):
                    gap = source[found[j - 1].end : found[j].start]
                    if not re.fullmatch(r"\s*\+\s*", gap) and not (
                        plural and re.fullmatch(r"\s*,\s*", gap)
                    ):
                        break
                    plural = plural and "," not in gap
                    wrapped_until = found[j].end
                    j += 1
                continue
            if lit.start < wrapped_until:
                continue
            line = source.count("\n", 0, lit.start) + 1
            # Words after a value -- `${n} saved` -- are a sentence built by hand.
            glued = any(_AFTER_VALUE.match(piece) for piece in lit.pieces[1:])
            if _IGNORE in lines[line - 1] or not (_is_words(lit.text) or glued):
                continue
            out.append((path.relative_to(root).as_posix(), line, lit.text[:80]))
        # A plural made by hand -- n === 1 ? "job" : "jobs" -- is words too, however short.
        for m in _HAND_PLURAL.finditer(source):
            line = source.count("\n", 0, m.start()) + 1
            if _IGNORE not in lines[line - 1]:
                out.append((path.relative_to(root).as_posix(), line, m.group(0)[:80]))
    return out


_AFTER_VALUE = re.compile(r"[ ,;]+[a-z]{2,}\b")
_HAND_PLURAL = re.compile(r"""[!=]==?\s*1\s*\?\s*(["'])[A-Za-z ]+\1\s*:\s*(["'])[A-Za-z ]+\2""")
