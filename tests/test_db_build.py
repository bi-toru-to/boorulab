"""The database build.

The important ones are the regressions for the two silent-data-loss bugs -- embedded
newlines corrupting row boundaries, and blank cells deleting rows -- plus the check
that categorical domains come from the data rather than from a hardcoded list.
"""

from __future__ import annotations


import gzip
import re
import shutil
from pathlib import Path

import polars as pl
import pytest

from boorulab.db import build_database
from boorulab.db.resolve import db_status, resolve_db_files
from boorulab.db.common import count_physical_lines
from boorulab.db.tags import TagVocab
from boorulab.errors import DbNotFoundError, MalformedExportError
from boorulab.events import CollectingReporter, Note
from boorulab.paths import DbPaths
from boorulab.sites import E621

from . import fixtures


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> tuple[DbPaths, dict]:
    """Build the database once from the hand-written fixtures."""
    root = tmp_path_factory.mktemp("workspace")
    fixtures.write_all(root / "samples")
    reporter = CollectingReporter()
    reports = build_database(root, reporter=reporter)
    return DbPaths.of(root), {"reports": reports, "reporter": reporter}


@pytest.fixture(scope="module")
def posts(built) -> pl.DataFrame:
    paths, _ = built
    return pl.read_parquet(paths.posts_glob)


@pytest.fixture(scope="module")
def vocab(built) -> TagVocab:
    paths, _ = built
    return TagVocab.load(paths.tags)


# ----------------------------------------------------------------- parse correctness


def test_multiline_descriptions_do_not_break_row_boundaries(built, posts):
    """The regression test for the reported breakage.

    The fixture's multi-line quoted description inflates the physical line count. If
    the parser mishandled it, rows would split and every column after the break would
    shift -- which the md5 canary detects.
    """
    paths, extra = built
    report = extra["reports"]["posts"]

    assert posts.height == len(fixtures.EXPECTED_POST_IDS)
    assert report.canary_bad_md5 == 0, "row boundaries broke"
    assert posts.select(pl.col("md5").str.contains(r"^[0-9a-f]{32}$").all()).item()

    # The fixture really does contain more physical lines than rows, so the test is
    # exercising the hazard rather than trivially passing.
    assert report.physical_lines > report.rows + 1


def test_no_string_column_contains_a_newline(posts):
    """After ingest nothing downstream can trip over an embedded newline."""
    for name, dtype in posts.schema.items():
        if dtype == pl.String:
            assert not posts.select(pl.col(name).str.contains("\n").any()).item(), name
        elif dtype == pl.List(pl.String):
            assert not posts.select(
                pl.col(name).list.eval(pl.element().str.contains("\n")).list.any().any()
            ).item(), name


def test_source_is_split_into_a_list(posts):
    row = posts.filter(pl.col("id") == 2)
    assert row["source"].to_list()[0] == [
        "https://example.invalid/b",
        "https://example.invalid/b2",
    ]
    # A blank source becomes an empty list, not [""] or [null].
    assert posts.filter(pl.col("id") == 3)["source"].to_list()[0] == []


def test_gzipped_exports_build_identically(tmp_path):
    root = tmp_path / "gz"
    fixtures.write_all_gz(root / "samples")
    build_database(root)
    frame = pl.read_parquet(DbPaths.of(root).posts_glob)
    assert set(frame["id"].to_list()) == fixtures.EXPECTED_POST_IDS


# --------------------------------------------------------------- silent data loss


def test_blank_is_deleted_does_not_delete_the_row(posts):
    """Post 5 has a blank is_deleted.

    Filtering ``is_deleted == 'f'`` would lose it: under three-valued logic a blank
    compares as null and the row vanishes from the parquet, where no later policy can
    recover it. Filtering ``!= 't'`` keeps it.
    """
    assert 5 in posts["id"].to_list()


def test_genuinely_deleted_posts_are_still_excluded(posts):
    assert 6 not in posts["id"].to_list()


def test_blank_created_at_is_interpolated_between_neighbours(posts):
    """Post 3 sits between posts 2 and 4, so its date must land between theirs."""
    rows = {r["id"]: r for r in posts.sort("id").to_dicts()}
    assert rows[2]["created_at"] < rows[3]["created_at"] < rows[4]["created_at"]
    assert rows[3]["created_at_estimated"] is True
    assert rows[1]["created_at_estimated"] is False


