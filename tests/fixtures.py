"""Hand-written export fixtures.

Written by hand rather than sampled from the real export, for two reasons: the real
corpus is adult and this file is committed, and a hand-built fixture can be aimed at
one specific edge case and stays stable while the real database changes weekly.

Every row here exists to exercise something the real data actually does:

* a ``description`` spanning several lines inside one quoted field, with a blank line
  and an embedded ``"`` -- in the real export this inflates the physical line count by
  roughly 50%
* a blank ``created_at``, in the middle of the id range and at both ends
* a blank ``is_deleted``, which an ``== 'f'`` filter would silently discard
* tags containing regex metacharacters (``16:9``, ``3d_(artwork)``)
* an extension a hardcoded list of formats would not know (``webp``), and one no
  media mapping covers at all
* ``down_score`` negative, zero, and positive (the real export has 18 positive rows)
* a score that is not ``up_score + down_score``, which holds for only 76% of real rows
* fractional-second widths of 2, 3, 5 and 6 digits
* a video with real dimensions *and* a duration, so area and duration compose
"""

from __future__ import annotations

from pathlib import Path

POSTS_HEADER = (
    "id,uploader_id,created_at,md5,source,rating,image_width,image_height,"
    "tag_string,locked_tags,fav_count,file_ext,parent_id,change_seq,approver_id,"
    "file_size,comment_count,description,duration,updated_at,is_deleted,is_pending,"
    "is_flagged,score,up_score,down_score,is_rating_locked,is_status_locked,"
    "is_note_locked,bg_color,last_noted_at,last_commented_at"
)

TAGS_HEADER = "id,name,category,post_count,created_at,updated_at,is_locked"

POOLS_HEADER = "id,name,created_at,updated_at,creator_id,description,is_active,category,post_ids"


def _post(
    *,
    id: int,
    created_at: str,
    md5: str,
    source: str,
    rating: str,
    width: str,
    height: str,
    tags: str,
    fav: str,
    ext: str,
    size: str,
    description: str,
    duration: str = "",
    deleted: str = "f",
    score: str = "10",
    up: str = "10",
    down: str = "0",
    parent: str = "",
    pending: str = "f",
    flagged: str = "f",
) -> str:
    def quote(value: str) -> str:
        if any(c in value for c in ',"\n'):
            return '"' + value.replace('"', '""') + '"'
        return value

    fields = [
        str(id),
        "42",
        created_at,
        md5,
        quote(source),
        rating,
        width,
        height,
        quote(tags),
        "",
        fav,
        ext,
        parent,
        "1000",
        "7",
        size,
        "0",
        quote(description),
        duration,
        "2026-01-01 00:00:00.123456",
        deleted,
        pending,
        flagged,
        score,
        up,
        down,
        "f",
        "f",
        "f",
        "",
        "",
        "2026-01-02 03:04:05.17133",
    ]
    return ",".join(fields)


#: A description spanning four physical lines, with a blank line and an escaped quote.
_MULTILINE_DESCRIPTION = (
    "A short note.\n"
    "\n"
    'It continues here, and mentions a "quoted" phrase,\n'
    "plus a trailing comma, like so."
)

