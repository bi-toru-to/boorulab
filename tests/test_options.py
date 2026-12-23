"""The registry, the generated query models, and the UI contract.

The two that matter most are ``test_validation_is_pure`` (R1) and
``test_dummy_filter_on_new_entity_just_works`` -- the first guards the property that
makes a live UI form safe, the second is the regression test for the extensibility
requirement.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from boorulab import POST, REGISTRY, Query
from boorulab.errors import ConfigError, UnknownFilterError
from boorulab.options import build_query_model
from boorulab.options.stage_options import DownloadOptions, ImagePolicy, TagFileOptions
from boorulab.options.profile import Profile
from boorulab.paths import DbPaths, safe_name
from boorulab.registry import FieldSpec, FilterSpec, cli_flag

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------- registry


def test_registry_orders_filters_cheapest_first():
    specs = REGISTRY.for_entity(POST)
    costs = [s.cost for s in specs]
    assert costs == sorted(costs)
    # Score leads: the parquet is sorted by score with row-group statistics, so this
    # predicate is pushed into the scan.
    assert specs[0].name == "min_score"


def test_every_filter_appears_in_the_schema_and_has_a_flag():
    schema = Query.model_json_schema()["properties"]
    for spec in REGISTRY.for_entity(POST):
        assert spec.name in schema, f"{spec.name} missing from Query schema"
        assert cli_flag(spec.name).startswith("--")
        assert schema[spec.name].get("x-cost") == spec.cost


def test_schema_carries_ui_metadata():
    props = Query.model_json_schema()["properties"]
    assert props["min_duration"]["x-unit"] == "s"
    assert props["min_duration"]["x-media"] == ["video"]
    assert props["min_up_ratio"]["x-widget"] == "slider"
    assert props["require"]["description"]


def test_duplicate_registration_is_rejected():
    with pytest.raises(TypeError, match="already registered"):

        class Duplicate(FilterSpec):
            entity = POST
            name = "min_score"
            field = FieldSpec(annotation=int)

        REGISTRY.register(Duplicate)


def test_filter_without_field_spec_is_rejected():
    with pytest.raises(TypeError, match="no 'field' spec"):

        class NoField(FilterSpec):
            name = "bogus"


def test_dummy_filter_on_new_entity_just_works():
    """A filter on an entity nobody has defined produces a working query class.

    This is the regression test for the extensibility requirement: if adding a filter
    or an entity ever needs an edit outside its own registration, this fails.
    """

    class DummySpec(FilterSpec):
        entity = "widget"
        name = "min_sparkle"
        cost = 5
        column = "sparkle"
        field = FieldSpec(annotation=int, ge=0, label="Minimum sparkle", unit="lm")

    REGISTRY.register(DummySpec)

    widget_query = build_query_model("widget", "WidgetQuery")
    q = widget_query(min_sparkle=7)

    assert q.entity == "widget"
    assert [s.name for s in q.steps()] == ["min_sparkle"]
    assert widget_query.model_json_schema()["properties"]["min_sparkle"]["x-unit"] == "lm"
    assert widget_query.model_validate(q.model_dump()) == q
    assert q.explain()[0]["description"] == "min_sparkle = 7"


def test_unknown_filter_error_names_the_field():
    with pytest.raises(UnknownFilterError) as excinfo:
        REGISTRY.get(POST, "min_sparkliness")
    err = excinfo.value
    assert err.field_path == ("min_sparkliness",)
    assert "min_sparkliness" in err.as_dict()["message"]


# ------------------------------------------------------------------------ query model


def test_steps_are_in_cost_order_regardless_of_kwarg_order():
    a = Query(require="cat", min_score=300)
    b = Query(min_score=300, require="cat")
    assert [s.name for s in a.steps()] == ["min_score", "require"]
    assert a.steps() == b.steps()


def test_cache_identity_distinguishes_what_it_should():
    base = Query(min_score=300)
    assert base.steps() == Query(min_score=300).steps()
    assert base.steps() != Query(min_score=301).steps()
    # A different null policy is a different question, so it must not share a cache
    # entry with the default.
    assert base.steps() != Query(min_score=300, on_missing="drop").steps()


def test_set_valued_filters_normalise_order_independently():
    a = Query(ratings={"safe", "questionable"})
    b = Query(ratings={"questionable", "safe"})
    assert a.steps() == b.steps()


def test_when_builds_a_scoped_block():
    q = Query(min_score=100).when(media={"video"}, min_area=921_600, min_duration=5)
    assert len(q.scoped) == 1
    block = q.scoped[0]
    assert block.condition == {"media": {"video"}}
    assert block.overrides == {"min_area": 921_600, "min_duration": 5}


def test_when_requires_both_a_condition_and_an_override():
    with pytest.raises(ValueError, match="needs a condition"):
        Query().when(min_area=100)
    with pytest.raises(ValueError, match="at least one override"):
        Query().when(media={"video"})


def test_when_rejects_unknown_filters():
    with pytest.raises(UnknownFilterError):
        Query().when(media={"video"}, min_glitter=3)


def test_where_adds_filters_and_rejects_unknown_ones():
    q = Query(min_score=10).where(max_score=500)
    assert q.max_score == 500
    assert q.min_score == 10
    with pytest.raises(UnknownFilterError):
        Query().where(nonsense=1)


def test_where_checks_its_values_as_the_constructor_does():
    """It once copied a value in unchecked: text stayed text, and nonsense got through."""
    assert Query().where(min_score="12").min_score == 12
    with pytest.raises(ValidationError):
        Query().where(min_score="high")


def test_queries_are_immutable():
    q = Query(min_score=10)
    with pytest.raises(ValidationError):
        q.min_score = 20


def test_on_missing_mapping_is_validated_against_the_registry():
    Query(min_area=100, on_missing={"min_area": "drop"})  # fine
    with pytest.raises(ValidationError):
        Query(on_missing={"min_area": "maybe"})
    with pytest.raises(ValidationError):
        Query(on_missing={"not_a_filter": "drop"})


def test_extra_keywords_are_rejected_with_a_field_path():
    with pytest.raises(ValidationError) as excinfo:
        Query(min_scores=300)  # typo
    locs = [e["loc"] for e in excinfo.value.errors()]
    assert ("min_scores",) in locs


def test_constraints_produce_structured_errors():
    with pytest.raises(ValidationError) as excinfo:
        Query(min_up_ratio=1.5)
    err = excinfo.value.errors()[0]
    assert err["loc"] == ("min_up_ratio",)
    assert err["input"] == 1.5


# ------------------------------------------------------------------- UI contract R1/R2


def test_validation_is_pure(tmp_path):
    """Building or validating options must not touch the filesystem (R1).

    A UI re-validates a form on every keystroke. If validation created directories,
    it would litter the disk with half-typed folder names.
    """
    before = sorted(os.listdir(tmp_path))
    missing = str(tmp_path / "does" / "not" / "exist")

    ImagePolicy(output_dir=missing, max_short_side=1024)
    DownloadOptions(concurrency=32)
    TagFileOptions(prepend_tags=("a",))
    Profile(name="p", output_dir=missing)
    Query(min_score=1, require="cat")
    DbPaths.of(missing)

    for bad in ({"min_up_ratio": 2.0}, {"top_n": 0}, {"nonsense": 1}):
        with pytest.raises(ValidationError):
            Query(**bad)

    assert sorted(os.listdir(tmp_path)) == before


@pytest.mark.parametrize(
    "model, kwargs",
    [
        (DownloadOptions, {"concurrency": 8, "filename_from": "md5"}),
        (TagFileOptions, {"tag_sep": " ", "remove_tags": frozenset({"x"})}),
        (ImagePolicy, {"max_short_side": 512, "ext": "webp"}),
    ],
)
def test_options_round_trip_through_plain_data(model, kwargs):
    original = model(**kwargs)
    assert model.model_validate(original.model_dump()) == original
    assert model.model_json_schema()["properties"]


def test_profile_round_trips_through_json():
    import json

    profile = Profile(
        name="cats",
        output_dir="out/cats",
        query=Query(min_score=300, require="cat").model_dump(exclude_none=True),
        images=ImagePolicy(max_short_side=1024, ext="webp"),
    )
    restored = Profile.model_validate(json.loads(profile.model_dump_json()))
    assert restored == profile
    assert Query.model_validate(restored.query).min_score == 300


def test_image_policy_normalises_extension():
    assert ImagePolicy(ext="webp").ext == ".webp"
    assert ImagePolicy(ext=".png").ext == ".png"
    assert ImagePolicy().ext == "same"


def test_tag_file_options_reject_unknown_categories():
    """Which names exist is the site's to say, so construction checks only the shape
    and check(site) the names -- with the field path of the bad one."""
    options = TagFileOptions(categories=("artist", "sparkle"))
    with pytest.raises(ConfigError, match="unknown tag category 'sparkle'") as caught:
        options.check()
    assert caught.value.field_path == ("categories", 1)
    with pytest.raises(ValidationError, match="listed twice"):
        TagFileOptions(categories=("artist", "artist"))
    with pytest.raises(ValidationError, match="at least one"):
        TagFileOptions(categories=())
    TagFileOptions(categories=("contributor",)).check()  # e621's category 2


# ------------------------------------------------------------------------------ paths


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("My_Pool_by_Tom/Fun_Circle", "My_Pool_by_Tom_Fun_Circle"),
        ("a\\b", "a_b"),
        ("con", "_con"),
        ("trailing.  ", "trailing"),
        ("", "unnamed"),
        ("...", "unnamed"),
        ('bad:"name"?', "bad__name__"),
    ],
)
def test_safe_name_neutralises_path_separators_and_reserved_names(raw, expected):
    result = safe_name(raw)
    assert result == expected
    assert "/" not in result and "\\" not in result
    assert result


def test_free_space_is_measured_where_the_system_can(tmp_path, monkeypatch):
    """A device such as nul on Windows exists and is no folder: the disk is measured at
    the nearest parent the system can measure, as a plan does, never a traceback."""
    import shutil

    from boorulab import paths

    # One measure: another program may write between two.
    measured = shutil.disk_usage(tmp_path)
    device = tmp_path / "nul"
    device.mkdir()

    def usage(path):
        if Path(path) == device:
            raise OSError(1, "Incorrect function")
        assert Path(path) == tmp_path
        return measured

    monkeypatch.setattr(paths.shutil, "disk_usage", usage)
    assert paths.free_space(device / "x") == measured.free

    def no_disk(path):
        raise OSError(5, "Access is denied")

    monkeypatch.setattr(paths.shutil, "disk_usage", no_disk)
    with pytest.raises(OSError):  # no disk at all: said, not hidden
        paths.free_space(device / "x")


def test_db_paths_are_pure_arithmetic(tmp_path):
    paths = DbPaths.of(tmp_path)
    assert paths.posts.name == "posts"
    assert paths.posts_glob.name == "*.parquet"
    assert paths.pool_members.parent == paths.db_dir
    assert not paths.db_dir.exists()  # constructing created nothing


# ------------------------------------------------------------------------------- stub


def test_generated_stub_is_current():
    """The checked-in .pyi must match the registry, or editors lose autocomplete."""
    result = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "gen_stub.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_library_does_not_print():
    """R5: progress goes through a Reporter, not stdout.

    Presentation modules are exempt -- the entry point, the reporters, and the
    ``cli_*`` command implementations exist precisely to render. Everything else must
    stay silent so a GUI can substitute its own output.

    It is the code that is checked, by its calls to ``print``. An example in a
    docstring may print: the reference shows what a call gives that way.
    """
    import ast

    allowed = {"__main__.py", "reporters.py"}
    offenders = []
    for path in (PROJECT_ROOT / "boorulab").rglob("*.py"):
        if path.name in allowed or path.name.startswith("cli_"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}")
    assert not offenders, f"print() found in library code: {offenders}"


def test_every_pool_criterion_reads_back_as_it_is_written():
    """Criteria text written by the library reads back as the same query, and the app
    writes it the same way: tests/js/criteria_cases.json is checked here and by
    tests/js/widgets.test.mjs, one case for each pool filter and the nested ones."""
    import json
    from pathlib import Path

    from boorulab.operations import jsonable
    from boorulab.options.query import as_query_dict, criteria_text
    from boorulab.registry import POOL

    cases = json.loads(
        (Path(__file__).parent / "js" / "criteria_cases.json").read_text(encoding="utf-8")
    )
    for case in cases:
        value = as_query_dict(case["text"], POOL)
        assert jsonable(value) == case["value"], case["text"]
        assert criteria_text(value) == case["text"]
    named = {part.partition("=")[0] for case in cases for part in case["text"].split("; ")}
    from boorulab.registry import REGISTRY

    assert {spec.name for spec in REGISTRY.for_entity(POOL)} <= named, "a pool filter has no case"
