"""The database build's parts, each tested where it is defined: the canonical schema, tag
aliases, pool lookups, the posts build and its score bands, and how one transfer reads a
server's answer."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import polars as pl
import pytest

from boorulab import schema
from boorulab.db.aliases import TagAliases, applying, tidy_aliases
from boorulab.db.pools import PoolIndex, name_tokens
from boorulab.db.post_bands import _MIN_BAND_COUNT, _MIN_BAND_ROWS, _BandSizer, _walk_bands
from boorulab.db.posts import build_posts_parquet
from boorulab.db.tags import build_tags_parquet
from boorulab.download.fetcher import _Fetcher, _whole_number
from boorulab.download.files import _RetryableError, _TerminalError
from boorulab.events import NEVER_CANCELLED, NullReporter
from boorulab.options import DownloadOptions
from boorulab.paths import DbPaths
from boorulab.sites import get_site

from . import fixtures


def test_the_schema_splits_required_from_optional_columns():
    for table, columns in schema.TABLES.items():
        kinds = [set(schema.required(table)), set(schema.optional(table))]
        kinds.append(set(schema.site_specific(table)))
        assert set().union(*kinds) == set(columns)
        assert sum(len(k) for k in kinds) == len(columns)
    assert "id" in schema.required("posts")
    assert schema.site_specific("posts") == ("file_path",)
    assert "jpg" in schema.MEDIA_TYPES or "image" in schema.MEDIA_TYPES


def test_aliases_are_tidied_to_one_row_per_old_name():
    raw = pl.DataFrame(
        {
            "site_id": ["1", "2", "3", "4"],
            "antecedent": [" Trees ", "trees", "", "same"],
            "consequent": ["tree", "forest", "x", "same"],
            "status": ["active", "Active", "active", "active"],
        }
    )
    tidy = tidy_aliases(raw)
    # Blank and self-aliases go; of the two 'trees' rows the newest id wins.
    assert tidy.select("antecedent", "consequent").rows() == [("trees", "forest")]


def test_alias_lookups_go_both_ways():
    frame = pl.DataFrame(
        {
            "antecedent": ["trees", "woods", "kitty"],
            "consequent": ["tree", "forest", "cat"],
            "status": ["active", "active", "deleted"],
        }
    )
    site = get_site("e621")
    kept = applying(frame, site)
    assert "kitty" not in kept["antecedent"].to_list()
    aliases = TagAliases(kept)
    assert len(aliases) == 2
    assert aliases.target("trees") == "tree" and aliases.target("cat") is None
    old = aliases.old_names()
    assert old.filter(pl.col("consequent") == "forest")["aliases"].to_list() == [["woods"]]
    assert len(TagAliases.empty()) == 0


def test_pool_names_read_as_words_and_an_unbuilt_index_reads_nothing(tmp_path):
    names = pl.DataFrame({"name": ["My_Pool_by_Tom/Fun_Circle", "FunCircle"]})
    words = names.select(name_tokens(pl.col("name")))["name"].to_list()
    assert words == ["my pool by tom fun circle", "fun circle"]
    index = PoolIndex(DbPaths.of(tmp_path))
    assert not index.built


def test_bands_cut_the_score_range_by_rows():
    sizer = _BandSizer(budget=1, total_rows=10, stage=None)
    assert sizer.target == _MIN_BAND_ROWS  # never below the floor
    big = _BandSizer(budget=10**15, total_rows=_MIN_BAND_COUNT * 100_000, stage=None)
    assert big.target == 100_000  # never fewer than the minimum count of bands
    histogram = pl.DataFrame({"score": [9, 5, 3, 1, None], "len": [4, 4, 4, 1, 7]})
    bands = list(_walk_bands(histogram, SimpleNamespace(target=6)))
    assert bands == [(9, 5, 8), (3, 1, 5)]


def test_the_posts_table_builds_from_an_export(tmp_path):
    exports = fixtures.write_all(tmp_path / "samples")
    paths = DbPaths.of(tmp_path)
    site = get_site("e621")
    build_tags_parquet(exports["tags"], paths, site=site)
    report = build_posts_parquet(
        exports["posts"],
        paths,
        paths.tags,
        site=site,
        reporter=NullReporter(),
        cancel=NEVER_CANCELLED,
    )
    built = pl.read_parquet(paths.posts / "*.parquet")
    assert set(built["id"].to_list()) == fixtures.EXPECTED_POST_IDS
    assert report.rows == built.height
    assert report.notes["missing tag references"] == 0


def test_a_whole_number_header_or_none():
    assert _whole_number("1234") == 1234
    assert _whole_number(None) is None
    assert _whole_number("lots") is None


@pytest.mark.parametrize(
    "status, error, kept",
    [
        (404, _TerminalError, True),
        (503, _RetryableError, True),
        (416, _RetryableError, False),
        (403, _TerminalError, True),
    ],
)
def test_a_transfer_reads_the_servers_answer(tmp_path, status, error, kept):
    part = tmp_path / "x.jpg.part"
    part.write_bytes(b"old")

    class Throttle:
        async def reward(self):
            pass

        async def penalise(self, after):
            pass

    fetcher = _Fetcher(None, DownloadOptions(), NEVER_CANCELLED, Throttle())
    response = SimpleNamespace(
        status=status, reason="why", headers={}, url="https://files.example/x.jpg"
    )
    with pytest.raises(error):
        asyncio.run(fetcher._check_status(response, part, tmp_path / "x.jpg", 0.0, "1"))
    assert part.exists() == kept


def test_a_web_page_is_not_the_file(tmp_path):
    fetcher = _Fetcher(None, DownloadOptions(), NEVER_CANCELLED, None)
    page = SimpleNamespace(status=200, reason="OK", headers={"Content-Type": "text/html"})
    with pytest.raises(_TerminalError, match="web page"):
        asyncio.run(fetcher._check_status(page, tmp_path / "p", tmp_path / "x.jpg", 0.0, "1"))