POSTS_ROWS = [
    # 1: ordinary image, six fractional digits.
    _post(
        id=1,
        created_at="2020-01-01 10:00:00.123456",
        md5="0" * 31 + "1",
        source="https://example.invalid/a",
        rating="s",
        width="1920",
        height="1080",
        tags="cat solo outdoors",
        fav="12",
        ext="jpg",
        size="120000",
        description="A cat outdoors.",
        score="30",
        up="32",
        down="-2",
    ),
    # 2: multi-line description; two fractional digits; tags with metacharacters.
    _post(
        id=2,
        created_at="2020-02-01 11:00:00.12",
        md5="0" * 31 + "2",
        source="https://example.invalid/b\nhttps://example.invalid/b2",
        rating="q",
        width="800",
        height="600",
        tags="dog solo 16:9 3d_(artwork)",
        fav="3",
        ext="png",
        size="90000",
        description=_MULTILINE_DESCRIPTION,
        score="5",
        up="6",
        down="-1",
    ),
    # 3: BLANK created_at in the middle of the id range -> interpolated.
    _post(
        id=3,
        created_at="",
        md5="0" * 31 + "3",
        source="",
        rating="s",
        width="1000",
        height="1000",
        tags="cat comic",
        fav="0",
        ext="webp",
        size="50000",
        description="",
        score="1",
        up="1",
        down="0",
    ),
    # 4: video with real dimensions AND a duration; three fractional digits.
    _post(
        id=4,
        created_at="2020-04-01 09:30:00.617",
        md5="0" * 31 + "4",
        source="https://example.invalid/d",
        rating="s",
        width="1920",
        height="1080",
        tags="animation landscape",
        fav="50",
        ext="webm",
        size="24694299",
        description="A short clip.",
        duration="41.005",
        score="62",
        up="66",
        down="-4",
    ),
    # 5: BLANK is_deleted -- an '== f' filter would drop this row entirely.
    _post(
        id=5,
        created_at="2020-05-01 08:00:00.12345",
        md5="0" * 31 + "5",
        source="",
        rating="s",
        width="640",
        height="480",
        tags="dog",
        fav="1",
        ext="jpg",
        size="30000",
        description="",
        deleted="",
        score="2",
        up="2",
        down="0",
    ),
    # 6: genuinely deleted -- must NOT reach the parquet.
    _post(
        id=6,
        created_at="2020-06-01 08:00:00.123456",
        md5="0" * 31 + "6",
        source="",
        rating="e",
        width="100",
        height="100",
        tags="cat",
        fav="0",
        ext="jpg",
        size="1000",
        description="",
        deleted="t",
        score="0",
        up="0",
        down="0",
    ),
    # 7: score != up + down, and no vote breakdown at all -> null up-ratio.
    _post(
        id=7,
        created_at="2020-07-01 08:00:00.123456",
        md5="0" * 31 + "7",
        source="",
        rating="s",
        width="2000",
        height="1000",
        tags="landscape outdoors",
        fav="9",
        ext="jpg",
        size="200000",
        description="",
        score="17",
        up="0",
        down="0",
    ),
    # 8: down_score POSITIVE (the real export has 18 such rows).
    _post(
        id=8,
        created_at="2020-08-01 08:00:00.123456",
        md5="0" * 31 + "8",
        source="",
        rating="s",
        width="500",
        height="500",
        tags="cat",
        fav="2",
        ext="png",
        size="40000",
        description="",
        score="4",
        up="6",
        down="2",
    ),
    # 9: extension with no media mapping -> media_type 'other', must not fail.
    _post(
        id=9,
        created_at="2020-09-01 08:00:00.123456",
        md5="0" * 31 + "9",
        source="",
        rating="s",
        width="",
        height="",
        tags="comic",
        fav="0",
        ext="zzz",
        size="10",
        description="",
        score="1",
        up="1",
        down="0",
    ),
    # 10: blank dimensions and a parent; flash.
    _post(
        id=10,
        created_at="2020-10-01 08:00:00.123456",
        md5="0" * 30 + "10",
        source="",
        rating="s",
        width="",
        height="",
        tags="animation",
        fav="0",
        ext="swf",
        size="5000",
        description="",
        parent="1",
        score="3",
        up="3",
        down="0",
    ),
    # 11: BLANK created_at at the END of the id range -> forward-filled, not left null.
    _post(
        id=11,
        created_at="",
        md5="0" * 30 + "11",
        source="",
        rating="s",
        width="300",
        height="300",
        tags="dog solo",
        fav="0",
        ext="jpg",
        size="7000",
        description="",
        score="8",
        up="8",
        down="0",
    ),
    # 12: carries the U+3000-suffixed tag and a non-ASCII tag verbatim.
    _post(
        id=12,
        created_at="2020-12-01 08:00:00.123456",
        md5="0" * 30 + "12",
        source="",
        rating="s",
        width="400",
        height="400",
        tags="cat solo　 ゴジラ",
        fav="0",
        ext="png",
        size="8000",
        description="",
        score="6",
        up="6",
        down="0",
    ),
]

#: name, category, post_count. Categories are e621's codes (boorulab.sites.e621).
TAGS_ROWS = [
    ("cat", 5, 400),
    ("dog", 5, 300),
    ("solo", 0, 900),
    ("outdoors", 0, 250),
    ("landscape", 0, 120),
    ("comic", 7, 60),
    ("animation", 7, 45),
    ("16:9", 7, 30),
    ("3d_(artwork)", 7, 20),
    ("artist_alpha", 1, 15),
    ("artist_beta", 1, 12),
    ("unused_tag", 0, 0),
    # Two names that are distinct in the export but collide if either is stripped.
    # In the real tags export 76 names carry a leading or trailing U+3000
    # (ideographic space) and 57 of them collide with an existing name this way --
    # 'blush' with 1,305,998 posts against 'blush　' with none. Names must be
    # kept verbatim: a post's tag_string splits on the ASCII space only, so its
    # tokens keep the U+3000 and would not resolve against a stripped vocabulary.
    ("solo　", 0, 0),
    # A non-ASCII name, which also exercises UTF-8 handling on a cp1252 console.
    ("ゴジラ", 4, 8),
]

