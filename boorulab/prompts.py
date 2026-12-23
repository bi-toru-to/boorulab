"""Prompts: tags read from, written as, and checked in text-to-image prompt text.

A model made for booru tags (Anima, Pony- or Illustrious-style) knows the site's tags,
so a prompt works best in exactly those words. This module reads a prompt the way the
prompt's own tool will -- commas between terms, ``(tag:1.2)`` and ``(tag)`` weights,
``\\(`` escapes -- and checks each term against the site's vocabulary:

* :func:`parse_prompt` -- the terms, with their weights and where they sit in the text;
* :func:`check_prompt` -- each term known or not, how many posts carry it (a tag on a
  handful of posts was likely never learned), its category, and the closest real tags
  for one that is unknown; :meth:`PromptCheck.cleaned` rewrites the prompt;
* :func:`format_prompt` -- tags into prompt text, escaped for the syntax.

Syntaxes are a registry (:data:`SYNTAXES`): ComfyUI's own, A1111's, and the ComfyUI
prompt-control nodes'. A post's tags *become* a prompt through the tag pipeline:
:meth:`boorulab.tagfiles.TagPipeline.prompt`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Iterable

from ._registry import Registry
from .db.tags import normalise_tag
from .errors import ConfigError
from .tagfiles.ops import PROMPT_ESCAPES
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .db.tags import TagVocab

# ------------------------------------------------------------------- syntaxes


@dataclass(frozen=True)
class PromptSyntax:
    """How one tool reads a prompt.

    ``escape`` holds every character a tag must escape to stay text. ``brackets``
    says what ``[...]`` is: ``"text"`` (ComfyUI: plain characters), ``"weaken"``
    (A1111: the weight divided by 1.1) or ``"schedule"`` (prompt-control: a schedule,
    read as one term). ``networks`` says whether ``<...>`` names a LoRA or an
    embedding.
    """

    name: str
    escape: str
    brackets: str = "text"
    networks: bool = False
    #: Words that split a prompt rather than being part of it.
    keywords: tuple[str, ...] = ("BREAK",)
    help: str = ""


SYNTAXES: Registry[PromptSyntax] = Registry("prompt syntax")


def register_syntax(syntax: PromptSyntax) -> PromptSyntax:
    """Make a prompt syntax available by name, to the CLI and the GUI as well."""
    return SYNTAXES.add(syntax)


register_syntax(
    PromptSyntax(
        "comfyui",
        PROMPT_ESCAPES["comfyui"],
        help="ComfyUI's own text encoders: (text:1.2) and (text) are weights, and \\( and "
        "\\) escape. Its Load Image-Text node reads tag files the same way.",
    )
)
register_syntax(
    PromptSyntax(
        "a1111",
        PROMPT_ESCAPES["a1111"],
        brackets="weaken",
        networks=True,
        help="Automatic1111 and Forge: (text) strengthens, [text] weakens, <lora:...> "
        "loads a network.",
    )
)
register_syntax(
    PromptSyntax(
        "prompt_control",
        PROMPT_ESCAPES["prompt_control"],
        brackets="schedule",
        networks=True,
        keywords=("BREAK", "AND"),
        help="The ComfyUI prompt-control nodes: [a:b:0.5] schedules, <lora:...>, AND, "
        "and # comments.",
    )
)


def get_syntax(name: str | PromptSyntax) -> PromptSyntax:
    if isinstance(name, PromptSyntax):
        return name
    try:
        return SYNTAXES.lookup(name)
    except ConfigError:
        raise ConfigError(
            msg(
                "unknown prompt syntax {name!r}; available: {syntaxes}",
                name=name,
                syntaxes=", ".join(SYNTAXES.names()),
            ),
            field_path=("syntax",),
            input_value=name,
        ) from None


# -------------------------------------------------------------------- parsing


@dataclass(frozen=True)
class PromptTerm:
    """One term of a prompt, as the commas divide it.

    ``text`` is the term as written, escapes included, without its weighting
    brackets. ``tag`` is the term as the vocabulary spells it (``blue sky`` is
    ``blue_sky``). ``weight`` is what the syntax gives it: ``(blue sky:1.2)`` is 1.2,
    and ``((x))`` is 1.21. ``kind`` is ``"tag"``, or ``"network"``, ``"embedding"``,
    ``"schedule"`` or ``"keyword"`` for a term that is not a tag. ``start`` and
    ``end`` say where it is in the text.
    """

    text: str
    tag: str
    weight: float = 1.0
    kind: str = "tag"
    start: int = 0
    end: int = 0


@dataclass
class _Group:
    """A bracketed run: its parts, and the bracket that opened it."""

    opener: str
    parts: list = field(default_factory=list)
    start: int = 0
    explicit: float | None = None


_WEIGHT = re.compile(r":\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*$")
_CLOSERS = {"(": ")", "[": "]", "<": ">"}


def parse_prompt(text: str, syntax: str | PromptSyntax = "comfyui") -> list[PromptTerm]:
    """The terms of ``text``, in order, each with its weight and kind.

    For example::

        for term in parse_prompt("forest, (blue sky:1.2)"):
            print(term.tag, term.weight)

    Weights follow the tool the syntax belongs to. ``(a)`` multiplies by 1.1 and can
    be nested. ``(a:1.3)`` sets 1.3. A weight on a group, ``(a, b:1.2)``, applies to
    each term inside. A bracket with no partner is text, as the tools treat it.

    ``syntax`` names the tool whose prompt syntax is read: ``"comfyui"``, ``"a1111"``
    or ``"prompt_control"``. A :class:`~boorulab.prompts.PromptSyntax` may be given
    instead.
    """
    spec = get_syntax(syntax)
    pieces = _flatten(_parse(text, spec), spec)
    return _terms(pieces, spec, text)


def _parse(text: str, spec: PromptSyntax) -> list:
    """Characters into nested groups. Text runs are ``(start, end, literal)`` tuples."""
    root = _Group("")
    stack = [root]
    run_start = None
    i = 0

    def close_run(end: int) -> None:
        nonlocal run_start
        if run_start is not None and end > run_start:
            stack[-1].parts.append((run_start, end))
        run_start = None

    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            if run_start is None:
                run_start = i
            i += 2
            continue
        opens = (
            char == "("
            or (char == "[" and spec.brackets != "text")
            or (char == "<" and spec.networks)
        )
        if opens:
            close_run(i)
            stack.append(_Group(char, start=i))
            i += 1
            continue
        top = stack[-1]
        if len(stack) > 1 and char == _CLOSERS[top.opener]:
            close_run(i)
            stack.pop()
            stack[-1].parts.append(top)
            i += 1
            continue
        if run_start is None:
            run_start = i
        i += 1
    close_run(len(text))
    # Unclosed groups are text: fold each back into its parent as literal characters.
    while len(stack) > 1:
        group = stack.pop()
        stack[-1].parts.append((group.start, group.start + 1))
        stack[-1].parts.extend(group.parts)
    return [_resolve(part, text) for part in root.parts]


def _resolve(part: tuple | _Group, text: str) -> tuple:
    """Attach the source text, and a group's explicit weight."""
    if isinstance(part, tuple):
        return ("text", part[0], part[1], text[part[0] : part[1]])
    group = part
    parts = [_resolve(p, text) for p in group.parts]
    if group.opener == "(" and parts and parts[-1][0] == "text":
        kind, start, end, literal = parts[-1]
        match = _WEIGHT.search(literal)
        if match:
            group.explicit = float(match.group(1))
            cut = start + match.start()
            parts[-1] = ("text", start, cut, text[start:cut])
    return ("group", group.opener, group.explicit, parts, group.start)


