"""What a run would do, without doing it: each batch's posts, size and folder."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable
from ..diagnostics import Diagnostic
from ..units import megabytes
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..options import Profile


def _label(stage: str) -> str:
    """A stage's name for a person: its label, as a text to translate."""
    from ..i18n import Message
    from .stages import STAGES

    spec = STAGES.get(stage) if stage in STAGES else None
    return Message(spec.label) if spec is not None and spec.label else stage


@dataclass
class BatchPlan:
    """What one batch would do: how many posts, how many bytes, where they would go."""

    name: str
    dest: str
    query: dict[str, Any]
    posts: int
    bytes: int
    already_obtained: int = 0
    #: Posts that an earlier batch of the same run saves into the same folder. They are
    #: left out here, as the run leaves them out.
    shared: int = 0
    #: For a batch that searches several sites: how many of ``posts`` each database
    #: gives, by name, in the order the sites are preferred.
    sites: dict[str, int] = field(default_factory=dict)
    #: How many of ``posts`` the site gives no file size for: ``bytes`` leaves them out.
    unsized: int = 0

    def as_dict(self) -> dict[str, Any]:
        """The batch's plan as plain data."""
        return {
            "name": self.name,
            "dest": self.dest,
            "query": self.query,
            "posts": self.posts,
            "bytes": self.bytes,
            "unsized": self.unsized,
            "already_obtained": self.already_obtained,
            "shared": self.shared,
            **({"sites": dict(self.sites)} if self.sites else {}),
        }


@dataclass
class RunPlan:
    """A dry run: every batch counted and every stage described, with nothing written.

    ``bytes`` is the size of the selected files as the database records them. The
    download can be smaller, because files already on disk are not fetched again.
    """

    profile: str
    batches: list[BatchPlan]
    stages: list[tuple[str, str]]
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def posts(self) -> int:
        """How many posts the batches select in all."""
        return sum(b.posts for b in self.batches)

    @property
    def bytes(self) -> int:
        """The most the batches' files come to, in bytes. Posts whose site gives no file
        size are left out: ``unsized`` counts them."""
        return sum(b.bytes for b in self.batches)

    @property
    def unsized(self) -> int:
        """How many of the posts their site gives no file size for."""
        return sum(b.unsized for b in self.batches)

    def as_dict(self) -> dict[str, Any]:
        """The plan as plain data, for JSON."""
        return {
            "profile": self.profile,
            "posts": self.posts,
            "bytes": self.bytes,
            "unsized": self.unsized,
            "batches": [b.as_dict() for b in self.batches],
            "stages": [{"name": n, "label": _label(n), "summary": s} for n, s in self.stages],
            "diagnostics": [d.as_dict() for d in self.diagnostics],
        }

    def describe(self) -> str:
        """The plan as text for a person: each batch's posts, size and folder, then
        each stage a batch goes through."""
        lines = [
            f"profile {self.profile!r}: {self.posts:,} posts, "
            f"{megabytes(self.bytes, self.posts, self.unsized, ' at most')}, in {len(self.batches)} batch"
            f"{'es' if len(self.batches) != 1 else ''}"
        ]
        width = max((len(b.name) for b in self.batches), default=0)
        sizes = [megabytes(b.bytes, b.posts, b.unsized) for b in self.batches]
        size_width = max(13, *(len(s) for s in sizes)) if sizes else 13
        for batch, size in zip(self.batches, sizes, strict=True):
            skipped = (
                f", {batch.already_obtained:,} already obtained" if batch.already_obtained else ""
            )
            lines.append(
                f"  {batch.name:<{width}}  {batch.posts:>9,} posts "
                f"{size:>{size_width}}  -> {batch.dest}{skipped}"
            )
        lines.append("then, for each batch:")
        for stage_name, summary in self.stages:
            lines.append(f"  {stage_name}: {summary}")
        for item in self.diagnostics:
            lines.append(f"warning: {item.message}")
        return "\n".join(lines)


def space_diagnostics(profile: Profile, batches: Iterable[BatchPlan]) -> list[Diagnostic]:
    """A disk the batches' files would not fit on, as the error a run stops at: what
    they need at most, and what is free. Batches on one disk are added together."""
    from ..paths import disk_of, free_space
    from ..units import size_text

    if "download" not in profile.stages or not profile.download.check_free_space:
        return []
    disks: dict[int, list[BatchPlan]] = {}
    for batch in batches:
        if batch.bytes or batch.unsized:
            disks.setdefault(disk_of(batch.dest), []).append(batch)
    out = []
    for group in disks.values():
        needed, free = sum(b.bytes for b in group), free_space(group[0].dest)
        unsized = sum(b.unsized for b in group)
        if needed > free:
            # The folders the figure is of: a batch whose sizes aren't known has no part in it.
            folders = [b.dest for b in group if b.bytes]
            words = {"needed": size_text(needed), "free": size_text(free), "dest": folders[0]}
            out.append(
                Diagnostic(
                    "space",
                    msg(
                        "The files with a known size need up to {needed}, and {free} is free on the disk of {dest}: a run stops before fetching anything, unless files already in its folder make up the difference.",
                        **words,
                    )
                    if unsized
                    else msg(
                        "The files need up to {needed}, and {free} is free on the disk of {dest}: a run stops before fetching anything, unless files already in its folder make up the difference.",
                        **words,
                    ),
                    ("download", "check_free_space"),
                    "error",
                    {
                        "needed": needed,
                        "free": free,
                        "folders": folders,
                        "unsized": unsized,
                    },
                )
            )
    return out
