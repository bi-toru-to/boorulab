"""Run one recipe as a person would, with nothing real behind it.

    python tests/recipe_runner.py recipes/example.py [--plan | --run]

It is run in the folder that is to be the workspace. The first run there writes a small
sample export in e621's format and builds it: 240 posts with scenery tags, twelve artists,
some videos and three pools. Every run then starts a local stand-in for the site's file
server, which has each post's file, and points e621's file addresses at it. So a recipe's
downloads, tag files and resizes are real. Any other host is refused, so nothing leaves this
computer.

``tests/test_recipes.py`` runs every recipe through this. It is a script of its own
because a recipe reads ``sys.argv``, works in the current folder and registers things.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import runpy
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.fake_cdn import CdnServer, FakeCdn  # noqa: E402
from tests.fixtures import POOLS_HEADER, POSTS_HEADER, TAGS_HEADER, _post  # noqa: E402
from tests.offline import refuse_the_network  # noqa: E402

POSTS = 240
ARTISTS = [f"artist_{letter}" for letter in "abcdefghijkl"]
SUBJECTS = ["forest", "sky", "tree", "river", "lake"]
#: Enough tags on every post for a recipe that asks for well-tagged posts.
DETAILS = [f"detail_{i:02d}" for i in range(16)]
#: (id, name, is_active, category, post ids). The first is finished, safe and about forests.
POOLS = [
    (
        1,
        "The_Forest_Walk",
        "f",
        "series",
        [p for p in range(1, POSTS + 1) if p % 5 == 0 and p % 11][:12],
    ),
    (2, "Knight_and_Cat", "t", "series", list(range(1, 15))),
    (3, "Sky_Studies", "f", "collection", list(range(30, 40))),
]


def png(width: int, height: int, shade: int) -> bytes:
    """A real PNG of one colour, a few kilobytes whatever its size."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + bytes([shade % 256, shade * 7 % 256, shade * 13 % 256]) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height, 9))
        + chunk(b"IEND", b"")
    )


def write_sample(root: Path) -> None:
    """The exports under ``root/samples``, and each post's file in ``root/files.json``."""
    samples = root / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    rows: list[str] = []
    counts: dict[str, int] = {}
    for pid in range(1, POSTS + 1):
        video = pid % 10 == 0
        artist = ARTISTS[int((pid % 60) ** 0.5)]  # some artists have many posts, some few
        tags = {SUBJECTS[pid % 5], SUBJECTS[pid // 5 % 5], artist, "hi_res", *DETAILS}
        if video or pid % 7 == 0:
            tags.add("animated")
        if pid % 23 == 0:
            tags.add("comic")
        for tag in tags:
            counts[tag] = counts.get(tag, 0) + 1
        body = b"webm" + bytes([pid]) * 2000 if video else png(1600, 1200, pid)
        md5 = hashlib.md5(body).hexdigest()  # noqa: S324 -- the name of a file, as the site names it
        ext = "webm" if video else "png"
        files[f"{md5}.{ext}"] = body.hex()
        rows.append(
            _post(
                id=pid,
                created_at=f"{2019 + pid % 7}-0{1 + pid % 9}-1{pid % 9} 10:00:00.123456",
                md5=md5,
                source="",
                rating="s" if pid % 11 else "q",
                width="1600",
                height="1200",
                tags=" ".join(sorted(tags)),
                fav=str(pid),
                ext=ext,
                size=str(len(body)),
                description="",
                duration="12.5" if video else "",
                score=str(100 + pid * 3),
                up=str(100 + pid * 3),
                down="0",
            )
        )

    def write(stem: str, header: str, lines: list[str]) -> None:
        path = samples / f"{stem}-2026-01-01.csv.gz"
        with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
            handle.write(header + "\n" + "\n".join(lines) + "\n")

    write("posts", POSTS_HEADER, rows)
    stamps = "2019-01-01 00:00:00.1,2026-01-01 00:00:00.1,f"
    write(
        "tags",
        TAGS_HEADER,
        [
            f"{number},{name},{1 if name.startswith('artist_') else 7 if name == 'hi_res' else 0},"
            f"{count},{stamps}"
            for number, (name, count) in enumerate(sorted(counts.items()), start=100)
        ],
    )
    write(
        "pools",
        POOLS_HEADER,
        [
            f"{number},{name},2020-01-01 10:00:00.9,2020-06-01 10:00:00.6,7,A short one.,"
            f'{active},{category},"{{{",".join(map(str, ids))}}}"'
            for number, name, active, category, ids in POOLS
        ],
    )
    (root / "files.json").write_text(json.dumps(files), encoding="utf-8")


def main() -> None:
    from boorulab import E621, register_site
    from boorulab.db import build_database

    refuse_the_network()  # only the stand-in below may be reached
    root = Path.cwd()
    if not (root / "files.json").exists():
        write_sample(root)
        build_database(root)
    cdn = FakeCdn()
    for name, body in json.loads((root / "files.json").read_text(encoding="utf-8")).items():
        cdn.add(name, bytes.fromhex(body))
    with CdnServer(cdn) as live:
        here = E621.cdn.model_copy(update={"base_url": live.base_url})
        register_site(E621.model_copy(update={"cdn": here}), replace=True)
        recipe = Path(sys.argv[1]).resolve()
        sys.argv = [str(recipe), *sys.argv[2:]]
        sys.path.insert(0, str(recipe.parent))  # as `python recipes/x.py` does
        runpy.run_path(str(recipe), run_name="__main__")


if __name__ == "__main__":
    main()