POOLS_ROWS = [
    (
        1,
        "Cat_Comic_by_Alpha/Volume_One",
        "2020-01-01 10:00:00.962318",
        "2020-06-01 10:00:00.617",
        7,
        "A short comic.",
        "t",
        "series",
        "{1,2,3}",
    ),
    (
        2,
        "Dog_Collection",
        "2020-02-01 10:00:00.123456",
        "2020-07-01 10:00:00.123",
        8,
        "A collection.\n\nWith a multi-line description.",
        "f",
        "collection",
        "{5,11}",
    ),
    (3, "Empty_Pool", "2020-03-01 10:00:00.1", "2020-03-01 10:00:00.1", 9, "", "t", "series", "{}"),
    (
        4,
        "Mixed_Pool",
        "2020-04-01 10:00:00.12",
        "2020-04-01 10:00:00.12",
        7,
        "References a deleted post.",
        "t",
        "series",
        "{1,6,999}",
    ),
]


# --------------------------------------------------------------- multi-label artists
#
# A separate export, because none of the posts above carries an artist tag: an
# artist-grouping test on those passes without ever reaching the multi-label code,
# exercising only the "ungrouped" path. Kept apart from POSTS_ROWS so no other test's
# counts move.
#
# The shape reproduces what real data does to multi-label grouping. `posting_policy` is
# an artist-category tag that is not an artist -- the real export's `conditional_dnp`
# -- and it is the commonest "artist" here, so commonest-wins crediting drops
# `artist_gamma` entirely while rarest-wins keeps every real artist. One post credits
# two real artists, and two posts carry no artist at all.

ARTIST_TAG_ROWS = TAGS_ROWS + [
    ("artist_gamma", 1, 50),
    ("posting_policy", 1, 5000),
    ("tree", 0, 800),
]

#: (id, score, tags). Within this selection: posting_policy 6, artist_alpha 5,
#: artist_beta 3, artist_gamma 3.
_ARTIST_POSTS = [
    (201, 50, "artist_alpha tree"),
    (202, 40, "artist_alpha tree"),
    (203, 30, "artist_alpha"),
    (204, 20, "artist_alpha"),
    (205, 60, "artist_alpha artist_beta tree"),  # a collaboration
    (206, 45, "artist_beta posting_policy"),
    (207, 35, "artist_beta posting_policy tree"),
    (208, 25, "artist_gamma posting_policy"),
    (209, 15, "artist_gamma posting_policy tree"),
    (210, 5, "artist_gamma posting_policy"),
    (211, 55, "posting_policy tree"),
    (212, 10, "tree"),  # no artist
    (213, 8, "solo"),  # no artist
]

ARTIST_POSTS_ROWS = [
    _post(
        id=post_id,
        created_at=f"2021-01-{post_id - 200:02d} 12:00:00.123456",
        md5=f"{post_id:032x}",
        source="",
        rating="s",
        width="800",
        height="600",
        tags=tags,
        fav="1",
        ext="png",
        size="50000",
        description="",
        score=str(score),
        up=str(score),
        down="0",
    )
    for post_id, score, tags in _ARTIST_POSTS
]


def write_artist_exports(directory: Path) -> dict[str, Path]:
    """Exports whose posts exercise multi-label artist grouping for real."""
    directory.mkdir(parents=True, exist_ok=True)
    posts = directory / "posts-2026-01-01.csv"
    posts.write_text(POSTS_HEADER + "\n" + "\n".join(ARTIST_POSTS_ROWS) + "\n", encoding="utf-8")
    tags = directory / "tags-2026-01-01.csv"
    lines = [TAGS_HEADER]
    for i, (name, category, count) in enumerate(ARTIST_TAG_ROWS, start=100):
        lines.append(
            f"{i},{name},{category},{count},2019-01-01 00:00:00.123456,2026-01-01 00:00:00.1,f"
        )
    tags.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"posts": posts, "tags": tags}


def write_posts_csv(path: Path) -> Path:
    path.write_text(POSTS_HEADER + "\n" + "\n".join(POSTS_ROWS) + "\n", encoding="utf-8")
    return path


