"""Sites -- the e621 profile, header changes, and a second booru end to end.

``testbooru`` is made up here and defined only in this file: other headers, four ratings,
tag categories exported by name, ISO timestamps, ``true``/``false`` booleans, no pools,
no duration, votes or parents, other export file names and its own CDN layout. It is
built, queried, named, grouped, downloaded and tagged below with no library edit -- this
file is the extensibility regression test.
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest
from pydantic import ValidationError

from boorulab import PoolQuery, Profile, Query, Workspace
from boorulab.db import BuildReport, build_database, choose_site, db_status
from boorulab.diagnostics import BlankColumnWarning
from boorulab.download import post_urls
from boorulab.errors import ConfigError, MalformedExportError, PoolsNotBuiltError
from boorulab.events import CollectingReporter
from boorulab.options import CdnLayout, DownloadOptions
from boorulab.sites import E621, SITES, detect_site, register_site
from boorulab.sites.tables import Exports, RowRule, TableSpec, column
from boorulab.sites.naming import TagAttribute
from boorulab.sites.cdn import Cdn, UrlRule
from boorulab.sites.base import Site
from boorulab.sites.parsers import SplitParser, TextParser, TimestampParser
from boorulab.template import Template

from . import fixtures
from .fake_cdn import CdnServer, FakeCdn

# --------------------------------------------------------------------- testbooru

TESTBOORU = Site(
    name="testbooru",
    title="Test Booru",
    exports=Exports(
        posts=TableSpec(
            stem="tb_posts",
            columns={
                "id": column("post_id", parse="int"),
                "created_at": column(
                    "created", parse=TimestampParser(formats=("%Y-%m-%d %H:%M:%S",))
                ),
                "md5": column("hash"),
                "tags": column("tags", parse=SplitParser()),
                "rating": column("rating", parse="rating"),
                "image_width": column("w", parse="int"),
                "image_height": column("h", parse="int"),
                "fav_count": column("favorites", parse="int"),
                "file_ext": column("extension", parse=TextParser(lower=True)),
                "file_size": column("size", parse="int"),
                "score": column("points", parse="int"),
            },
            drop_rows=RowRule(sources=("deleted",), values=("true",)),
        ),
        tags=TableSpec(
            stem="tb_tags",
            columns={
                "name": column("name", parse=TextParser(strip=False)),
                "category": column("type", parse="category"),
                "post_count": column("count", parse="int"),
            },
        ),
    ),
    ratings=(("g", "general"), ("s", "sensitive"), ("q", "questionable"), ("e", "explicit")),
    tag_categories=((0, "general"), (1, "artist"), (3, "copyright"), (4, "character"), (5, "meta")),
    tag_attributes=(
        TagAttribute(name="artist", category="artist"),
        TagAttribute(name="artists", category="artist", pick="all"),
        TagAttribute(name="character", category="character"),
        TagAttribute(name="copyright", category="copyright"),
    ),
    tag_order=("character", "artist", "general"),
    non_topical=("meta",),
    media_by_ext={"png": "image", "jpg": "image", "gif": "animation", "mp4": "video"},
    ids_follow_time=False,
    cdn=Cdn(
        base_url="https://cdn.testbooru.example",
        variants={
            "original": UrlRule(
                url="{base_url}/original/{md5|slice:0:2}/{md5|slice:2:4}/{md5}.{file_ext}"
            ),
        },
    ),
)

TB_POSTS_HEADER = [
    "post_id",
    "created",
    "hash",
    "tags",
    "rating",
    "w",
    "h",
    "favorites",
    "extension",
    "size",
    "points",
    "deleted",
]
#: Post 2's rating is written as a name; post 3 has a blank date and a blank deleted
#: flag (kept); post 4 is deleted (left out).
TB_POSTS = [
    (
        1,
        "2024-03-01T09:00:00",
        "painter_ann captain_wren sunset harbor_tales",
        "g",
        800,
        600,
        5,
        "png",
        3000,
        40,
        "false",
    ),
    (
        2,
        "2024-03-02T09:00:00",
        "painter_bo river high_resolution",
        "sensitive",
        1600,
        1200,
        9,
        "jpg",
        5000,
        25,
        "false",
    ),
    (3, "", "painter_ann painter_bo lighthouse", "q", 1024, 768, 2, "png", 2000, 60, ""),
    (4, "2024-03-04T09:00:00", "mountain", "e", 640, 480, 0, "gif", 1000, 5, "true"),
    (5, "2024-03-05T09:00:00", "captain_wren river", "g", 1920, 1080, 30, "mp4", 4000, 90, "false"),
]
TB_TAGS = [
    ("painter_ann", "artist", 40),
    ("painter_bo", "artist", 12),
    ("captain_wren", "character", 30),
    ("harbor_tales", "copyright", 50),
    ("sunset", "general", 500),
    ("river", "general", 300),
    ("lighthouse", "general", 80),
    ("mountain", "general", 200),
    ("high_resolution", "meta", 900),
]


def md5(post_id: int) -> str:
    return f"{post_id:032x}"


def write_testbooru(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / "tb_posts-2026-03-01.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(TB_POSTS_HEADER)
        for post_id, created, tags, rating, w, h, fav, ext, size, points, deleted in TB_POSTS:
            writer.writerow(
                [
                    post_id,
                    created,
                    md5(post_id),
                    tags,
                    rating,
                    w,
                    h,
                    fav,
                    ext,
                    size,
                    points,
                    deleted,
                ]
            )
    with open(directory / "tb_tags-2026-03-01.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "type", "count"])
        writer.writerows(TB_TAGS)


@pytest.fixture(scope="module")
def testbooru():
    """The synthetic site, registered for this module only."""
    register_site(TESTBOORU, replace=True)
    yield TESTBOORU
    SITES.discard("testbooru")


@pytest.fixture(scope="module")
def tb(tmp_path_factory, testbooru) -> Workspace:
    root = tmp_path_factory.mktemp("testbooru")
    write_testbooru(root / "samples")
    build_database(root)  # recognised from its posts header; no site named
    return Workspace(root).load_db()


# ------------------------------------------------------------- the e621 profile


def test_the_e621_profile_states_what_the_library_used_to_hardcode():
    """e621's own words: category 2 is contributor, rating e is explicit."""
    assert E621.category_names() == {
        0: "general",
        1: "artist",
        2: "contributor",
        3: "copyright",
        4: "character",
        5: "species",
        6: "invalid",
        7: "meta",
        8: "lore",
        255: "rating",
    }
    assert E621.rating_names() == {"s": "safe", "q": "questionable", "e": "explicit"}
    assert E621.media_by_ext == {
        "png": "image",
        "jpg": "image",
        "jpeg": "image",
        "webp": "image",
        "avif": "image",
        "gif": "animation",
        "webm": "video",
        "mp4": "video",
        "mkv": "video",
        "swf": "flash",
    }
    assert E621.tag_order == (
        "artist",
        "copyright",
        "character",
        "species",
        "general",
        "meta",
        "lore",
    )
    assert [(a.name, a.category, a.pick) for a in E621.tag_attributes] == [
        ("artist", "artist", "rarest"),
        ("artists", "artist", "all"),
        ("character", "character", "rarest"),
        ("characters", "character", "all"),
        ("copyright", "copyright", "rarest"),
        ("copyrights", "copyright", "all"),
        ("species", "species", "all"),
        ("contributor", "contributor", "rarest"),
        ("contributors", "contributor", "all"),
    ]
    # Every header of the real posts export is known: read, ruled on, or ignored.
    header = fixtures.POSTS_HEADER.split(",")
    assert E621.exports.posts.known_headers() == set(header)
    assert E621.exports.tags.known_headers() == set(fixtures.TAGS_HEADER.split(","))
    assert E621.exports.pools.known_headers() == set(fixtures.POOLS_HEADER.split(","))
    assert E621.url_rule("original").url.startswith("{base_url}/{md5|slice:0:2}")


