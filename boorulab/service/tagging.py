"""The Tags screen's operations: one tag in full, checking a prompt, and the files other
tools read (autocomplete lists, wildcards).

Searching tags is ``suggest``, and a tag's company is ``related`` with a query that
requires it; these add what neither says.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from ..errors import ConfigError
from .ops import DbArgs, jsonable, operation
from ..i18n import msg

if TYPE_CHECKING:
    from . import Service
    from ..events import Cancellation
    from ..events import Reporter


class TagNameArgs(DbArgs):
    """One tag, by name or old name."""

    name: str = Field(min_length=1, description="A tag's name, or an old name of one.")


class PromptArgs(DbArgs):
    """A prompt whose tags are checked against a database's."""

    text: str = Field(default="", max_length=20_000, description="The prompt, as typed.")
    syntax: str = Field(default="comfyui", description="Whose prompt syntax: comfyui, a1111…")
    rare_below: int = Field(default=100, ge=0, description="Flag tags on fewer posts.")


class ExportArgs(DbArgs):
    """A database's tags written for another tool."""

    kind: Literal["autocomplete", "wildcards"] = Field(
        description="'autocomplete': one CSV of tags (and old names) with their counts, "
        "for an autocomplete extension; 'wildcards': a text file of tags per category, "
        "for wildcard prompts."
    )
    path: str = Field(
        min_length=1, description="The file (autocomplete) or folder (wildcards) to write."
    )
    min_count: int = Field(default=20, ge=1, description="Leave out tags on fewer posts.")
    categories: list[str] | None = Field(
        default=None, description="Only these categories; every one by default."
    )
    spaces: bool = Field(default=False, description="Spaces instead of underscores.")
    limit: int | None = Field(default=None, ge=1, description="Wildcards: the most tags per file.")


@operation("tag", TagNameArgs, group="tags", light=True)
def _tag(svc: Service, args: TagNameArgs) -> dict[str, Any]:
    """One tag: its category and count, the tag an old name now means, and the old
    names that mean it. Close spellings when there is no such tag."""
    ws = svc.workspace(args.db)
    vocab = ws.vocab
    name = args.name.strip().lower().replace(" ", "_")
    alias_of = vocab.alias_of(name)
    current = alias_of or name
    local = vocab.id_of(current)
    if local is None:
        return {"name": name, "known": False, "suggestions": jsonable(vocab.suggest(name, 8))}
    names = ws.site.category_names()
    category = vocab.category_of(current)  # 0, general, is a category too
    old: list[str] = []
    if vocab.aliases is not None:
        import polars as pl

        frame = vocab.aliases.old_names(pl.Series([current]))
        old = frame["aliases"].to_list()[0] if frame.height else []
    return {
        "name": current,
        "known": True,
        "asked": name if alias_of else None,
        "category": "other" if category is None else names.get(category, "other"),
        "post_count": vocab.post_count_of(current),
        "old_names": old,
        # A rare tag may be a slip: sitting_on_the_ground, on one post, for
        # sitting_on_ground. Said as check_prompt says it.
        "slip_for": jsonable(vocab.slips(current)),
    }


@operation("prompt_check", PromptArgs, group="tags", light=True, words=frozenset({"help"}))
def _prompt_check(svc: Service, args: PromptArgs) -> dict[str, Any]:
    """Every term of a prompt checked against the site's tags: unknown ones with close
    real tags, old names with what they now mean, rare ones flagged; and the prompt
    cleaned of what the site does not know."""
    from ..prompts import check_prompt, syntax_rows

    ws = svc.workspace(args.db)
    if not args.text.strip():
        return {"terms": [], "summary": "", "cleaned": "", "fixed": "", "syntaxes": syntax_rows()}
    check = check_prompt(args.text, ws.vocab, syntax=args.syntax, rare_below=args.rare_below)
    out = jsonable(check.as_dict())
    out.update(
        cleaned=check.cleaned(),
        fixed=check.cleaned(drop_unknown=False, fix=True),
        summary=check.summary(),
        syntaxes=syntax_rows(),
    )
    return out


def _export_folder(svc: Service, args: ExportArgs) -> Path:
    path = Path(args.path).expanduser()
    return path.parent if args.kind == "autocomplete" else path


def _check_export(svc: Service, args: ExportArgs) -> None:
    path = Path(args.path).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            msg("give the whole path of where to write"),
            field_path=("path",),
            input_value=args.path,
        )
    if args.kind == "wildcards" and not args.categories:
        raise ConfigError(
            msg("choose the categories to write a file for"), field_path=("categories",)
        )


@operation(
    "tags_export",
    ExportArgs,
    job=True,
    group="tags",
    folder=_export_folder,
    check=_check_export,
    title=lambda a: msg("Export {kind}", kind=a.kind),
)
def _tags_export(
    svc: Service, args: ExportArgs, reporter: Reporter, cancel: Cancellation
) -> dict[str, Any]:
    """Write the site's tags as files other tools read: an autocomplete CSV, or
    wildcard files per category."""
    from ..exports import write_autocomplete, write_wildcards

    ws = svc.workspace(args.db)
    path = Path(args.path).expanduser()
    if args.kind == "autocomplete":
        report = write_autocomplete(
            ws.vocab, path, min_count=args.min_count, categories=args.categories, spaces=args.spaces
        )
    else:
        report = write_wildcards(
            ws.vocab,
            path,
            categories=args.categories or (),  # refused without any, above
            min_count=args.min_count,
            limit=args.limit,
            spaces=args.spaces,
        )
    return jsonable(report.as_dict())
