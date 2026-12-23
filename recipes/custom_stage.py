"""A stage nobody built in: one registration, and every profile can use it.

The library ships three stages: download, tag files and resize. This adds a fourth: a
``manifest.csv`` in each batch's folder, with a row for each file that landed and
whichever post attributes you choose. It is the index another tool or a spreadsheet wants.

It is one decorated function plus a pydantic model for its settings. A profile then
names it in ``stages`` and carries its settings in ``stage_options``; the settings
validate, save to JSON with the profile, and give a GUI a form, like everything else.
Nothing in the library was edited to make this possible.

Run it against a built workspace, after ``python recipes/example.py --run`` (it
reuses that recipe's folders, so the files are already there and nothing new is
downloaded)::

    python recipes/custom_stage.py
"""

from __future__ import annotations

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from boorulab import Profile, StageContext, Workspace, stage
from boorulab.template import Template


class ManifestOptions(BaseModel):
    """The stage's settings. A pydantic model, so they validate, save and render."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filename: str = Field(
        default="manifest.csv",
        pattern=r"^[\w.-]+\.csv$",
        description="Written in each batch's folder.",
    )
    attributes: tuple[str, ...] = Field(
        default=("score", "rating", "artist", "date"),
        description="Post attributes to list beside each file; `boorulab attributes` "
        "lists them all.",
    )


def check(options: ManifestOptions, profile: Profile) -> None:
    """Runs before any batch starts: an unknown attribute stops the run right away,
    with a field path into the profile, not after the first batch has downloaded."""
    for index, name in enumerate(options.attributes):
        Template(
            "{" + name + "}",
            path=False,
            field_path=("stage_options", "manifest", "attributes", index),
        ).check()


@stage("manifest", options=ManifestOptions, order=40, label="Manifest", check=check)
def manifest(ctx: StageContext) -> dict[str, object]:
    """manifest.csv: every file that landed, with the chosen post attributes."""
    landed = ctx.results["download"].ok.select("id", "path")
    posts = ctx.posts.df.join(landed, on="id", how="semi")
    columns = {
        name: Template("{" + name + "}", path=False).render_text(
            posts, vocab=ctx.workspace.vocab, keep_missing=True
        )
        for name in ctx.options.attributes
    }
    table = (
        pl.DataFrame({"id": posts["id"], **columns})
        .join(landed, on="id")
        .select("path", "id", *ctx.options.attributes)
        .sort("id")
    )
    table.write_csv(ctx.dest / ctx.options.filename)
    return {"rows": table.height, "file": str(ctx.dest / ctx.options.filename)}


def main() -> None:
    # example.py is beside this file, and Python looks there first.
    from example import make_profile, trimmed

    ws = Workspace(".").load_db()
    # recipes/example.py's trial, with the new stage added by name and its options
    # given as plain data, which is exactly what a saved profile holds.
    profile = trimmed(make_profile(), 3).model_copy(
        update={
            "stages": ("download", "manifest"),
            "stage_options": {"manifest": {"attributes": ["score", "rating", "artist"]}},
        }
    )
    report = ws.run(profile, only=["forest", "sky"])
    print(report.describe())
    for batch in report.batches:
        print(f"\n{batch['manifest']['file']}:")
        with open(batch["manifest"]["file"], encoding="utf-8") as handle:
            print(handle.read().rstrip())


if __name__ == "__main__":
    main()