def blank_sizes(path: Path, only: set[int] | None = None) -> Path:
    """The posts export ``path`` with no file size for the posts ``only``, or for any, as
    from a site that gives none."""
    import csv

    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        if only is None or int(row["id"]) in only:
            row["file_size"] = ""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_tags_csv(path: Path) -> Path:
    lines = [TAGS_HEADER]
    for i, (name, category, count) in enumerate(TAGS_ROWS, start=100):
        lines.append(
            f"{i},{name},{category},{count},2019-01-01 00:00:00.123456,2026-01-01 00:00:00.1,f"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_pools_csv(path: Path) -> Path:
    lines = [POOLS_HEADER]
    for row in POOLS_ROWS:
        pid, name, created, updated, creator, desc, active, category, ids = row
        quoted_desc = '"' + desc.replace('"', '""') + '"' if desc else ""
        lines.append(
            f'{pid},{name},{created},{updated},{creator},{quoted_desc},{active},{category},"{ids}"'
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


ALIASES_HEADER = (
    "id,antecedent_name,consequent_name,created_at,status,forum_post_id,"
    "forum_topic_id,reason,updated_at,creator_id,approver_id,post_count,down_votes,"
    "meh_votes,up_votes"
)

#: (id, old name, new name, status, reason). Every status the real export holds, an
#: old name the tags export still lists (unused_tag, with no posts), and an alias to a
#: tag the vocabulary lacks -- which must not turn a typo into a different name.
ALIAS_ROWS = [
    (1, "kitty", "cat", "active", ""),
    (2, "puppy", "dog", "active", "Plural\nand informal forms"),
    (3, "unused_tag", "landscape", "active", ""),
    (4, "scenery", "landscape", "pending", ""),
    (5, "doggo", "dog", "deleted", ""),
    (6, "old_name", "missing_target", "active", ""),
]


def write_aliases_csv(path: Path) -> Path:
    lines = [ALIASES_HEADER]
    for alias_id, old, new, status, reason in ALIAS_ROWS:
        quoted = '"' + reason.replace('"', '""') + '"' if reason else ""
        lines.append(
            f"{alias_id},{old},{new},2020-01-01 00:00:00.1,{status},,,{quoted},,1,,10,0,0,0"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_all(directory: Path) -> dict[str, Path]:
    """Write all three fixture exports into a directory."""
    directory.mkdir(parents=True, exist_ok=True)
    return {
        "posts": write_posts_csv(directory / "posts-2026-01-01.csv"),
        "tags": write_tags_csv(directory / "tags-2026-01-01.csv"),
        "pools": write_pools_csv(directory / "pools-2026-01-01.csv"),
    }


def write_all_gz(directory: Path) -> dict[str, Path]:
    """Same fixtures, gzipped, to exercise the decompression path."""
    import gzip
    import shutil

    plain = write_all(directory)
    out: dict[str, Path] = {}
    for kind, path in plain.items():
        target = path.with_suffix(path.suffix + ".gz")
        with open(path, "rb") as src, gzip.open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        path.unlink()
        out[kind] = target
    return out


#: Posts that must survive the build (id 6 is deleted and must not).
EXPECTED_POST_IDS = {1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12}


#: The README's Quick start, as written, needs a vocabulary its examples name: forest,
#: river, night, waterfall, and sky for the starter template's second batch. Scenery only,
#: two artists, every post rated safe; scores spread so `--min-score 50` keeps some.
QUICKSTART_TAGS = [
    ("forest", 0, 9),
    ("river", 0, 7),
    ("night", 0, 3),
    ("waterfall", 0, 4),
    ("lake", 0, 3),
    ("mountain", 0, 4),
    ("tree", 0, 8),
    ("landscape", 0, 10),
    ("sky", 0, 2),
    ("artist_alpha", 1, 6),
    ("artist_beta", 1, 6),
]

#: (id, tags, score) -- the README's step 4 query keeps 5 of these, its step 5 save 6.
QUICKSTART_POSTS = [
    (1, "forest river tree landscape artist_alpha", 120),
    (2, "forest river night landscape artist_alpha", 90),
    (3, "forest river waterfall tree artist_beta", 75),
    (4, "forest river tree artist_beta", 55),
    (5, "forest river waterfall landscape artist_alpha", 40),
    (6, "forest tree mountain landscape sky artist_beta", 200),
    (7, "river waterfall mountain landscape artist_alpha", 65),
    (8, "forest night lake tree artist_beta", 30),
    (9, "forest river lake landscape sky artist_alpha", 250),
    (10, "forest river waterfall mountain landscape artist_beta", 60),
    (11, "lake mountain night tree landscape artist_alpha", 15),
    (12, "forest tree landscape artist_beta", 5),
]


def write_quickstart_exports(directory: Path) -> dict[str, Path]:
    """Exports in e621's format, gzipped and named as its downloads are, for the README's
    Quick start: what its step 1 has the reader download by hand."""
    import gzip
    import hashlib

    directory.mkdir(parents=True, exist_ok=True)
    rows = [
        _post(
            id=pid,
            created_at=f"2025-0{1 + pid % 9}-1{pid % 9} 10:00:00.123456",
            md5=hashlib.md5(f"quickstart-{pid}".encode()).hexdigest(),  # noqa: S324 -- a fake hash
            source="",
            rating="s",
            width="1600",
            height="1200",
            tags=tags,
            fav=str(score // 2),
            ext="png",
            size=str(400_000 + pid * 1000),
            description="",
            score=str(score),
            up=str(score),
            down="0",
        )
        for pid, tags, score in QUICKSTART_POSTS
    ]
    posts = directory / "posts-2026-01-01.csv.gz"
    with gzip.open(posts, "wt", encoding="utf-8", newline="") as f:
        f.write(POSTS_HEADER + "\n" + "\n".join(rows) + "\n")
    tags_path = directory / "tags-2026-01-01.csv.gz"
    with gzip.open(tags_path, "wt", encoding="utf-8", newline="") as f:
        f.write(TAGS_HEADER + "\n")
        for i, (name, category, count) in enumerate(QUICKSTART_TAGS, start=100):
            f.write(
                f"{i},{name},{category},{count},2019-01-01 00:00:00.1,2026-01-01 00:00:00.1,f\n"
            )
    return {"posts": posts, "tags": tags_path}


#: Three sites that partly overlap, for saving what a several-site grid shows. Pictures
#: are letters A to H (an md5 each); each site numbers its own posts from 1, so the same
#: id is a different picture on each site. E is on all three, D on "one" and "two", G on
#: "two" and "three"; the rest on one site only. SFW scenery; dates distinct, so the
#: merged order is fixed. (site, id, picture, tags, score, day of January 2025)
OVERLAP_POSTS = [
    ("one", 1, "A", "forest river", 50, 1),
    ("one", 2, "B", "forest", 40, 3),
    ("one", 3, "C", "river lake", 30, 5),
    ("one", 4, "D", "forest lake", 20, 7),
    ("one", 5, "E", "forest river lake", 10, 9),
    ("two", 1, "D", "forest lake", 25, 8),
    ("two", 2, "E", "forest river lake", 15, 10),
    ("two", 3, "F", "river", 35, 11),
    ("two", 4, "G", "forest", 45, 13),
    ("three", 1, "E", "forest river", 5, 12),
    ("three", 2, "G", "forest", 55, 14),
    ("three", 3, "H", "lake", 60, 15),
]
OVERLAP_TAGS = [("forest", 0, 7), ("river", 0, 6), ("lake", 0, 6)]


def overlap_body(picture: str) -> bytes:
    """A picture's file in the overlap fixture: its letter, repeated to its size."""
    return picture.encode() * (400_000 + ord(picture))


def overlap_md5(picture: str) -> str:
    """The md5 of a picture's file: real, so a download can check it."""
    import hashlib

    return hashlib.md5(overlap_body(picture)).hexdigest()  # noqa: S324 -- the site's own check


def write_overlap_exports(
    directory: Path, site: str, posts: list | None = None, tags: list | None = None
) -> dict[str, Path]:
    """One site's exports of :data:`OVERLAP_POSTS`, in e621's format -- or of ``posts``
    and ``tags``, rows of the same shape, whose pictures are names with no file behind
    them (the md5 is the name's)."""
    import hashlib

    directory.mkdir(parents=True, exist_ok=True)
    if posts is None:
        md5, size = overlap_md5, lambda picture: len(overlap_body(picture))
    else:
        md5 = lambda picture: hashlib.md5(picture.encode()).hexdigest()  # noqa: E731, S324
        size = lambda picture: 1000 + len(picture)  # noqa: E731
    rows = [
        _post(
            id=pid,
            created_at=f"2025-01-{day:02d} 10:00:00.123456",
            md5=md5(picture),
            source="",
            rating="s",
            width="1600",
            height="1200",
            tags=words,
            fav=str(score // 2),
            ext="png",
            size=str(size(picture)),
            description="",
            score=str(score),
            up=str(score),
            down="0",
        )
        for name, pid, picture, words, score, day in (OVERLAP_POSTS if posts is None else posts)
        if name == site
    ]
    posts = directory / "posts-2026-01-01.csv"
    posts.write_text(POSTS_HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    tags_path = directory / "tags-2026-01-01.csv"
    lines = [TAGS_HEADER] + [
        f"{i},{name},{category},{count},2019-01-01 00:00:00.1,2026-01-01 00:00:00.1,f"
        for i, (name, category, count) in enumerate(
            OVERLAP_TAGS if tags is None else tags, start=100
        )
    ]
    tags_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"posts": posts, "tags": tags_path}