def test_blank_created_at_at_the_end_is_clamped_not_left_null(posts):
    """Post 11 is last by id, so it has no later neighbour to interpolate towards."""
    rows = {r["id"]: r for r in posts.sort("id").to_dicts()}
    assert rows[11]["created_at"] is not None
    assert rows[11]["created_at_estimated"] is True
    assert rows[11]["created_at"] >= rows[10]["created_at"]


def test_estimated_flag_is_set_for_exactly_the_blank_rows(posts):
    estimated = set(posts.filter(pl.col("created_at_estimated"))["id"].to_list())
    assert estimated == {3, 11}


def test_no_created_at_survives_as_null(posts):
    assert posts.select(pl.col("created_at").is_null().sum()).item() == 0


# ------------------------------------------------------- domains from data, not spec


def test_file_ext_domain_comes_from_the_data(built):
    """webp is present and zzz is unmapped; a hardcoded enum would have failed.

    Confirmed against the full real export, which contains png, jpg, webm, gif, swf,
    **mp4 and webp**. A hardcoded list of [png, jpg, gif, webm, swf] would raise on
    the mp4 and webp rows and fail the entire 5.9-million-row build. Deriving the domain from the data is what makes the build
    survive an export that gains a format.
    """
    _, extra = built
    observed = set(extra["reports"]["posts"].domains["file_ext"])
    assert {"jpg", "png", "webp", "webm", "swf", "zzz"} <= observed


def test_unmapped_extension_becomes_other_rather_than_failing(posts):
    row = posts.filter(pl.col("id") == 9)
    assert row["file_ext"].to_list() == ["zzz"]
    assert row["media_type"].to_list() == ["other"]
    assert "zzz" not in E621.media_by_ext


@pytest.mark.parametrize(
    "post_id, media",
    [(1, "image"), (3, "image"), (4, "video"), (9, "other"), (10, "flash")],
)
def test_media_type_is_derived_from_extension(posts, post_id, media):
    assert posts.filter(pl.col("id") == post_id)["media_type"].to_list() == [media]


def test_video_keeps_both_dimensions_and_duration(posts):
    """Area and duration compose on video; one does not substitute for the other."""
    row = posts.filter(pl.col("id") == 4).to_dicts()[0]
    assert row["image_width"] == 1920 and row["image_height"] == 1080
    assert row["duration"] == pytest.approx(41.005, rel=1e-4)
    assert posts.filter(pl.col("id") == 1)["duration"].to_list() == [None]


# --------------------------------------------------------------------- typing / casts


def test_timestamps_parse_at_every_fractional_width(posts):
    """Widths of 2, 3, 5 and 6 digits all appear in the fixture and in the real export."""
    assert posts.select(pl.col("created_at").is_null().sum()).item() == 0
    assert posts.schema["created_at"] == pl.Datetime("us")


def test_booleans_parse_from_t_f_and_blank(posts):
    assert posts.schema["is_pending"] == pl.Boolean
    assert posts.filter(pl.col("id") == 1)["is_pending"].to_list() == [False]


def test_narrow_dtypes(posts):
    assert posts.schema["id"] == pl.UInt32
    assert posts.schema["score"] == pl.Int32
    assert posts.schema["fav_count"] == pl.UInt32
    assert posts.schema["file_size"] == pl.UInt32
    assert posts.schema["duration"] == pl.Float32
    assert posts.schema["tags"] == pl.List(pl.UInt32)


def test_blank_numeric_cells_stay_null_rather_than_becoming_zero(posts):
    """A zero width is a real claim; a blank one is the absence of a claim."""
    row = posts.filter(pl.col("id") == 9).to_dicts()[0]
    assert row["image_width"] is None
    assert row["image_height"] is None
    assert posts.filter(pl.col("id") == 1).to_dicts()[0]["parent_id"] is None
    assert posts.filter(pl.col("id") == 10).to_dicts()[0]["parent_id"] == 1


