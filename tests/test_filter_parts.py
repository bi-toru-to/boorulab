"""Filters, a site's API spec, gallery pages and run reports, each tested where it is
defined: media and pool filters as expressions over small frames, the post/pool bridge's
value forms, an API spec as data, a gallery tile's escaping and a run's report."""

from __future__ import annotations

import json

import polars as pl
import pytest
from pydantic import ValidationError

from boorulab.errors import ConfigError
from boorulab.filters.bridge import _fraction
from boorulab.filters.media import Extensions, HasSource, rating_codes
from boorulab.filters.pools import Name, NameMatches, glob_regex
from boorulab.gallery.html import _attr, _clip, _count_text, _tile, _web_url
from boorulab.registry import FilterContext
from boorulab.runner.report import BatchResult, RunReport
from boorulab.sites import get_site
from boorulab.sites.api import ApiField, ApiSpec, api_field


def _keep(frame: pl.DataFrame, expr: pl.Expr) -> list:
    return frame.filter(expr)["id"].to_list()


def test_media_filters_match_extensions_sources_and_rating_words():
    ctx = FilterContext(site=get_site("e621"))
    posts = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "file_ext": ["png", "jpg", "webm"],
            "source": [["https://a.test"], [], None],
        }
    )
    assert _keep(posts, Extensions().expr({".PNG", "jpg"}, ctx)) == [1, 2]
    assert _keep(posts, HasSource().expr(True, ctx)) == [1]
    assert rating_codes(["safe", "e"], ctx) == ["e", "s"]
    with pytest.raises(ConfigError):
        rating_codes(["fluffy"], ctx)


def test_pool_names_match_words_in_any_order_and_globs():
    ctx = FilterContext(site=get_site("e621"))
    pools = pl.DataFrame(
        {
            "id": [1, 2],
            "name": ["Cat_Comic_by_Alpha", "Dog_Days"],
            "name_words": ["cat comic by alpha", "dog days"],
        }
    )
    assert _keep(pools, Name().expr("alpha CAT", ctx)) == [1]
    assert _keep(pools, NameMatches().expr("*_by_alpha", ctx)) == [1]
    assert glob_regex("a?c*") == "(?is)^a.c.*$"


def test_a_fraction_is_read_from_every_spelling():
    wanted = {"query": {"ratings": ("s",)}, "at_least": 0.9}
    for value in (
        ({"ratings": ("s",)}, 0.9),
        ({"ratings": ("s",)}, ">=", 0.9),
        {"query": {"ratings": ("s",)}, "at_least": 0.9},
    ):
        got = _fraction(value)
        assert got["at_least"] == wanted["at_least"]
        assert set(got["query"]["ratings"]) == {"s"}
    assert _fraction("at_least=0.5; ratings=s")["at_least"] == 0.5
    with pytest.raises(ConfigError, match="at_least"):
        _fraction(({"ratings": ("s",)}, 1.5))
    assert _fraction(None) is None


def test_an_api_spec_is_data():
    field = api_field("file.md5")
    assert field.path == "file.md5" and isinstance(field, ApiField)
    with pytest.raises(ValidationError):
        ApiField(path=".leading")
    spec = get_site("danbooru").api
    again = ApiSpec.model_validate(json.loads(spec.model_dump_json()))
    assert again == spec


def test_a_gallery_tile_escapes_what_it_shows():
    row = {
        "id": 7,
        "caption": '<b>"forest"</b>',
        "rating": "safe",
        "score": 3,
        "page": "javascript:alert(1)",
    }
    tile = _tile(1, row, None, "no picture")
    assert "<b>" not in tile and "&lt;b&gt;" in tile
    assert "javascript:" not in tile  # only a web page is linked
    assert _web_url("https://a.test/") and not _web_url("javascript:x")
    assert _attr('"') == "&quot;" and _clip("abcdef", 4) == "abc…"
    assert _count_text(3, 3) == "3 posts" and _count_text(2, 1) == "1 post"
    assert _count_text(2, 10) == "10 posts, first 2 shown"


def test_a_run_report_totals_its_batches(tmp_path):
    failed = type("Stage", (), {"failed": pl.DataFrame({"id": [1, 2]})})()
    report = RunReport(
        "walks",
        batches=[
            BatchResult("a", "x", selected=3, stages={"download": failed}),
            BatchResult("b", "y", selected=1),
        ],
    )
    assert len(report) == 2 and report["b"].selected == 1
    assert report.failures == 2 and not report.ok
    assert RunReport("walks", batches=[BatchResult("c", "z")]).ok
    data = report.as_dict()
    assert [b["name"] for b in data["batches"]] == ["a", "b"]
    assert "a" in report.describe()
    with pytest.raises(KeyError):
        report["nope"]
