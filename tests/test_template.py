"""Attributes and templates: names built from what a post has.

Expectations for the artist attribute are worked out by hand from
`fixtures.write_artist_exports`. Site-wide post counts there: artist_beta 12,
artist_alpha 15, artist_gamma 50, posting_policy 5000 -- so "rarest" is beta over
alpha, and any real artist over the policy tag.
"""

from __future__ import annotations

import datetime as dt
import os

import polars as pl
import pytest
from pydantic import ValidationError

from boorulab import Workspace
from boorulab.attributes import ATTRIBUTES, AttributeSpec, register_attribute, resolve
from boorulab.download import plan_downloads
from boorulab.errors import ConfigError, BooruLabError
from boorulab.options import DownloadOptions
from boorulab.paths import safe_name
from boorulab.template import Template, _compile_spec, stem_template

from . import fixtures


@pytest.fixture(scope="module")
def art(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("template_art")
    fixtures.write_artist_exports(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def frame(**columns) -> pl.DataFrame:
    base = {"id": [1, 2, 3], "md5": ["aa", "bb", "cc"], "file_ext": ["png", "jpg", "gif"]}
    base.update(columns)
    return pl.DataFrame(base)


def render(text: str, df: pl.DataFrame, **kwargs) -> list[str]:
    parts = Template(text).render_components(df, **kwargs)
    return (
        pl.DataFrame({f"c{i}": c for i, c in enumerate(parts)})
        .select(pl.concat_str(pl.all(), separator="/"))
        .to_series()
        .to_list()
    )


# ------------------------------------------------------------ format-spec parity


INTS = [0, 7, -7, 42, -42, 1234567, -1234567, None]
INT_SPECS = [
    "",
    "d",
    "07d",
    "+d",
    " d",
    "+07d",
    "7",
    ">7",
    "<7",
    "x>7",
    "0=7",
    "3",
    "-d",
    "03",
    ",",
    "_d",
    "x^9",
    "#x",
]
STRINGS = ["alpha", "", "a much longer value", "ゴジラ", None]
STR_SPECS = ["", "s", ".3", ".3s", "10", "<10", ">10", "*>10", "*^10"]


def _vectorised(values, dtype_name, pl_dtype, spec):
    expr, vectorised = _compile_spec(pl.col("v"), spec, dtype_name)
    out = pl.DataFrame({"v": values}, schema={"v": pl_dtype}).select(expr).to_series()
    return out.to_list(), vectorised


@pytest.mark.parametrize("spec", INT_SPECS)
def test_integer_specs_render_exactly_as_python_format(spec):
    got, _ = _vectorised(INTS, "int", pl.Int64, spec)
    assert got == [None if v is None else format(v, spec) for v in INTS]


@pytest.mark.parametrize("spec", STR_SPECS)
def test_string_specs_render_exactly_as_python_format(spec):
    got, _ = _vectorised(STRINGS, "str", pl.String, spec)
    assert got == [None if v is None else format(v, spec) for v in STRINGS]


def test_the_common_specs_are_vectorised_and_the_rest_say_so():
    for spec in ("", "07d", "+d", ">7", "<7"):
        assert _vectorised(INTS, "int", pl.Int64, spec)[1], spec
    for spec in ("", ".3", ">10"):
        assert _vectorised(STRINGS, "str", pl.String, spec)[1], spec
    for spec in (",", "x^9", "#x"):
        assert not _vectorised(INTS, "int", pl.Int64, spec)[1], spec
    rows = Template("{id:07d}_{score:,}").explain()
    assert [r["vectorised"] for r in rows] == [True, False]
    assert "per row" in rows[1]["note"]


def test_float_specs_fall_back_to_python_and_still_match():
    values = [0.5, 41.005, -2.25, None]
    got, vectorised = _vectorised(values, "float", pl.Float64, ".1f")
    assert not vectorised
    assert got == [None if v is None else format(v, ".1f") for v in values]


def test_dates_take_strftime():
    when = dt.datetime(2021, 3, 4, 5, 6, 7, 891011)
    df = frame(created_at=[when, when, None])
    for spec in ("%Y-%m", "%Y%m%d", "%H.%M.%S", "%f"):
        assert render("{date:" + spec + "}", df)[0] == when.strftime(spec)
    assert render("{date}", df)[0] == "2021-03-04"


# ---------------------------------------------------------------- filters, nulls


def test_filters_apply_in_order_after_formatting():
    df = frame(md5=["Forest Path", "a/b", None])
    assert render("{md5|lower}", df)[:2] == ["forest path", "a_b"]
    assert render("{md5|slug}", df)[:2] == ["forest_path", "a_b"]
    assert render("{md5|upper|trunc:3}", df)[:2] == ["FOR", "A_B"]
    assert render("{md5|default:none}", df)[2] == "none"
    assert render("{id:03d}|x", frame())[0] == "001_x"  # a literal pipe is sanitised


def test_slug_keeps_non_latin_letters():
    df = frame(md5=["ゴジラ (film)", "x", "y"])
    assert render("{md5|slug}", df)[0] == "ゴジラ_film"


def test_a_missing_value_renders_as_the_attributes_missing_text():
    df = frame(media_type=["image", None, "video"])
    assert render("{media}", df) == ["image", "other", "video"]
    assert render("{media|default:unsorted}", df)[1] == "unsorted"


# ------------------------------------------------------------ safety of the path


HOSTILE = ["My_Pool_by_Tom/Fun_Circle", "..", "CON", "a\\b", "trailing.", "  ", "a:b*c"]


@pytest.mark.parametrize("value", HOSTILE)
def test_a_value_can_never_add_a_directory_or_escape(value):
    df = pl.DataFrame({"id": [1], "md5": [value], "file_ext": ["png"]})
    parts = Template("{md5}").render_components(df)
    assert len(parts) == 1
    assert parts[0][0] == safe_name(value)
    assert "/" not in parts[0][0] and "\\" not in parts[0][0]
    assert parts[0][0] not in (".", "..")


def test_literal_slashes_make_directories():
    assert render("{file_ext}/{id}", frame())[0] == "png/1"


@pytest.mark.parametrize("bad", ["/a", "a/", "a//b", "../{id}", "{id}/./x", ""])
def test_empty_or_dot_components_are_refused_at_construction(bad):
    with pytest.raises(ConfigError):
        Template(bad)


@pytest.mark.parametrize(
    "bad, fragment",
    [
        ("{id!r}", "conversions"),
        ("{id|nope}", "unknown filter"),
        ("{id|trunc:x}", "whole number"),
        ("{id|trunc}", "needs an argument"),
        ("{id|lower:x}", "takes no argument"),
        ("{id", "expected '}'"),
        ("{id:Q}", "invalid format spec"),
        ("{}", "names no attribute"),
    ],
)
def test_malformed_templates_are_structured_errors(bad, fragment):
    with pytest.raises(ConfigError, match=fragment) as info:
        Template(bad, field_path=("filename",))
    assert info.value.field_path == ("filename",)


def test_unknown_attributes_suggest_the_likely_one():
    template = Template("{atrist}/{id}")  # syntax is fine; the name is checked later
    with pytest.raises(ConfigError, match="did you mean 'artist'"):
        template.check()
    template.check(extra={"atrist"})  # unless it is supplied per call


def test_ext_only_ends_a_filename():
    assert stem_template("{id}.{ext}") == stem_template("{id}")
    with pytest.raises(ConfigError, match="may only end a filename"):
        stem_template("{ext}/{id}")
    with pytest.raises(ValidationError):
        DownloadOptions(filename="{id}_{ext}")
    DownloadOptions(subdir="{ext}")  # a subdirectory may use it


# --------------------------------------------------------------------- attributes


def test_artist_is_the_rarest_by_site_wide_count(art):
    posts = art.collect(fixtures_query())
    values = resolve(posts.df, ["id", "artist", "artists"], vocab=art.vocab)
    by_id = {row["id"]: row for row in values.iter_rows(named=True)}
    assert by_id[205]["artist"] == "artist_beta"  # 12 posts site-wide beats alpha's 15
    assert by_id[205]["artists"] == ["artist_alpha", "artist_beta"]
    assert by_id[206]["artist"] == "artist_beta"  # a real artist over the policy tag
    assert by_id[209]["artist"] == "artist_gamma"
    assert by_id[211]["artist"] == "posting_policy"  # the only artist-category tag
    assert by_id[212]["artist"] is None and by_id[212]["artists"] is None


def fixtures_query():
    from boorulab import Query

    return Query()


def test_the_artist_does_not_depend_on_the_selection(art):
    from boorulab import Query

    whole = art.collect(Query())
    only = art.collect(Query(only_ids=(205,)))
    one = resolve(only.df, ["artist"], vocab=art.vocab)["artist"][0]
    everything = resolve(whole.df, ["id", "artist"], vocab=art.vocab)
    assert one == everything.filter(pl.col("id") == 205)["artist"][0] == "artist_beta"


def test_lists_join_with_plus_unless_told(art):
    from boorulab import Query

    posts = art.collect(Query(only_ids=(205, 212)))
    ws_vocab = art.vocab
    assert set(render("{artists}", posts.df, vocab=ws_vocab)) == {
        "artist_alpha+artist_beta",
        "unknown",
    }
    assert set(render("{artists|join:, }", posts.df, vocab=ws_vocab)) == {
        "artist_alpha, artist_beta",
        "unknown",
    }
    assert set(render("{artists|first}", posts.df, vocab=ws_vocab)) == {"artist_alpha", "unknown"}
    with pytest.raises(ConfigError, match="list"):
        render("{artists:>5}", posts.df, vocab=ws_vocab)


def test_tag_attributes_without_a_vocabulary_say_what_is_missing():
    df = frame(tags=[[0], [1], []])
    with pytest.raises(ConfigError, match="vocabulary"):
        render("{artist}", df)


def test_a_missing_column_names_the_attribute():
    with pytest.raises(ConfigError, match="'score' needs column"):
        render("{score}", frame())


def test_index_and_total_describe_the_whole_selection_when_chunked():
    df = frame()
    assert render("{index:03d}_of_{total}", df) == ["001_of_3", "002_of_3", "003_of_3"]
    assert render("{index}", df, offset=10, total=50) == ["11", "12", "13"]


def test_extra_attributes_are_constants_expressions_or_functions():
    df = frame(score=[5, 150, 320])
    extra = {
        "batch": "nature",
        "tier": pl.col("score") // 100,
        "parity": lambda row: "even" if row["id"] % 2 == 0 else "odd",
    }
    assert render("{batch}/{tier}_{parity}_{id}", df, extra=extra) == [
        "nature/0_odd_1",
        "nature/1_even_2",
        "nature/3_odd_3",
    ]
    with pytest.raises(ConfigError, match="must be a constant"):
        render("{bad}", df, extra={"bad": object()})


def test_a_registered_attribute_is_usable_everywhere_at_once():
    spec = register_attribute(
        AttributeSpec(
            name="score_band_test",
            dtype="str",
            columns=("score",),
            build=lambda ctx: (
                pl.when(pl.col("score") >= 100).then(pl.lit("high")).otherwise(pl.lit("low"))
            ),
        )
    )
    try:
        assert render("{score_band_test}", frame(score=[5, 150, 320])) == [
            "low",
            "high",
            "high",
        ]
        assert DownloadOptions(filename="{score_band_test}_{id}")
    finally:
        ATTRIBUTES._items[spec.entity].pop(spec.name)


# -------------------------------------------------------------------- the planner


@pytest.mark.filterwarnings("ignore::boorulab.diagnostics.UnstableNameWarning")
def test_the_plan_renders_paths_and_appends_the_saved_extension(art, tmp_path):
    from boorulab import Query

    posts = art.collect(Query(only_ids=(205, 212)))
    plan = plan_downloads(
        posts, tmp_path, DownloadOptions(filename="{artist|slug}/{id:07d}_{score}")
    )
    root = tmp_path.as_posix()
    assert sorted(plan["path"].to_list()) == [
        f"{root}/artist_beta/0000205_60.png",
        f"{root}/unknown/0000212_10.png",
    ]


def test_the_workspace_supplies_the_vocabulary(art, tmp_path):
    from boorulab import Query

    posts = art.collect(Query(only_ids=(205,)))
    plan = art.plan_download(posts.df, tmp_path, DownloadOptions(filename="{artist}"))
    assert plan["path"][0].endswith("/artist_beta.png")


def test_collisions_get_an_id_suffix_on_every_member(art, tmp_path):
    from boorulab import Query

    posts = art.collect(Query(only_ids=(201, 202, 203, 205)))
    plan = plan_downloads(posts, tmp_path, DownloadOptions(filename="{artist}"))
    names = sorted(p.rsplit("/", 1)[1] for p in plan["path"].to_list())
    # 201-203 are all artist_alpha: every one of them is suffixed, not all but the
    # first, so the name does not depend on the order the selection happened to have.
    assert names == [
        "artist_alpha_201.png",
        "artist_alpha_202.png",
        "artist_alpha_203.png",
        "artist_beta.png",
    ]
    with pytest.raises(BooruLabError, match="share a filename"):
        plan_downloads(posts, tmp_path, DownloadOptions(filename="{artist}", on_collision="error"))


def test_collisions_are_found_case_insensitively(tmp_path):
    df = pl.DataFrame({"id": [1, 2], "md5": ["Alpha", "alpha"], "file_ext": ["png", "jpg"]})
    plan = plan_downloads(df, tmp_path, DownloadOptions(filename="{md5}"))
    # Different extensions still clash: the alternative-source pass may change one.
    assert [p.rsplit("/", 1)[1] for p in plan["path"]] == ["Alpha_1.png", "alpha_2.jpg"]


def test_the_sample_variant_changes_ext_but_not_file_ext(tmp_path):
    from boorulab.options import CdnLayout

    df = frame(media_type=["image", "image", "video"])
    opts = DownloadOptions(cdn=CdnLayout(variant="sample"), subdir="{file_ext}")
    paths = [
        p.split(tmp_path.as_posix() + "/")[1] for p in plan_downloads(df, tmp_path, opts)["path"]
    ]
    assert paths == ["png/1.webp", "jpg/2.webp", "gif/3.mp4"]


def test_planning_a_template_creates_nothing(art, tmp_path):
    from boorulab import Query

    before = os.listdir(tmp_path)
    plan_downloads(
        art.collect(Query()),
        tmp_path / "deep",
        DownloadOptions(filename="{artist}/{id}", subdir="{rating}/{year}"),
    )
    assert os.listdir(tmp_path) == before


# -------------------------------------------------------------- the shorthands


@pytest.mark.parametrize(
    "old, new",
    [
        ({"filename_from": "id"}, {"filename": "{id}"}),
        ({"filename_from": "md5"}, {"filename": "{md5}"}),
        ({"subdir_by": "none"}, {"subdir": ""}),
        ({"subdir_by": "ext"}, {"subdir": "{file_ext}"}),
        ({"subdir_by": "media"}, {"subdir": "{media}"}),
        ({"pool_index_prefix": True}, {"filename": "{pool_position:04d}_{id}"}),
        (
            {"pool_index_prefix": True, "filename_from": "md5"},
            {"filename": "{pool_position:04d}_{md5}"},
        ),
        ({"pool_index_prefix": False}, {}),
    ],
)
def test_the_naming_shorthands_become_templates(old, new):
    assert DownloadOptions(**old) == DownloadOptions(**new)


def test_a_shorthand_and_a_template_together_is_an_error():
    with pytest.raises(ValidationError, match="not both"):
        DownloadOptions(filename_from="md5", filename="{id}")
    with pytest.raises(ValidationError, match="not both"):
        DownloadOptions(subdir_by="ext", subdir="{media}")


def test_the_shorthands_produce_the_paths_they_always_meant(tmp_path):
    """The shorthands' paths, written out literally rather than rendered by the code."""
    df = pl.DataFrame(
        {
            "id": [7, 8],
            "md5": ["a" * 32, "b" * 32],
            "file_ext": ["png", "webm"],
            "media_type": ["image", "video"],
        }
    )
    root = tmp_path.as_posix()
    cases = {
        (): [f"{root}/7.png", f"{root}/8.webm"],
        (("subdir_by", "ext"),): [f"{root}/png/7.png", f"{root}/webm/8.webm"],
        (("filename_from", "md5"), ("subdir_by", "media")): [
            f"{root}/image/{'a' * 32}.png",
            f"{root}/video/{'b' * 32}.webm",
        ],
    }
    for kwargs, expected in cases.items():
        plan = plan_downloads(df, tmp_path, DownloadOptions(**dict(kwargs)))
        assert plan["path"].to_list() == expected


def test_a_pool_prefix_without_pool_positions_says_why(tmp_path):
    with pytest.raises(ConfigError, match="through a pool"):
        plan_downloads(frame(), tmp_path, DownloadOptions(pool_index_prefix=True))
    df = frame(pool_position=[3, 1, 2])
    plan = plan_downloads(df, tmp_path, DownloadOptions(pool_index_prefix=True))
    assert [p.rsplit("/", 1)[1] for p in plan["path"]] == [
        "0003_1.png",
        "0001_2.jpg",
        "0002_3.gif",
    ]


def test_options_with_templates_round_trip_through_json():
    opts = DownloadOptions(filename="{artist|slug}/{id:07d}", subdir="{rating}")
    assert DownloadOptions.model_validate_json(opts.model_dump_json()) == opts
    schema = DownloadOptions.model_json_schema()["properties"]
    assert schema["filename"]["x-widget"] == "template"
    assert "filename_from" not in schema


def test_non_artist_labels_are_skipped_and_the_list_is_the_specs_own(art):
    """The site's policy labels are not artists; which labels count is data on the spec.

    The fixture's policy tag is `posting_policy`, not one of the real site's names, so
    the built-in attribute still reports it for 211 -- and a variant registered with it
    in its list reports nobody, exactly as `epilepsy_warning` alone now does for real.
    """
    import dataclasses

    from boorulab import Query
    from boorulab.attributes import lookup
    from boorulab.sites.e621 import NOT_ARTISTS

    assert {"conditional_dnp", "epilepsy_warning"} <= NOT_ARTISTS
    assert lookup("artist").exclude_tags == NOT_ARTISTS  # from the e621 profile
    posts = art.collect(Query(only_ids=(205, 206, 211)))
    variant = register_attribute(
        dataclasses.replace(
            lookup("artist"),
            name="artist_strict_test",
            exclude_tags=frozenset({"posting_policy"}),
        )
    )
    listed = register_attribute(
        dataclasses.replace(
            lookup("artists"),
            name="artists_strict_test",
            exclude_tags=frozenset({"posting_policy"}),
        )
    )
    try:
        # The built-ins read their own column, so a renamed copy must as well.
        values = resolve(
            posts.df, ["id", "artist", "artist_strict_test", "artists_strict_test"], vocab=art.vocab
        )
    finally:
        ATTRIBUTES._items[variant.entity].pop(variant.name)
        ATTRIBUTES._items[listed.entity].pop(listed.name)
    rows = {r["id"]: r for r in values.iter_rows(named=True)}
    assert rows[211]["artist"] == "posting_policy"
    assert rows[211]["artist_strict_test"] is None
    assert rows[211]["artists_strict_test"] is None  # emptied list becomes missing
    assert rows[206]["artist_strict_test"] == "artist_beta"


def test_names_from_values_that_keep_changing_are_warned_about(tmp_path):
    """A score in a filename renames the file when the score moves.

    Seen for real: post 94465 went from score 1212 to 1215 between two exports, so
    '{id:07d}_{score}' named it differently and the same image was fetched twice.
    """
    import warnings

    from boorulab.diagnostics import UnstableNameWarning, naming_diagnostics

    df = frame(score=[1, 2, 3])
    with pytest.warns(UnstableNameWarning, match=r"\{score\}") as record:
        plan_downloads(df, tmp_path, DownloadOptions(filename="{id}_{score}"))
    assert record[0].filename == __file__
    found = naming_diagnostics(DownloadOptions(filename="{index:04d}_{id}"))
    assert [d.detail["attributes"] for d in found] == [["index"]]
    assert found[0].field_path == ("filename",)

    for quiet in (
        DownloadOptions(filename="{artist}/{id}", subdir="{rating}"),
        DownloadOptions(filename="{md5}", subdir="{date:%Y}"),
        # Not checking for existing files, so a changing name costs nothing.
        DownloadOptions(filename="{id}_{score}", skip_existing=False),
    ):
        assert naming_diagnostics(quiet) == []
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnstableNameWarning)
        plan_downloads(df, tmp_path, DownloadOptions(filename="{md5}_{id}"))


def test_the_syntax_parses_and_checks_without_rendering():
    from boorulab.template_syntax import TemplateSyntax

    syntax = TemplateSyntax("{artist|slug}/{id:07d}", field_path=("filename",))
    assert syntax.names == ("artist", "id")
    assert repr(syntax) == "TemplateSyntax('{artist|slug}/{id:07d}')"
    assert syntax == Template("{artist|slug}/{id:07d}")  # the same text, the same template
    with pytest.raises(ConfigError) as caught:
        TemplateSyntax("{id", field_path=("filename",))
    assert caught.value.field_path == ("filename",)