def test_posts_are_written_sorted_by_score(posts):
    """Score order is what lets row-group statistics prune a min_score scan."""
    scores = [s for s in posts["score"].to_list() if s is not None]
    assert scores == sorted(scores, reverse=True)


# ------------------------------------------------------------------------ tag vocab


def test_tags_are_encoded_as_ids_that_resolve_back_to_names(posts, vocab):
    row = posts.filter(pl.col("id") == 1).to_dicts()[0]
    names = {vocab.name_of(i) for i in row["tags"]}
    assert names == {"cat", "solo", "outdoors"}


def test_tag_ids_are_ordered_by_descending_post_count(vocab):
    """Common tags get low ids.

    Two things depend on this: parquet bit-packs the tag column harder when the
    common values are low-numbered, and autocomplete can return matches best-first
    by scanning in id order without sorting anything.
    """
    counts = vocab.post_counts.to_list()
    assert counts == sorted(counts, reverse=True)
    assert vocab.id_of("solo") < vocab.id_of("unused_tag")


def test_tags_with_regex_metacharacters_survive(posts, vocab):
    """16:9 and 3d_(artwork) are why matching moved off regex onto set membership."""
    assert "16:9" in vocab
    assert "3d_(artwork)" in vocab
    row = posts.filter(pl.col("id") == 2).to_dicts()[0]
    assert {"16:9", "3d_(artwork)"} <= {vocab.name_of(i) for i in row["tags"]}


def test_the_vocabulary_is_the_exports_tags_only(vocab):
    """No rating pseudo-tags: tag files add the site's rating words themselves, so a
    database never needs a rebuild for them. (The fixture has no tag named for a
    rating.)"""
    assert len(vocab) == len(fixtures.TAGS_ROWS)
    for name in ("safe", "questionable", "explicit", "okay"):
        assert name not in vocab, name


def test_wildcard_expansion_is_exact(vocab):
    assert set(vocab.resolve("artist_*")) == {
        vocab.id_of("artist_alpha"),
        vocab.id_of("artist_beta"),
    }
    assert vocab.resolve("cat") == (vocab.id_of("cat"),)
    assert vocab.resolve("nonexistent_*") == ()
    # A metacharacter in a literal must not act as a pattern.
    assert vocab.resolve("3d_(artwork)") == (vocab.id_of("3d_(artwork)"),)


def test_vocab_search_ranks_by_use(vocab):
    hits = vocab.search("o")
    assert hits, "expected substring matches"
    assert all("o" in h["name"] for h in hits)
    # What is being typed first: names starting with it, then a word starting with it,
    # then the rest -- each most-used first.
    rank = [
        0 if h["name"].startswith("o") else 1 if re.search(r"[_(]o", h["name"]) else 2 for h in hits
    ]
    assert rank == sorted(rank)
    for r in set(rank):
        counts = [h["post_count"] for h, k in zip(hits, rank, strict=True) if k == r]
        assert counts == sorted(counts, reverse=True)


def test_every_tag_reference_resolved(built):
    _, extra = built
    assert extra["reports"]["posts"].notes["missing tag references"] == 0


# ------------------------------------------------------------------- report / status


def test_build_report_records_the_null_census(built):
    _, extra = built
    report = extra["reports"]["posts"]
    assert report.nulls["duration"] > 0
    assert report.nulls["created_at"] == 0
    assert report.notes["blank created_at"] == 2


def test_build_emits_notes_rather_than_printing(built):
    _, extra = built
    notes = [e for e in extra["reporter"].events if isinstance(e, Note)]
    assert notes, "the build reported nothing"
    assert any("tag vocabulary" in n.message for n in notes)


def test_db_status_reports_ready(built):
    paths, _ = built
    status = db_status(paths.root)
    assert status.ready
    assert not status.missing
    assert status.built["posts"]["exists"]
    assert "posts" in status.exports
    text = "\n".join(status.lines())
    assert "ready to query" in text


def test_missing_export_names_what_to_download(tmp_path):
    files = resolve_db_files(tmp_path)
    assert files.posts is None
    with pytest.raises(DbNotFoundError) as excinfo:
        files.require("posts", "tags")
    err = excinfo.value
    assert "posts-YYYY-MM-DD.csv.gz" in str(err)
    assert err.as_dict()["patterns"]