def test_e621_urls_follow_its_cdn_shape():
    frame = pl.DataFrame(
        {
            "md5": ["d41d8cd98f00b204e9800998ecf8427e", "64a2" + "0" * 28],
            "file_ext": ["png", "webm"],
            "media_type": ["image", "video"],
        }
    )
    md5 = frame["md5"].to_list()
    assert post_urls(frame).to_list() == [
        f"https://static1.e621.net/data/{m[:2]}/{m[2:4]}/{m}.{e}"
        for m, e in zip(md5, frame["file_ext"], strict=True)
    ]
    sample = post_urls(frame, CdnLayout(variant="sample")).to_list()
    assert sample == [
        f"https://static1.e621.net/data/sample/{md5[0][:2]}/{md5[0][2:4]}/{md5[0]}.webp",
        f"https://static1.e621.net/data/sample/64/a2/{md5[1]}_480p.mp4",
    ]


def test_a_site_round_trips_through_json():
    revived = Site.from_json(E621.to_json())
    assert revived == E621 and revived.fingerprint() == E621.fingerprint()
    hooked = E621.replace(url_expr=lambda **_: pl.lit("x"))
    with pytest.raises(ConfigError, match="url_expr") as caught:
        hooked.to_json()
    assert caught.value.field_path == ("url_expr",)
    assert hooked.url_expr is not None and hooked.replace(title="t").url_expr is not None


def test_a_site_is_checked_when_it_is_defined():
    spec = E621.exports.posts
    with pytest.raises(ValidationError, match="did you mean 'tags'"):
        E621.replace(
            exports=E621.exports.model_copy(
                update={
                    "posts": spec.model_copy(
                        update={"columns": {**spec.columns, "tag": column("x")}}
                    )
                }
            )
        )
    without_md5 = {k: v for k, v in spec.columns.items() if k != "md5"}
    with pytest.raises(ValidationError, match="must declare md5"):
        E621.replace(
            exports=E621.exports.model_copy(
                update={"posts": spec.model_copy(update={"columns": without_md5})}
            )
        )
    with pytest.raises(ValidationError, match="produces list values"):
        E621.replace(
            exports=E621.exports.model_copy(
                update={
                    "posts": spec.model_copy(
                        update={
                            "columns": {**spec.columns, "score": column("score", parse="split")}
                        }
                    )
                }
            )
        )
    with pytest.raises(ValidationError, match="reserved"):
        E621.replace(tag_categories=((0, "general"), (2, "rating")))
    with pytest.raises(ValidationError, match="no tag category 'species'"):
        TESTBOORU.replace(tag_attributes=(TagAttribute(name="species", category="species"),))
    with pytest.raises(ValidationError, match="rating codes must be distinct"):
        E621.replace(ratings=(("s", "safe"), ("s", "sensible")))


