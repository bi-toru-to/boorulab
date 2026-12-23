"""Plain-file exports for other tools: autocomplete lists, wildcards, prompt lists.

What the library knows about tags is useful outside it, in formats other tools already
read:

* :func:`write_autocomplete` -- the site's tags for prompt autocompletion, in the CSV
  both the ComfyUI custom-scripts autocompleter and the A1111/Forge tag-autocomplete
  extension read: ``name,category,count,aliases``, most-used first, no header. In
  ComfyUI it goes in ``custom_nodes/comfyui-custom-scripts/user/autocomplete.txt``.
* :func:`write_wildcards` -- one file per category, one tag per line, for wildcard
  prompting (``__character__`` in Dynamic Prompts, Impact Pack and similar).
* :func:`write_prompts` -- one prompt per post, for "prompts from file" batch
  generation and for held-out test prompts.

Every writer is atomic and returns what it wrote.
"""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

import polars as pl

from .paths import atomic_write, ensure_dirs, safe_name
from .errors import ConfigError
from .i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .collect import PostSet
    from .db.tags import TagVocab
    from .tagfiles.pipeline import TagPipeline


@dataclass
class ExportReport:
    """What an export wrote: the files, and how many lines in each."""

    files: dict[str, int] = field(default_factory=dict)

    @property
    def lines(self) -> int:
        return sum(self.files.values())

    def as_dict(self) -> dict[str, Any]:
        return {"files": dict(self.files), "lines": self.lines}

    def describe(self) -> str:
        if not self.files:
            return "nothing written"
        if len(self.files) == 1:
            ((path, count),) = self.files.items()
            return f"{path}: {count:,} lines"
        return f"{len(self.files)} files, {self.lines:,} lines: " + ", ".join(
            f"{Path(p).name} ({n:,})" for p, n in self.files.items()
        )


def _tag_text(names: pl.Expr, *, spaces: bool, syntax: str | None) -> pl.Expr:
    """Names as a prompt writes them: spaced and escaped, or exactly as the site has."""
    text = names.str.replace_all("_", " ", literal=True) if spaces else names
    if syntax:
        import re

        from .prompts import get_syntax

        chars = get_syntax(syntax).escape
        text = text.str.replace_all("([" + re.escape(chars) + "])", "\\${1}")
    return text


def _categories(vocab: TagVocab, names: Iterable[str] | None) -> list[int] | None:
    from .sites import site_of

    if names is None:
        return None
    site = site_of(vocab)
    return [site.category_code(name, field_path=("categories",)) for name in names]


