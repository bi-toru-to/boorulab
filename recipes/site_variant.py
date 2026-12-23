"""A site whose export changed, and a site the library has never seen.

The library reads a canonical schema; a site profile says how one booru's exports map
onto it (``boorulab.sites``). This shows the two things that buys:

1. **A renamed header is one line.** Suppose e621 renamed ``tag_string`` to ``tags``.
   The build stops and names what is missing and the closest header present;
   ``E621.with_columns(tags=("tag_string", "tags"))`` reads whichever the export has.
2. **Another booru is a profile, not a library edit.** A small made-up site with its
   own headers, its own ratings and its own CDN layout, registered and built.

It runs anywhere: it writes two tiny made-up exports to a temporary folder and builds
them there. Your real database is not touched::

    python recipes/site_variant.py
"""

from __future__ import annotations

import csv
import tempfile
from pathlib import Path

from boorulab import (
    E621,
    DownloadOptions,
    MalformedExportError,
    Query,
    Workspace,
    register_site,
)
from boorulab.db import build_database
from boorulab.sites import Cdn, Exports, Site, TableSpec, TagAttribute, UrlRule, column
from boorulab.sites.parsers import SplitParser, TextParser


def write_csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


# ------------------------------------------------------- 1. e621, after a rename


def renamed_header(root: Path) -> None:
    print("1. e621's posts export with tag_string renamed to tags")
    # Only the columns the library needs; the rest are left blank, with a note.
    write_csv(
        root / "samples" / "posts-2026-01-01.csv",
        ["id", "md5", "rating", "tags", "file_ext", "score", "is_deleted"],
        [
            [1, f"{1:032x}", "s", "tulip sunny_day", "png", 12, "f"],
            [2, f"{2:032x}", "s", "rose watering_can", "jpg", 30, "f"],
            [3, f"{3:032x}", "q", "tulip", "png", 4, "t"],
        ],
    )
    write_csv(
        root / "samples" / "tags-2026-01-01.csv",
        ["id", "name", "category", "post_count"],
        [
            [10, "tulip", 0, 50],
            [11, "rose", 0, 40],
            [12, "sunny_day", 0, 90],
            [13, "watering_can", 0, 20],
        ],
    )

    try:
        build_database(root, site="e621")
    except MalformedExportError as exc:
        print(f"   the build stops and says why:\n     {exc}\n")

    # The fix it suggests: read the tag list from whichever header the export has.
    renamed = E621.with_columns(tags=("tag_string", "tags"))
    reports = build_database(root, site=renamed)
    for key, value in reports["posts"].notes.items():
        if key.startswith("posts:"):
            print(f"   note: {key}: {value}")
    ws = Workspace(root).load_db()
    print(
        f"   built: {ws.count(Query())} posts (post 3 is deleted); "
        f"{ws.count(Query(require='tulip'))} with tulip\n"
    )


# ------------------------------------------------------ 2. a booru it never saw


GARDEN = Site(
    name="gardenbooru",
    title="Garden Booru (made up)",
    exports=Exports(
        posts=TableSpec(
            stem="garden_posts",
            columns={
                "id": column("post_id", parse="int"),
                "md5": column("hash"),
                "rating": column("rating", parse="rating"),
                "tags": column("labels", parse=SplitParser(sep=";")),
                "file_ext": column("ext", parse=TextParser(lower=True)),
                "score": column("votes", parse="int"),
            },
        ),
        tags=TableSpec(
            stem="garden_tags",
            columns={
                "name": column("label", parse=TextParser(strip=False)),
                "category": column("kind", parse="category"),  # written as names
                "post_count": column("uses", parse="int"),
            },
        ),
    ),
    ratings=(("g", "general"), ("m", "mature")),
    tag_categories=((0, "general"), (1, "gardener"), (2, "plant")),
    tag_attributes=(TagAttribute(name="gardener", category="gardener"),),
    tag_order=("gardener", "plant", "general"),
    media_by_ext={"png": "image", "jpg": "image"},
    cdn=Cdn(
        base_url="https://files.garden.example",
        variants={
            "original": UrlRule(url="{base_url}/{md5|slice:0:1}/{md5}.{file_ext}"),
        },
    ),
)


def new_site(root: Path) -> None:
    print("2. a booru the library has never seen")
    register_site(GARDEN, replace=True)
    write_csv(
        root / "samples" / "garden_posts-2026-01-01.csv",
        ["post_id", "hash", "rating", "labels", "ext", "votes"],
        [
            [1, f"{1:032x}", "general", "gardener_kim;tulip;sunny_day", "PNG", 8],
            [2, f"{2:032x}", "g", "rose", "jpg", 15],
            [3, f"{3:032x}", "m", "gardener_lee;rose", "png", 3],
        ],
    )
    write_csv(
        root / "samples" / "garden_tags-2026-01-01.csv",
        ["label", "kind", "uses"],
        [
            ["gardener_kim", "gardener", 4],
            ["gardener_lee", "gardener", 9],
            ["tulip", "plant", 30],
            ["rose", "plant", 25],
            ["sunny_day", "general", 60],
        ],
    )

    build_database(root)  # recognised from its posts header
    ws = Workspace(root).load_db()
    print(
        f"   recognised as {ws.site.name}; ratings "
        f"{', '.join(f'{c}={n}' for c, n in ws.site.rating_names().items())}"
    )
    print(
        f"   general posts: {ws.count(Query(ratings={'general'}))} "
        "(post 1's rating was written as a name)"
    )
    posts = ws.collect(Query())
    plan = ws.plan_download(posts, root / "out", DownloadOptions(filename="{gardener}_{id}"))
    for url, path in plan.select("url", "path").iter_rows():
        print(f"   {url}  ->  {Path(path).name}")
    for diagnostic in ws.diagnose(Query(min_fav_count=5)):
        print(f"   {diagnostic.message}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        renamed_header(Path(tmp) / "renamed")
        new_site(Path(tmp) / "garden")


if __name__ == "__main__":
    main()