def test_slice_is_a_template_filter():
    frame = pl.DataFrame({"md5": ["abcdef"], "file_ext": ["png"]})
    text = Template("{md5|slice:0:2}/{md5|slice:2:4}/{md5|slice:3}/{md5|slice:4:}", path=False)
    assert frame.select(text.expr())[0, 0] == "ab/cd/abc/ef"
    with pytest.raises(ConfigError, match="needs A:B"):
        Template("{md5|slice:4:2}")
    with pytest.raises(ConfigError, match="only a post's own columns"):
        Template("{artist}", path=False).expr()


# --------------------------------------------------------------- header changes


def rewrite(path: Path, change) -> None:
    """Rewrite an export through ``change(header, rows) -> (header, rows)``."""
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    header, body = change(rows[0], rows[1:])
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(body)


def rename_header(old: str, new: str):
    return lambda header, rows: ([new if h == old else h for h in header], rows)


def drop_column(name: str):
    def change(header, rows):
        i = header.index(name)
        return header[:i] + header[i + 1 :], [r[:i] + r[i + 1 :] for r in rows]

    return change


def posts_of(root: Path) -> pl.DataFrame:
    return pl.read_parquet(root / "db" / "posts" / "*.parquet").sort("id")


@pytest.fixture(scope="module")
def reference(tmp_path_factory) -> pl.DataFrame:
    root = tmp_path_factory.mktemp("sites_reference")
    fixtures.write_all(root / "samples")
    build_database(root)
    return posts_of(root)


def e621_exports(tmp_path: Path, change=None) -> Path:
    paths = fixtures.write_all(tmp_path / "samples")
    if change is not None:
        rewrite(paths["posts"], change)
    return tmp_path


def pack(root: Path) -> None:
    """Every export as a site publishes it: packed."""
    for plain in (root / "samples").glob("*.csv"):
        plain.with_name(plain.name + ".gz").write_bytes(gzip.compress(plain.read_bytes()))
        plain.unlink()


def test_a_renamed_header_is_named_and_is_one_line_in_the_profile(tmp_path, reference):
    root = e621_exports(tmp_path, rename_header("tag_string", "tags"))
    # Not recognised as e621 any more, and the error says what is missing.
    with pytest.raises(MalformedExportError, match="matches no registered site.*'e621'") as caught:
        build_database(root)
    # The new name was one of the first 20 headers, or it wasn't there to be seen.
    assert "columns the profile does not know: tags" in str(caught.value)
    assert "'boorulab site e621 --save'" in str(caught.value)
    with pytest.raises(MalformedExportError) as caught:
        build_database(root, site="e621")
    message = str(caught.value)
    assert "'tags' (read from 'tag_string')" in message
    assert "columns the profile does not know: tags" in message
    assert "with_columns(tags=('tag_string', 'new_name'))" in message

    renamed = E621.with_columns(tags=("tag_string", "tags"))
    reports = build_database(root, site=renamed)
    assert reports["posts"].notes["posts: tags read from"] == "tags"
    assert posts_of(root).equals(reference)


def test_a_missing_optional_column_is_blank_and_said(tmp_path, reference):
    root = e621_exports(tmp_path, drop_column("duration"))
    reports = build_database(root)
    assert reports["posts"].notes["posts: columns missing from this export, left blank"] == [
        "duration"
    ]
    built = posts_of(root)
    assert built["duration"].null_count() == built.height
    assert built.drop("duration").equals(reference.drop("duration"))

    ws = Workspace(root).load_db()
    assert "duration" in ws.blank_columns()
    [found] = [d for d in ws.diagnose(Query(min_duration=5)) if d.kind == "blank_column"]
    assert found.field_path == ("min_duration",) and "keeps every post" in found.message
    with pytest.warns(BlankColumnWarning, match="min_duration reads duration"):
        assert ws.count(Query(min_duration=5)) == ws.count(Query())


@pytest.mark.parametrize("new", ["md5_hash", "checksum"])
def test_a_missing_required_column_names_the_headers_it_may_have_now(tmp_path, new):
    root = e621_exports(tmp_path, rename_header("md5", new))
    with pytest.raises(MalformedExportError) as caught:
        build_database(root, site=E621)
    assert "'md5' (read from 'md5')" in str(caught.value)
    assert f"columns the profile does not know: {new}." in str(caught.value)


@pytest.mark.parametrize("change", ["renamed", "gone"])
def test_a_missing_deleted_column_stops_the_build(tmp_path, change):
    """Without is_deleted nothing tells the posts deleted on the site from the others. The
    build went on and kept them, with a note; the database from before is kept instead."""
    root = e621_exports(tmp_path)
    build_database(root)
    before = posts_of(root)
    without = {
        "renamed": rename_header("is_deleted", "removed"),
        "gone": drop_column("is_deleted"),
    }
    e621_exports(tmp_path, without[change])

    for site in (None, E621):  # recognised from its header, or named
        with pytest.raises(MalformedExportError, match="has no column 'is_deleted'") as caught:
            build_database(root, site=site)
        said = str(caught.value)
        # The one new header, and none of those the profile reads or ignores already.
        assert ("does not know: removed. If" in said) == (change == "renamed")
        assert "does not know" in said or change == "gone"
        assert "posts-2026-01-01.csv" in caught.value.path
        assert posts_of(root).equals(before)

    # What the message says to do: name the new header, or take the rule out.
    rule = RowRule(sources=("is_deleted", "removed"), values=("t",))
    for drop_rows, kept in ((rule, before.height), (None, before.height + 1)):
        if change == "renamed" or drop_rows is None:
            build_database(root, site=with_rule(drop_rows), force=True)
            assert posts_of(root).height == kept