def _flatten(nodes: list, spec: PromptSyntax, weight: float = 1.0) -> list:
    """Groups into ``(start, end, literal, weight, kind)`` runs."""
    out = []
    for node in nodes:
        if node[0] == "text":
            _, start, end, literal = node
            out.append((start, end, literal, weight, "tag"))
            continue
        _, opener, explicit, parts, start = node
        if opener == "<" or (opener == "[" and spec.brackets == "schedule"):
            end = _extent(parts, start) + 1
            kind = "network" if opener == "<" else "schedule"
            out.append((start, end, None, weight, kind))
            continue
        if opener == "(":
            inner = explicit if explicit is not None else weight * 1.1
        else:  # "[" weakens
            inner = weight / 1.1
        out.extend(_flatten(parts, spec, inner))
    return out


def _extent(parts: list, start: int) -> int:
    end = start
    for part in parts:
        if part[0] == "text":
            end = max(end, part[2])
        else:
            end = max(end, _extent(part[3], part[4]))
    return end


def _terms(pieces: list, spec: PromptSyntax, text: str) -> list[PromptTerm]:
    """Split the runs at commas (and the syntax's keywords) into terms."""
    terms: list[PromptTerm] = []
    current: list[tuple[int, int, str, float]] = []

    def finish() -> None:
        if not current:
            return
        words = "".join(p[2] for p in current)
        stripped = words.strip()
        if stripped:
            # The runs need not be contiguous -- brackets sit between them -- so the
            # span is from the first non-blank run to the last.
            filled = [p for p in current if p[2].strip()]
            first, last = filled[0], filled[-1]
            start = first[0] + len(first[2]) - len(first[2].lstrip())
            end = last[1] - (len(last[2]) - len(last[2].rstrip()))
            weight = max(filled, key=lambda p: len(p[2].strip()))[3]
            kind = (
                "keyword"
                if stripped in spec.keywords
                else ("embedding" if stripped.lower().startswith("embedding:") else "tag")
            )
            terms.append(
                PromptTerm(
                    text=stripped,
                    tag=normalise_tag(stripped) if kind == "tag" else "",
                    weight=round(weight, 4),
                    kind=kind,
                    start=start,
                    end=end,
                )
            )
        current.clear()

    for start, end, literal, weight, kind in pieces:
        if literal is None:  # a network or a schedule: a term of its own
            finish()
            terms.append(
                PromptTerm(
                    text=text[start:end], tag="", weight=weight, kind=kind, start=start, end=end
                )
            )
            continue
        cursor = 0
        for match in re.finditer(r"(?<!\\),", literal):
            current.append(
                (start + cursor, start + match.start(), literal[cursor : match.start()], weight)
            )
            finish()
            cursor = match.end()
        current.append((start + cursor, end, literal[cursor:], weight))
    finish()
    return terms