#: Each export a build reads, by the start of its file's name: the four tables, and one of
#: the extra tables a site declares.
EXPORTS = ("posts", "tags", "pools", "tag_aliases", "tag_implications")
#: What a download by hand can leave under an export's name.
DAMAGE = {
    "cut off halfway": lambda data: data[: len(data) // 2],
    "cut off at its last bytes": lambda data: data[:-4],
    "cut off in its first bytes": lambda data: data[:5],
    "a byte changed": lambda data: (
        data[: len(data) // 2] + bytes([data[len(data) // 2] ^ 0xFF]) + data[len(data) // 2 + 1 :]
    ),
    "a web page": lambda data: b"<!doctype html><title>Please wait</title>",
    "empty": lambda data: b"",
}


@pytest.fixture(scope="module")
def compressed(tmp_path_factory) -> Path:
    """A database built from compressed exports, as sites give them."""
    root = tmp_path_factory.mktemp("compressed")
    fixtures.write_all_gz(root / "samples")
    aliases = fixtures.write_aliases_csv(tmp_path_factory.mktemp("aliases") / "tag_aliases.csv")
    for name in ("tag_aliases", "tag_implications"):  # e621 writes both alike
        packed = gzip.compress(aliases.read_bytes())
        (root / "samples" / f"{name}-2026-01-01.csv.gz").write_bytes(packed)
    build_database(root)
    return root


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE)
@pytest.mark.parametrize("table", EXPORTS)
def test_a_damaged_export_stops_the_build_in_words(tmp_path, compressed, table, damage):
    """It ended in a raw EOFError. The database from before stays, and so does no part of
    what was unpacked, which for a real posts export is gigabytes."""
    root = tmp_path / "ws"
    shutil.copytree(compressed, root)
    [source] = (root / "samples").glob(f"{table}-*.csv.gz")
    source.write_bytes(damage(source.read_bytes()))
    kept = {p: p.read_bytes() for p in (root / "db").rglob("*") if p.is_file()}

    with pytest.raises(MalformedExportError, match="cut off or damaged") as caught:
        build_database(root)

    assert caught.value.path == str(source) and source.name in str(caught.value)
    assert {p: p.read_bytes() for p in (root / "db").rglob("*") if p.is_file()} == kept
    assert not list((root / ".work").rglob("*.part"))


def test_a_damaged_export_is_an_error_message_on_the_command_line(tmp_path, compressed, capsys):
    from boorulab.__main__ import main

    root = tmp_path / "new"
    shutil.copytree(compressed / "samples", root / "samples")
    [source] = (root / "samples").glob("posts-*.csv.gz")
    source.write_bytes(source.read_bytes()[:-4])
    assert main(["db", "build", "--root", str(root), "--plain"]) == 2
    assert "posts-2026-01-01.csv.gz is cut off or damaged" in capsys.readouterr().err


def test_pools_are_optional(tmp_path):
    """Everything works without a pools export."""
    root = tmp_path / "nopools"
    written = fixtures.write_all(root / "samples")
    written["pools"].unlink()
    build_database(root)
    assert any(DbPaths.of(root).posts.glob("*.parquet"))
    assert db_status(root).ready


def test_rebuild_is_skipped_unless_forced(built):
    paths, _ = built
    reporter = CollectingReporter()
    reports = build_database(paths.root, reporter=reporter)
    assert reports == {}
    messages = " ".join(e.message for e in reporter.events if isinstance(e, Note))
    assert "already built" in messages


def test_work_directory_is_cleaned_up(built):
    paths, _ = built
    leftovers = list(paths.work_dir.glob("*")) if paths.work_dir.exists() else []
    assert not [p for p in leftovers if p.suffix in {".csv", ".parquet"}], leftovers


def test_count_physical_lines_sees_the_embedded_newlines(tmp_path):
    path = fixtures.write_posts_csv(tmp_path / "posts.csv")
    physical = count_physical_lines(path)
    assert physical > len(fixtures.POSTS_ROWS) + 1


def test_names_differing_only_by_ideographic_space_stay_distinct(posts, vocab):
    """Tag names are kept verbatim, never stripped.

    The real tags export has 76 names carrying a leading or trailing U+3000, and 57 of
    them collide with an existing name once stripped -- 'blush' with 1,305,998 posts
    against 'blush\u3000' with none. Stripping would both merge them (breaking the
    polars Enum, which requires unique categories) and make the U+3000 form
    unresolvable, since a post's tag_string splits on the ASCII space only.
    """
    assert "solo" in vocab
    assert "solo\u3000" in vocab
    assert vocab.id_of("solo") != vocab.id_of("solo\u3000")

    row = posts.filter(pl.col("id") == 12).to_dicts()[0]
    names = {vocab.name_of(i) for i in row["tags"]}
    assert names == {"cat", "solo\u3000", "\u30b4\u30b8\u30e9"}
    # Crucially the bare 'solo' is NOT among them: the token kept its U+3000.
    assert "solo" not in names


def test_non_ascii_tag_names_round_trip(vocab):
    assert "\u30b4\u30b8\u30e9" in vocab
    assert vocab.name_of(vocab.id_of("\u30b4\u30b8\u30e9")) == "\u30b4\u30b8\u30e9"


def test_cli_prints_non_ascii_tag_names_without_crashing(built, capsys, monkeypatch):
    """A Windows console defaults to cp1252, where a Japanese tag name is fatal.

    The vocabulary is genuinely multilingual, so any command that prints a tag name
    must not depend on the terminal's codepage.
    """
    import io
    import sys

    from boorulab.__main__ import _make_console_utf8_safe

    paths, _ = built
    vocab = TagVocab.load(paths.tags)
    name = vocab.name_of(vocab.id_of("\u30b4\u30b8\u30e9"))

    buffer = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", buffer)
    _make_console_utf8_safe()
    print(name)  # would raise UnicodeEncodeError under the original cp1252 wrapper
    buffer.flush()


# ------------------------------------------------------------- stale databases


def test_a_database_is_as_of_the_export_it_was_built_from(tmp_path):
    """Newer export files beside a database that was not rebuilt from them do not make
    it newer: its date is the one of the posts export it was built from."""
    import shutil

    root = tmp_path / "ws"
    exports = fixtures.write_all(root)
    build_database(root)
    assert db_status(root).as_of == "2026-01-01"

    shutil.copy(exports["posts"], root / "posts-2026-12-17.csv")
    status = db_status(root)
    assert status.exports["posts"]["date"] == "2026-12-17" and status.stale == ["posts"]
    assert status.as_of == "2026-01-01"
    assert any("as of 2026-01-01" in line for line in status.lines())

    build_database(root)
    assert db_status(root).as_of == "2026-12-17" and db_status(root).stale == []


def _notes(reporter) -> list[str]:
    return [e.message for e in reporter.events if isinstance(e, Note)]


def test_a_replaced_export_is_noticed_and_rebuilt_without_force(tmp_path):
    """A re-downloaded export keeps its name, so the name cannot say it is new.

    This is how a user actually refreshes: the new posts.csv.gz replaces the old one
    under the same name. Before fingerprints, status said "ready to query" and build
    said "already built" -- against a database from the previous export.
    """
    import os

    root = tmp_path / "ws"
    exports = fixtures.write_all(root / "samples")
    build_database(root)
    status = db_status(root)
    assert status.stale == [] and status.unverified == []

    reporter = CollectingReporter()
    build_database(root, reporter=reporter)
    assert any("current" in m for m in _notes(reporter))

    posts = exports["posts"]
    posts.write_text(posts.read_text(encoding="utf-8") + "", encoding="utf-8")
    stat = posts.stat()
    os.utime(posts, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    status = db_status(root)
    assert status.stale == ["posts"]
    assert any("OUT OF DATE" in line for line in status.lines())

    reporter = CollectingReporter()
    reports = build_database(root, reporter=reporter)
    # The unchanged tags are kept; pool statistics are computed from posts, so the
    # pools are rebuilt with them.
    assert set(reports) == {"posts", "pools"}
    assert any("has changed" in m for m in _notes(reporter))
    assert db_status(root).stale == []


def test_new_tags_rebuild_the_posts_too(tmp_path):
    """Posts hold tag ids into the vocabulary; a new vocabulary invalidates them."""
    import os

    root = tmp_path / "ws"
    exports = fixtures.write_all(root / "samples")
    build_database(root)
    stat = exports["tags"].stat()
    os.utime(exports["tags"], ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    assert set(build_database(root)) == {"tags", "posts", "pools"}


def test_a_database_from_before_fingerprints_is_reported_as_unverified(tmp_path):
    import json

    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    meta = DbPaths.of(root).meta
    data = json.loads(meta.read_text(encoding="utf-8"))
    data.pop("exports")
    meta.write_text(json.dumps(data), encoding="utf-8")

    status = db_status(root)
    assert status.stale == [] and set(status.unverified) == {"tags", "posts", "pools"}
    assert build_database(root) == {}  # cannot tell, so nothing is thrown away


def test_a_changed_pools_export_rebuilds_only_the_pools(tmp_path):
    import os

    root = tmp_path / "ws"
    exports = fixtures.write_all(root / "samples")
    build_database(root)
    stat = exports["pools"].stat()
    os.utime(exports["pools"], ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    assert db_status(root).stale == ["pools"]
    assert set(build_database(root)) == {"pools"}
    status = db_status(root)
    assert status.stale == []
    # Building only the pools kept what was recorded about the posts.
    assert status.built["posts"]["rows"] == len(fixtures.EXPECTED_POST_IDS)


def test_force_can_name_one_table(tmp_path):
    from boorulab.errors import ConfigError

    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    assert set(build_database(root, force=("pools",))) == {"pools"}
    assert set(build_database(root, force="posts")) == {"posts", "pools"}  # dependants
    assert set(build_database(root, force=True)) == {"tags", "posts", "pools"}
    with pytest.raises(ConfigError, match="unknown table"):
        build_database(root, force=("post",))


def test_an_iso_t_parses_and_an_unreadable_date_is_counted(tmp_path):
    """The exports separate date and time with a space. An ISO ``T`` must not quietly
    become an estimated date, and a value that cannot be read at all must be counted
    apart from the blanks the old data is expected to have."""
    from datetime import datetime

    def row(post_id: int, created_at: str) -> str:
        return fixtures._post(
            id=post_id,
            created_at=created_at,
            md5=f"{post_id:032x}",
            source="",
            rating="s",
            width="10",
            height="10",
            tags="cat",
            fav="0",
            ext="png",
            size="100",
            description="",
        )

    samples = tmp_path / "samples"
    samples.mkdir()
    rows = [
        row(1, "2021-07-26 08:00:00.5"),
        row(2, "2021-07-26T20:52:16.162415"),
        row(3, "26/07/2021 21:00"),
        row(4, "2021-07-27 08:00:00.25"),
    ]
    (samples / "posts-2026-01-01.csv").write_text(
        fixtures.POSTS_HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8"
    )
    fixtures.write_tags_csv(samples / "tags-2026-01-01.csv")
    reporter = CollectingReporter()
    reports = build_database(tmp_path, reporter=reporter)

    posts = pl.read_parquet(DbPaths.of(tmp_path).posts_glob).sort("id")
    by_id = {r["id"]: r for r in posts.iter_rows(named=True)}
    assert by_id[2]["created_at"] == datetime(2021, 7, 26, 20, 52, 16, 162415)
    assert not by_id[2]["created_at_estimated"]
    # The unreadable one is estimated from its neighbours -- and said to be.
    assert by_id[3]["created_at_estimated"]
    assert by_id[2]["created_at"] < by_id[3]["created_at"] < by_id[4]["created_at"]
    assert reports["posts"].notes["unparseable created_at"] == 1
    assert any("could not be read" in n.message for n in reporter.of_type(Note))


def test_the_census_streams_a_table_and_counts_the_same():
    import polars as pl

    from boorulab.db.common import check_canary, null_census

    frame = pl.DataFrame({"md5": ["a" * 32, "not an md5", None], "score": [1, None, None]})
    assert null_census(frame.lazy()) == null_census(frame) == {"md5": 1, "score": 2}
    assert check_canary(frame.lazy()) == check_canary(frame) == 2