def with_rule(rule: RowRule | None, table: str = "posts") -> Site:
    """e621, its ``table`` leaving out the rows ``rule`` says."""
    spec = E621.table_spec(table).model_copy(update={"drop_rows": rule})
    return E621.replace(exports=E621.exports.model_copy(update={table: spec}))


def mark_deleted(header: str, **marks: str):
    """The deleted posts' column under another name, with other marks."""

    def change(names, rows):
        i = names.index("is_deleted")
        new = [[*r[:i], marks.get(r[i], r[i]), *r[i + 1 :]] for r in rows]
        return [*names[:i], header, *names[i + 1 :]], new

    return change


@pytest.mark.parametrize("header", ["is_deleted", "deleted"])
@pytest.mark.parametrize(
    "marks, found",
    [({"t": "true", "f": "false"}, "'false', 'true'"), ({"t": "2026-01-01 10:00:00"}, "'2026-")],
    ids=["true and false", "a date"],
)
def test_marks_the_row_rule_does_not_know_stop_the_build(tmp_path, header, marks, found):
    """A site that writes true one day where it wrote t, in the same column or a renamed
    one: the deleted posts got in, and the build said that none was left out."""
    root = e621_exports(tmp_path)
    build_database(root)
    before = posts_of(root)
    e621_exports(tmp_path, mark_deleted(header, **marks))

    named = with_rule(RowRule(sources=("is_deleted", "deleted"), values=("t",), kept=("f",)))
    with pytest.raises(MalformedExportError) as caught:
        build_database(root, site=named)
    said = str(caught.value)
    assert f"has {found}" in said and f"in its column '{header}'" in said
    assert "posts-2026-01-01.csv" in caught.value.path
    assert posts_of(root).equals(before)

    known = RowRule(
        sources=("is_deleted", "deleted"),
        values=("t", marks["t"]),
        kept=("f", marks.get("f", "f")),
    )
    build_database(root, site=with_rule(known), force=True)
    assert posts_of(root).equals(before)


@pytest.mark.parametrize("kept", [False, True], ids=["deleted", "kept"])
@pytest.mark.parametrize(
    "change",
    [drop_column("is_deleted"), mark_deleted("is_deleted", t="true")],
    ids=["no column", "other marks"],
)
def test_a_refused_export_is_not_left_unpacked(tmp_path, change, kept):
    """Unpacked, e621's posts are over 6 GB. A later build reads a newer file, so it never
    cleared this one's."""
    root = e621_exports(tmp_path, change)
    pack(root)
    with pytest.raises(MalformedExportError, match="'is_deleted'"):
        build_database(root, keep_csv=kept)
    [posts] = (root / "samples").glob("posts-*.csv.gz")
    assert (root / ".work" / posts.stem).exists() == kept


def test_a_refused_build_deletes_only_what_it_unpacked_itself(tmp_path):
    """The files an earlier build was told to keep went with it."""
    root = e621_exports(tmp_path)
    pack(root)
    build_database(root, keep_csv=True)
    kept = {path.name for path in (root / ".work").glob("*.csv")}
    newer = fixtures.write_posts_csv(root / "samples" / "posts-2026-01-02.csv")
    rewrite(newer, drop_column("is_deleted"))
    pack(root)
    with pytest.raises(MalformedExportError, match="'is_deleted'"):
        build_database(root)
    assert len(kept) > 1 and {path.name for path in (root / ".work").glob("*.csv")} == kept


@pytest.mark.parametrize("kept", [False, True], ids=["deleted", "kept"])
def test_a_mark_found_late_leaves_no_parts_of_the_table(tmp_path, monkeypatch, kept):
    """The rows before it had been written by then: gigabytes of a real export's."""
    from boorulab.db import posts
    from boorulab.memory import AdaptiveBatch

    def last_marked(header, rows):
        rows[-1][header.index("is_deleted")] = "gone"
        return header, rows

    def small(budget):
        return AdaptiveBatch(budget, start_rows=4, minimum=4, maximum=4)

    monkeypatch.setattr(posts, "AdaptiveBatch", small)
    root = e621_exports(tmp_path, last_marked)
    with pytest.raises(MalformedExportError, match="has 'gone'"):
        build_database(root, keep_intermediate=kept)
    assert any((root / ".work").rglob("*.parquet")) == kept