# ------------------------------------------------------------------ formatting


def escape_text(text: str, syntax: str | PromptSyntax = "comfyui") -> str:
    """``text`` with every character the syntax reads as syntax escaped."""
    chars = get_syntax(syntax).escape
    return re.sub("([" + re.escape(chars) + "])", r"\\\1", text)


def format_prompt(
    tags: Iterable[str | tuple[str, float]],
    syntax: str | PromptSyntax = "comfyui",
    *,
    spaces: bool = True,
    sep: str = ", ",
) -> str:
    """Write tag names as prompt text. ``["blue_sky", ("3d_(artwork)", 1.2)]`` becomes
    ``blue sky, (3d \\(artwork\\):1.2)`` in ComfyUI syntax.

    ``tags`` are names, or ``(name, weight)`` pairs. ``syntax`` is as
    :func:`parse_prompt` takes it. ``spaces=False`` keeps underscores, and ``sep``
    goes between the terms.
    """
    out = []
    for item in tags:
        name, weight = (item, 1.0) if isinstance(item, str) else (item[0], float(item[1]))
        text = escape_text(name.replace("_", " ") if spaces else name, syntax)
        out.append(text if weight == 1.0 else f"({text}:{weight:g})")
    return sep.join(out)


# -------------------------------------------------------------------- checking


@dataclass(frozen=True)
class CheckedTerm:
    """One term of a checked prompt: what it is, and what the vocabulary says of it."""

    text: str
    tag: str
    weight: float
    kind: str
    known: bool
    post_count: int | None = None
    category: str | None = None
    rare: bool = False
    duplicate: bool = False
    suggestions: tuple[dict, ...] = ()
    #: The real tag this term's text spells when its brackets are read as text. To
    #: ComfyUI ``3d (artwork)`` is ``3d artwork`` at weight 1.1, but the writer meant
    #: ``3d_(artwork)``.
    meant: str | None = None
    #: The tag this term is an old name for, by the site's own aliases: ``trees`` is
    #: ``tree``. Tag files use the current name.
    alias_of: str | None = None

    @property
    def problem(self) -> str | None:
        """The term's problem, or None: ``unescaped``, ``alias`` (an old name),
        ``unknown``, ``unused`` (a tag on no post: a typo or a retired name),
        ``duplicate`` or ``rare``."""
        if self.kind != "tag":
            return None
        if self.meant:
            return "unescaped"
        if self.alias_of:
            return "alias"
        if not self.known:
            return "unknown"
        if self.post_count == 0:
            return "unused"
        if self.duplicate:
            return "duplicate"
        if self.rare:
            return "rare"
        return None