def write_autocomplete(
    vocab: TagVocab,
    path: str | os.PathLike[str],
    *,
    min_count: int = 20,
    categories: Iterable[str] | None = None,
    spaces: bool = False,
    aliases: bool = True,
) -> ExportReport:
    """The site's tags as an autocomplete list, most-used first.

    ``min_count`` leaves out tags on fewer posts -- most of a booru's vocabulary is used
    once or twice, and a list of every tag (1.6 million on e621) only slows the
    autocompleter down. Names are written as the site spells them, underscores and
    all, which both autocompleters can turn into spaces on insertion; ``spaces=True``
    writes them spaced instead. The category column is the site's own code. With the
    site's tag aliases in the database, the fourth column lists each tag's old names,
    so typing ``trees`` offers ``tree``; ``aliases=False`` leaves it blank.
    """
    codes = _categories(vocab, categories)
    frame = pl.DataFrame(
        {
            "name": vocab.names,
            "category": vocab.categories.cast(pl.Int64),
            "count": vocab.post_counts.cast(pl.Int64),
        }
    )
    # Local ids follow descending post count, so the frame is already best first.
    keep = pl.col("count") >= min_count
    if codes is not None:
        keep = keep & pl.col("category").is_in(codes)
    frame = frame.filter(keep)
    table = getattr(vocab, "aliases", None)
    if aliases and table is not None and len(table):
        old = table.old_names(frame["name"]).with_columns(
            pl.col("aliases")
            .list.eval(_tag_text(pl.element(), spaces=spaces, syntax=None))
            .list.join(",")
        )
        frame = frame.join(
            old, left_on="name", right_on="consequent", how="left", maintain_order="left"
        )
    else:
        frame = frame.with_columns(pl.lit(None, dtype=pl.String).alias("aliases"))
    frame = frame.with_columns(
        _tag_text(pl.col("name"), spaces=spaces, syntax=None).alias("name"),
        pl.col("aliases").fill_null(""),
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for name, category, count, old_names in frame.iter_rows():
        writer.writerow([name, category, count, old_names])
    target = Path(path)
    with atomic_write(target, "w", encoding="utf-8", newline="") as handle:
        handle.write(buffer.getvalue())
    return ExportReport(files={str(target): frame.height})


def write_wildcards(
    source: TagVocab | pl.DataFrame,
    directory: str | os.PathLike[str],
    *,
    categories: Iterable[str],
    vocab: TagVocab | None = None,
    min_count: int = 1,
    limit: int | None = None,
    syntax: str | None = "comfyui",
    spaces: bool = True,
) -> ExportReport:
    """One ``<category>.txt`` per category, one tag per line, most-used first.

    ``source`` is the whole vocabulary (counts are site-wide) or a selection's
    ``tag_counts()`` frame (``name``, ``count``; counts within it) -- "the characters
    of this batch". Tags are written as a prompt wants them: spaced, and escaped for
    ``syntax`` (None for neither escaping nor a particular tool).
    """
    from .sites import site_of

    names = list(categories)
    owner = vocab if isinstance(source, pl.DataFrame) else source
    if owner is None:
        raise ConfigError(msg("a tag-count frame needs the vocabulary its names come from"))
    site = site_of(owner)
    if isinstance(source, pl.DataFrame):
        ids = (
            source["tag_id"].cast(pl.UInt32)
            if "tag_id" in source.columns
            else pl.Series([owner.id_of(n) for n in source["name"]], dtype=pl.UInt32)
        )
        frame = source.select("name", pl.col("count").cast(pl.Int64)).with_columns(
            owner.categories.gather(ids).cast(pl.Int64).alias("category")
        )
    else:
        frame = pl.DataFrame(
            {
                "name": owner.names,
                "count": owner.post_counts.cast(pl.Int64),
                "category": owner.categories.cast(pl.Int64),
            }
        )
    folder = Path(directory)
    report = ExportReport()
    for name in names:
        code = site.category_code(name, field_path=("categories",))
        chosen = frame.filter((pl.col("category") == code) & (pl.col("count") >= min_count))
        chosen = chosen.sort(["count", "name"], descending=[True, False])
        if limit:
            chosen = chosen.head(limit)
        lines = chosen.select(_tag_text(pl.col("name"), spaces=spaces, syntax=syntax))
        target = folder / f"{safe_name(name)}.txt"
        ensure_dirs(folder)
        with atomic_write(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("".join(f"{line}\n" for line in lines.to_series()))
        report.files[str(target)] = chosen.height
    return report


def write_prompts(
    posts: PostSet,
    path: str | os.PathLike[str],
    *,
    pipeline: TagPipeline | None = None,
    chunk: int = 20_000,
) -> ExportReport:
    """One prompt per post, in the selection's order -- by default the
    :meth:`~boorulab.tagfiles.TagPipeline.prompt` preset, in ComfyUI's syntax.

    Rendered in chunks, as tag files are, so a large selection never holds every line
    at once. A post whose prompt comes out empty is left out.
    """
    from .collect import PostSet
    from .tagfiles import TagPipeline

    pipeline = pipeline or TagPipeline.prompt()
    vocab = posts._vocab()
    target = Path(path)
    written = 0
    with atomic_write(target, "w", encoding="utf-8", newline="\n") as handle:
        for start in range(0, posts.df.height, chunk):
            part = PostSet(df=posts.df.slice(start, chunk), workspace=posts.workspace)
            for line in pipeline.lines(part, vocab)["line"]:
                if line:
                    handle.write(line.replace("\n", " ") + "\n")
                    written += 1
    return ExportReport(files={str(target): written})


__all__ = ["ExportReport", "write_autocomplete", "write_prompts", "write_wildcards"]