@pytest.mark.parametrize("refused", [True, False], ids=["refused", "built"])
def test_a_stray_file_among_the_parts_stops_nothing(tmp_path, refused):
    """macOS leaves one in a folder that someone opens. The build then ended in "directory
    not empty", not in what is wrong with the export, or in a database."""
    root = e621_exports(tmp_path, drop_column("is_deleted") if refused else None)
    pack(root)
    stray = root / ".work" / "posts_stage1_parts" / ".DS_Store"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"")
    if refused:
        with pytest.raises(MalformedExportError, match="'is_deleted'"):
            build_database(root)
    else:
        assert build_database(root)["posts"].rows
    assert stray.is_file() and not list((root / ".work").glob("*.csv"))


def test_a_refused_export_that_was_given_unpacked_stays(tmp_path):
    """One kept there by an earlier ``--keep-csv``, and given by name, was not this build's
    to delete."""
    root = e621_exports(tmp_path, drop_column("is_deleted"))
    [plain] = (root / "samples").glob("posts-*.csv")
    (root / ".work").mkdir(exist_ok=True)
    given = plain.replace(root / ".work" / plain.name)
    with pytest.raises(MalformedExportError, match="'is_deleted'"):
        build_database(root, posts=given)
    assert given.is_file()


def test_what_a_row_rule_keeps_is_not_part_of_the_fingerprint():
    """Naming it changes no table, so no one is told to read their exports again."""
    rule = E621.exports.posts.drop_rows
    assert rule.kept == ("f",)
    for other, same in (({"kept": ()}, True), ({"values": ("t", "true")}, False)):
        changed = with_rule(rule.model_copy(update=other))
        assert (changed.fingerprint() == E621.fingerprint()) == same


def test_a_profile_that_can_be_built_comes_before_one_that_cannot():
    """A profile of one's own fits the file, and e621's, which fits as well, would refuse
    it for its missing row rule."""
    mine = with_rule(None).replace(name="mybooru")
    header = fixtures.POSTS_HEADER.split(",")
    assert detect_site(header, [mine, E621], default="e621").name == "e621"
    header.remove("is_deleted")
    assert detect_site(header, [mine, E621], default="e621").name == "mybooru"
    assert detect_site(header, [E621], default="e621").name == "e621"  # the build says why not


@pytest.mark.parametrize(
    "table, header, value, named, kept_as",
    [
        ("posts", "file_ext", "jpg", "md5", "md5"),
        ("tags", "category", "1", "name", "name"),
        ("pools", "category", "series", "name", "name"),
        ("tag_aliases", "status", "deleted", "antecedent_name", "antecedent"),
    ],
)
def test_a_row_rule_leaves_rows_out_of_every_table(tmp_path, table, header, value, named, kept_as):
    """It was read for the posts alone: declared for another table, every row stayed."""
    root = e621_exports(tmp_path)
    fixtures.write_aliases_csv(root / "samples" / "tag_aliases-2026-01-01.csv")
    build_database(root)

    def held() -> set[str]:
        return set((posts_of(root) if table == "posts" else pl.read_parquet(built))[kept_as])

    built = root / "db" / f"{table}.parquet"
    before = held()
    [source] = (root / "samples").glob(f"{table}-*.csv")
    with open(source, encoding="utf-8", newline="") as handle:
        marked = {row[named] for row in csv.DictReader(handle) if row[header] == value}
    assert marked & before and before - marked

    # One that names what to keep as well meets values it doesn't know.
    rule = RowRule(sources=(header,), values=(value,), kept=("never written",))
    with pytest.raises(MalformedExportError, match=f"in its column '{header}'"):
        build_database(root, site=with_rule(rule, table), force=True)
    assert held() == before

    rule = RowRule(sources=(header,), values=(value,))
    build_database(root, site=with_rule(rule, table), force=True)
    # The posts' own rule, on is_deleted, is the one replaced here.
    assert held() - {"00000000000000000000000000000006"} == before - marked


def test_reordered_columns_build_the_same_table(tmp_path, reference):
    root = e621_exports(tmp_path, lambda header, rows: (header[::-1], [r[::-1] for r in rows]))
    build_database(root)
    assert posts_of(root).equals(reference)


def test_a_header_the_site_does_not_know_is_noted(tmp_path, reference):
    def add(header, rows):
        return header + ["sparkle_level"], [r + ["3"] for r in rows]

    root = e621_exports(tmp_path, add)
    reports = build_database(root)
    assert reports["posts"].notes["posts: headers the site profile does not know (not read)"] == [
        "sparkle_level"
    ]
    assert posts_of(root).equals(reference)


def test_the_site_is_recognised_from_the_posts_header(tmp_path, testbooru):
    assert detect_site(fixtures.POSTS_HEADER.split(","), SITES).name == "e621"
    assert detect_site(TB_POSTS_HEADER, SITES).name == "testbooru"
    with pytest.raises(MalformedExportError, match="matches no registered site"):
        detect_site(["a", "b"], SITES)
    write_testbooru(tmp_path / "samples")
    assert choose_site(tmp_path).name == "testbooru"
    assert choose_site(tmp_path, "e621").name == "e621"  # named wins


# ------------------------------------------------------------- the build's record


def test_the_build_records_its_site(tb, testbooru):
    meta = BuildReport.load(tb.paths.meta)
    assert meta.site == "testbooru" and meta.site_fingerprint == testbooru.fingerprint()
    assert set(meta.blank_columns["posts"]) == {
        "source",
        "up_score",
        "down_score",
        "duration",
        "parent_id",
        "is_pending",
        "is_flagged",
    }
    status = db_status(tb.paths.root)
    assert status.site == "testbooru" and status.ready
    assert "site: testbooru" in status.lines()
    assert not tb.paths.pools.exists()