@dataclass
class PromptCheck:
    """A prompt read term by term against a site's tags. It is plain data, for a GUI."""

    text: str
    syntax: str
    rare_below: int
    terms: list[CheckedTerm]

    @property
    def unknown(self) -> list[CheckedTerm]:
        """The terms that are not tags the site has."""
        return [t for t in self.terms if t.problem == "unknown"]

    @property
    def rare(self) -> list[CheckedTerm]:
        """The terms whose tag is on few posts."""
        return [t for t in self.terms if t.problem == "rare"]

    @property
    def ok(self) -> bool:
        """Whether no term has a problem."""
        return not any(t.problem for t in self.terms)

    def cleaned(
        self, *, drop_unknown: bool = True, fix: bool = False, drop_duplicates: bool = True
    ) -> str:
        """The prompt written again, with every tag spelled and escaped as the syntax
        wants and its weight kept.

        A tag written with unescaped brackets becomes the tag it spells, and an old
        name becomes the tag the site says it now means. An unknown tag is dropped,
        or with ``fix=True`` replaced by its closest real tag. With ``fix=True`` a tag
        on no post is replaced the same way, and otherwise it is kept. A tag is not
        replaced by a rare one: ``masterpiece`` does not become
        ``master_piece``, a name on two posts, and stays as written. A repeated tag
        is written once. Networks, schedules and keywords are kept as written.

        ``drop_unknown=False`` keeps unknown tags, and ``drop_duplicates=False``
        keeps repeats.
        """
        out = []
        seen = set()
        for term in self.terms:
            if term.kind != "tag":
                if term.text:
                    out.append(term.text)
                continue
            name, weight = term.tag, term.weight
            if term.meant:
                name, weight = term.meant, 1.0
            elif term.alias_of:
                name = term.alias_of
            elif not term.known or term.problem == "unused":
                guess = term.suggestions[0] if fix and term.suggestions else None
                if guess and int(guess.get("post_count") or 0) >= self.rare_below:
                    name = guess["name"]
                elif not term.known and drop_unknown:
                    continue
            if drop_duplicates and name in seen:
                continue
            seen.add(name)
            out.append(format_prompt([(name, weight)], self.syntax))
        return ", ".join(out)

    def summary(self) -> str:
        """The check in one line: how many tags, and how many have each problem."""
        tags = [t for t in self.terms if t.kind == "tag"]
        parts = [f"{len(tags)} tags"]
        for label, problem in (
            ("unescaped", "unescaped"),
            ("old names", "alias"),
            ("unknown", "unknown"),
            ("unused", "unused"),
            ("rare", "rare"),
            ("repeated", "duplicate"),
        ):
            found = sum(1 for t in self.terms if t.problem == problem)
            if found:
                parts.append(f"{found} {label}")
        return ", ".join(parts)

    def as_dict(self) -> dict[str, Any]:
        """The check as plain data, with its summary and the cleaned prompt."""
        return {
            "text": self.text,
            "syntax": self.syntax,
            "rare_below": self.rare_below,
            "ok": self.ok,
            "summary": self.summary(),
            "terms": [dict(asdict(t), problem=t.problem) for t in self.terms],
            "cleaned": self.cleaned(),
        }