def test_a_database_from_before_sites_is_read_as_e621(tmp_path):
    fixtures.write_all(tmp_path / "samples")
    build_database(tmp_path)
    meta = json.loads((tmp_path / "db" / "build_meta.json").read_text(encoding="utf-8"))
    for key in ("site", "site_fingerprint", "blank_columns"):
        meta.pop(key)
    (tmp_path / "db" / "build_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    ws = Workspace(tmp_path).load_db()
    assert ws.site.name == "e621"
    assert any("records no site" in n for n in ws.site_notes)
    assert db_status(tmp_path).site_note.startswith("assumed")
    assert ws.count(Query(ratings={"explicit"})) == ws.count(Query(ratings={"e"}))


def test_building_as_another_site_rebuilds_everything(tmp_path, testbooru):
    fixtures.write_all(tmp_path / "samples")
    write_testbooru(tmp_path / "samples")
    build_database(tmp_path, site="e621")
    assert (tmp_path / "db" / "pools.parquet").exists()

    reporter = CollectingReporter()
    reports = build_database(tmp_path, site="testbooru", reporter=reporter)
    assert set(reports) == {"tags", "posts"}
    assert any("rebuilding everything as testbooru" in n.message for n in reporter.notes())
    assert not (tmp_path / "db" / "pools.parquet").exists()  # e621's, not answering
    # With both sites' exports present, the recorded site is kept while it fits.
    assert build_database(tmp_path) == {}
    assert BuildReport.load(tmp_path / "db" / "build_meta.json").site == "testbooru"


def test_a_workspace_refuses_a_site_it_was_not_built_as(tb):
    with pytest.raises(ConfigError, match="built as 'testbooru', not 'e621'") as caught:
        Workspace(tb.paths.root, site="e621").load_db()
    assert caught.value.field_path == ("site",)
    assert Workspace(tb.paths.root, site=TESTBOORU).load_db().site is TESTBOORU


def test_an_unregistered_site_is_named(tb, testbooru):
    SITES.discard("testbooru")
    try:
        with pytest.raises(ConfigError, match="'testbooru', which is not registered"):
            Workspace(tb.paths.root).load_db()
    finally:
        register_site(testbooru)


# -------------------------------------------------------------- testbooru, used


def test_its_rows_are_read_as_it_says(tb):
    frame = tb.collect(Query()).df.sort("id")
    assert frame["id"].to_list() == [1, 2, 3, 5]  # 4 deleted; 3's blank flag kept
    assert frame["rating"].to_list() == ["g", "s", "q", "g"]  # "sensitive" -> s
    assert frame["created_at"][2] is None  # blank, and its ids do not follow time
    assert not frame["created_at_estimated"].any()
    assert frame["media_type"].to_list() == ["image", "image", "image", "video"]
    assert frame["duration"].null_count() == 4


def test_queries_take_its_rating_names(tb):
    assert tb.count(Query(ratings={"general"})) == 2
    assert tb.count(Query(ratings={"sensitive", "q"})) == 2
    with pytest.raises(ConfigError, match="testbooru has general \\(g\\), sensitive") as caught:
        tb.count(Query(ratings={"spicy"}))
    assert caught.value.field_path == ("ratings",)
    # A query takes the site's own words only; search text may say another site's
    # (syntax.parse's rating words): e621's safe is general here.
    with pytest.raises(ConfigError, match="unknown rating 'safe'"):
        tb.count(Query(ratings={"safe"}))
    from boorulab import syntax

    assert set(syntax.parse("rating:safe", tb.site).query["ratings"]) == {"general"}
    assert not syntax.parse("rating:safe", tb.site, aliases={}).ok


def test_its_attributes_and_groupings_come_from_its_categories(tb, tmp_path):
    posts = tb.collect(Query())
    plan = tb.plan_download(
        posts, tmp_path, DownloadOptions(filename="{rating}/{artist}_{character}_{id}")
    )
    paths = dict(zip(plan["id"], plan["path"], strict=True))
    # Rarest artist: painter_bo is on 12 posts site-wide, painter_ann on 40.
    assert paths[3].endswith("/questionable/painter_bo_unknown_3.png")
    assert paths[5].endswith("/general/unknown_captain_wren_5.mp4")
    assert plan["url"][0].startswith("https://cdn.testbooru.example/original/00/00/")
    with pytest.raises(ConfigError, match="testbooru has no such tag attribute"):
        tb.plan_download(posts, tmp_path, DownloadOptions(filename="{species}_{id}"))

    assert len(tb.collect(Query().limit_per("character", 1))) <= len(posts)
    with pytest.raises(ConfigError, match="unknown grouping 'species' for testbooru") as caught:
        tb.count(Query().limit_per("species", 1))  # checked before anything is read
    assert caught.value.field_path == ("shape", 0, "group")
    with pytest.raises(ConfigError) as caught:  # and a run checks every batch first
        tb.plan(Profile(name="x", query=Query().top_percent(0.1, within="species")))
    assert caught.value.field_path == ("query", "shape", 0, "within")


def test_a_column_it_lacks_is_said_and_decides_nothing(tb):
    [found] = [d for d in tb.diagnose(Query(min_up_ratio=0.5)) if d.kind == "blank_column"]
    assert "testbooru database holds no values" in found.message
    with pytest.warns(BlankColumnWarning):  # how a script hears it
        assert tb.count(Query(min_up_ratio=0.5)) == 4


def test_pool_questions_say_it_has_no_pools(tb):
    with pytest.raises(PoolsNotBuiltError, match="testbooru has no pools export"):
        tb.count_pools(PoolQuery())


def test_a_profile_runs_through_its_cdn_and_its_tag_order(tb, tmp_path):
    cdn = FakeCdn()
    for post_id, *_rest, ext, size, _points, _deleted in TB_POSTS:
        cdn.add(f"{md5(post_id)}.{ext}", b"x" * size)
    with CdnServer(cdn) as live:
        profile = Profile(
            name="harbor",
            site="testbooru",
            output_dir=str(tmp_path),
            query=Query(ratings={"general"}),
            download=DownloadOptions(
                verify_md5=False, cdn=CdnLayout(base_url=live.base_url), concurrency=2
            ),
        )
        report = tb.run(profile)
    assert report.ok and set(report["harbor"]["download"].ids("ok")) == {1, 5}
    assert cdn.paths and all(p.startswith("/data/original/00/00/") for p in cdn.paths)
    # character, artist, general: its order; harbor_tales (copyright) is not in it.
    assert (tmp_path / "harbor" / "1.txt").read_text(encoding="utf-8") == (
        "captain wren, painter ann, sunset"
    )
    assert (tmp_path / "harbor" / "5.txt").read_text(encoding="utf-8") == ("captain wren, river")
    counts = tmp_path / "_reports" / "harbor" / "tag_counts"
    assert {p.name for p in counts.iterdir()} == {
        "tags.csv",
        "artist.csv",
        "character.csv",
        "general.csv",
    }


def test_a_profile_for_another_site_is_refused(tb):
    with pytest.raises(ConfigError, match="written for 'e621'") as caught:
        tb.plan(Profile(name="x", site="e621"))
    assert caught.value.field_path == ("site",)
    with pytest.raises(ConfigError) as caught:  # a category it does not have
        tb.plan(Profile(name="x", tag_files={"categories": ["artist", "species"]}))
    assert caught.value.field_path == ("tag_files", "categories", 1)
    revived = Profile.from_json(Profile(name="x", site="testbooru").to_json())
    assert revived.site == "testbooru"


def test_boorulab_site_describes_the_workspaces_site(tb, capsys):
    from boorulab.__main__ import main

    assert main(["site", "--root", str(tb.paths.root)]) == 0
    out = capsys.readouterr().out
    assert "site: Test Booru" in out and "g    general" in out
    assert "tags <- tags" not in out and "id <- post_id" in out
    assert "no values in this database: source, up_score" in out
    assert main(["sites"]) == 0
    assert "testbooru" in capsys.readouterr().out


# ------------------------------------------------------------------ for a GUI


def test_a_gui_can_read_and_edit_a_site(testbooru):
    """R2/R3: a site is plain data with a JSON Schema, and describes itself as rows;
    the attribute and grouping pickers follow the site."""
    from boorulab.attributes import attribute_rows
    from boorulab.shaping import grouping_rows

    schema = Site.model_json_schema()
    assert {"name", "exports", "ratings", "tag_categories", "cdn"} <= set(schema["properties"])
    assert "url_expr" not in schema["properties"]  # code, not a form field
    json.dumps(testbooru.describe())
    names = {row["name"] for row in attribute_rows(site=testbooru)}
    assert {"artist", "artists", "character", "rating"} <= names
    assert "species" not in names and "contributor" not in names
    assert "contributor" in {row["name"] for row in attribute_rows()}  # e621's
    groups = {row["name"] for row in grouping_rows(site=testbooru)}
    assert {"artist", "character", "copyright", "year"} <= groups
    assert "species" not in groups


def test_the_site_recipe_runs():
    """recipes/site_variant.py builds its own made-up exports, so it can run here --
    in its own process, since it registers a site."""
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "recipes" / "site_variant.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=root,
        env={**__import__("os").environ, "POLARS_MAX_THREADS": "2"},
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "columns the profile does not know: tags" in result.stdout
    assert "recognised as gardenbooru" in result.stdout
    assert "gardener_kim_1.png" in result.stdout


def test_the_sites_folder_adds_sites_with_their_aliases(tmp_path):
    """A user's site files: JSON as Site.to_json writes it, or a module that registers
    sites. One that does not load is said; the rest go on."""
    from boorulab.sites import SITE_FILES, SITES, get_site, load_site_folder

    folder = tmp_path / "sites"
    folder.mkdir()
    jsonbooru = E621.replace(
        name="jsonbooru", title="Jsonbooru", search_aliases={"pic": "media:image"}
    )
    (folder / "jsonbooru.json").write_text(jsonbooru.to_json(), encoding="utf-8")
    (folder / "modbooru.py").write_text(
        "from boorulab.sites import E621, register_site\n"
        "register_site(E621.replace(name='modbooru'), replace=True)\n",
        encoding="utf-8",
    )
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    (folder / "notes.txt").write_text("not a site", encoding="utf-8")
    try:
        report = {Path(r["file"]).name: r for r in load_site_folder(folder)}
        assert report["jsonbooru.json"]["sites"] == ["jsonbooru"]
        assert report["modbooru.py"]["sites"] == ["modbooru"]
        assert report["broken.json"]["error"] and "notes.txt" not in report
        assert get_site("jsonbooru").aliases()["pic"] == "media:image"
        assert SITE_FILES["jsonbooru"].endswith("jsonbooru.json")
    finally:
        for name in ("jsonbooru", "modbooru"):
            SITES.discard(name)
            SITE_FILES.pop(name, None)


def test_a_built_in_sites_profile_can_be_saved_and_changed(tmp_path):
    """The way the docs give when a site renames a column, as someone with only the
    command line takes it: the build is refused, the profile saved, a name added to it,
    and the build made without the deleted post."""
    config = tmp_path / "config"
    root = tmp_path / "ws"
    fixtures.write_all(root)
    posts = next(root.glob("posts-*.csv"))
    header, _, rows = posts.read_text(encoding="utf-8").partition("\n")
    posts.write_text(header.replace("is_deleted", "deleted") + "\n" + rows, encoding="utf-8")
    env = {**os.environ, "BOORULAB_CONFIG_DIR": str(config), "COLUMNS": "400"}

    def boorulab(*args):
        return subprocess.run(
            [sys.executable, "-m", "boorulab", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=Path(__file__).parents[1],
        )

    refused = boorulab("db", "build", "--root", str(root))
    assert refused.returncode == 2 and "drop_rows in the e621 profile" in refused.stderr
    assert "'boorulab site e621 --save' writes that profile" in refused.stderr

    saved = boorulab("site", "e621", "--save")
    assert saved.returncode == 0, saved.stderr
    path = config / "sites" / "e621.json"
    assert f"wrote {path}" in saved.stdout and Site.from_json(path.read_text("utf-8")) == E621
    profile = json.loads(path.read_text(encoding="utf-8"))
    profile["exports"]["posts"]["drop_rows"]["sources"].append("deleted")
    path.write_text(json.dumps(profile), encoding="utf-8")

    built = boorulab("db", "build", "--root", str(root))
    assert built.returncode == 0, built.stderr
    assert "11 kept in 1 parts (1 left out by deleted in ['t'])" in built.stdout + built.stderr

    # Marked otherwise one day: the build is refused again, and names the file to change.
    posts.write_text(posts.read_text(encoding="utf-8").replace(",t,", ",gone,"), encoding="utf-8")
    refused = boorulab("db", "build", "--root", str(root))
    assert refused.returncode == 2 and "has 'gone' in its column 'deleted'" in refused.stderr
    assert f"That profile is {path}" in refused.stderr

    again = boorulab("site", "e621", "--save")  # the user's file by now: never written over
    assert again.returncode == 2 and "is there already" in again.stderr
    assert json.loads(path.read_text(encoding="utf-8")) == profile


@pytest.mark.parametrize("name", ["mine.py", "mine.json"])
def test_a_site_that_has_a_file_is_not_saved_beside_it(tmp_path, monkeypatch, name):
    """The new file was said to be the site from now on, and the one that was there went on
    being it, as it is read later."""
    from boorulab.sites import SITE_FILES, load_site_folder, register_site, save_site_file

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path))
    mine = tmp_path / "sites" / name
    mine.parent.mkdir()
    code = (
        "from boorulab.sites import E621, register_site\n"
        "register_site(E621.replace(title='Mine'), replace=True)\n"
    )
    profile = E621.replace(title="Mine").to_json()
    mine.write_text(code if name.endswith(".py") else profile, encoding="utf-8")
    try:
        [loaded] = load_site_folder()
        assert loaded["sites"] == ["e621"] and SITE_FILES["e621"] == str(mine)
        with pytest.raises(ConfigError, match="is there already") as caught:
            save_site_file("e621")
        assert str(mine) in str(caught.value)
        assert list(mine.parent.glob("*")) == [mine] or not (mine.parent / "e621.json").exists()
    finally:
        register_site(E621, replace=True)
    # The site is no longer the file's, so no message sends anyone to it.
    assert "e621" not in SITE_FILES


def test_a_site_with_python_hooks_is_not_saved_as_a_file(tmp_path, monkeypatch):
    from boorulab.sites import save_site_file

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path))
    with pytest.raises(ConfigError, match="uses Python hooks"):
        save_site_file(E621.replace(name="hooked", transform_posts=lambda frame: frame))
    assert not (tmp_path / "sites").exists()


def test_site_links_render_the_page_and_the_cdn_urls():
    from boorulab.site_links import page_expr, rule_ext_expr, rule_url_expr

    frame = pl.DataFrame({"id": [7], "md5": ["ab" * 16], "file_ext": ["png"]})
    assert frame.select(page_expr(E621)).item().endswith("/7")
    assert frame.select(page_expr(E621.replace(post_page=None))).item() is None
    rule = E621.url_rule("original")
    url = frame.select(
        rule_url_expr(rule, "https://cdn.example", has_media=False, site=E621, variant="original")
    ).item()
    assert url == "https://cdn.example/ab/ab/" + "ab" * 16 + ".png"
    assert frame.select(rule_ext_expr(rule, has_media=False, site=E621)).item() == "png"