def check_prompt(
    text: str,
    vocab: TagVocab,
    *,
    syntax: str | PromptSyntax = "comfyui",
    rare_below: int = 100,
    suggestions: int = 3,
) -> PromptCheck:
    """Check every term of ``text`` against ``vocab`` (a workspace's ``vocab``).

    For example::

        check = check_prompt("forest, rivr", ws.vocab)
        print(check.ok, [term.text for term in check.unknown])  # False ['rivr']

    A tag on fewer than ``rare_below`` posts is flagged ``rare``, because a model
    made from the site has seen it only a few times. An unknown tag gets up to
    ``suggestions`` real tags that are close to it
    (:meth:`~boorulab.db.tags.TagVocab.suggest`). A rare tag gets the tags it could
    be a slip for, if those are used far more.

    ``syntax`` names the tool whose prompt syntax is read: ``"comfyui"``, ``"a1111"``
    or ``"prompt_control"``. A :class:`~boorulab.prompts.PromptSyntax` may be given
    instead.

    Without ``vocab`` it raises a ConfigError.
    """
    spec = get_syntax(syntax)
    if vocab is None:
        raise ConfigError(
            msg("checking a prompt needs the tag vocabulary; load a workspace"),
            field_path=("vocab",),
        )
    from .sites import site_of

    names = site_of(vocab).category_names()
    literal = _literal_tags(text, vocab, spec)
    checked: list[CheckedTerm] = []
    seen: set[str] = set()
    for term in parse_prompt(text, spec):
        if term.kind != "tag":
            checked.append(
                CheckedTerm(text=term.text, tag="", weight=term.weight, kind=term.kind, known=False)
            )
            continue
        meant = next(
            (tag for start, end, tag in literal if start <= term.start and term.end <= end), None
        )
        target = None if meant else _alias(vocab, term.tag)
        index = vocab.id_of(target) if target is not None else None
        if target is not None and index is not None:
            count = int(vocab.post_counts[index])
            checked.append(
                CheckedTerm(
                    text=term.text,
                    tag=term.tag,
                    weight=term.weight,
                    kind="tag",
                    known=True,
                    post_count=count,
                    category=names.get(int(vocab.categories[index]), "?"),
                    rare=count < rare_below,
                    duplicate=target in seen,
                    alias_of=target,
                )
            )
            seen.add(target)
            continue
        index = vocab.id_of(term.tag)
        if index is None:
            checked.append(
                CheckedTerm(
                    text=term.text,
                    tag=term.tag,
                    weight=term.weight,
                    kind="tag",
                    known=False,
                    suggestions=() if meant else tuple(vocab.suggest(term.tag, suggestions)),
                    meant=meant,
                )
            )
            continue
        count = int(vocab.post_counts[index])
        checked.append(
            CheckedTerm(
                text=term.text,
                tag=term.tag,
                weight=term.weight,
                kind="tag",
                known=True,
                post_count=count,
                category=names.get(int(vocab.categories[index]), "?"),
                rare=count < rare_below,
                duplicate=term.tag in seen,
                meant=meant,
                suggestions=()
                if meant
                else _close_tags(vocab, term.tag, count, rare_below, suggestions),
            )
        )
        seen.add(term.tag)
    return PromptCheck(text=text, syntax=spec.name, rare_below=rare_below, terms=checked)


def _close_tags(vocab: TagVocab, tag: str, count: int, rare_below: int, n: int) -> tuple:
    """Close real tags for a tag the vocabulary has: on no post, as for an unknown one;
    rare, those it reads as a slip for (:meth:`~boorulab.db.tags.TagVocab.slips`).
    ``bleu_eyes`` and ``sitting_on_the_ground`` are tags, on one post each: what was
    meant is ``blue_eyes`` and ``sitting_on_ground``, and "rare" alone did not say so."""
    if count >= rare_below:
        return ()
    if not count:
        return tuple(vocab.suggest(tag, n))
    return tuple(vocab.slips(tag, n, rare_below=rare_below))


def _alias(vocab: TagVocab, name: str) -> str | None:
    """The tag ``name`` now means, for a vocabulary that knows the site's aliases."""
    alias_of = getattr(vocab, "alias_of", None)
    return alias_of(name) if alias_of is not None else None


def _literal_tags(text: str, vocab: TagVocab, spec: PromptSyntax) -> list[tuple[int, int, str]]:
    """Comma-separated chunks holding an unescaped special character that, read with
    it as text, are a real tag in use: ``3d (artwork)`` is ``3d_(artwork)``.

    The commonest prompt mistake with these tags, and silent: the tool reads the
    brackets as a weight and the model gets ``3d artwork``.
    """
    special = "".join(c for c in spec.escape if c != "\\")
    if not special:
        return []
    found = []
    pattern = re.compile(r"(?<!\\)[" + re.escape(special) + "]")
    start = 0
    for match in re.finditer(r"(?<!\\),|$", text):
        chunk = text[start : match.start()]
        if pattern.search(chunk):
            name = normalise_tag(chunk)
            index = vocab.id_of(name)
            if index is not None and int(vocab.post_counts[index]) > 0:
                found.append((start, match.start(), name))
        start = match.end()
        if match.start() == len(text):
            break
    return found


def syntax_rows() -> list[dict[str, Any]]:
    """The registered syntaxes, for ``boorulab prompt`` and a GUI's picker."""
    return [{"name": s.name, "escape": s.escape, "help": s.help} for s in SYNTAXES]


__all__ = [
    "CheckedTerm",
    "PromptCheck",
    "PromptSyntax",
    "PromptTerm",
    "SYNTAXES",
    "check_prompt",
    "escape_text",
    "format_prompt",
    "get_syntax",
    "parse_prompt",
    "register_syntax",
    "syntax_rows",
]
