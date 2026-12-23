"""The UI-readiness contract, checked as assertions rather than asserted in prose.

R1-R9 are the rules that let a GUI be layered on later without rework. They are easy
to state and easy to break silently -- a stage that prints, an options model that
stops round-tripping, a piece of state that migrates back to a module global. This
file is the regression net for all of them, across everything built so far rather
than per phase.
"""

from __future__ import annotations

import ast
import inspect
import os
import time
from pathlib import Path

import pytest

from boorulab import (
    CdnLayout,
    DownloadOptions,
    ImagePolicy,
    Profile,
    Query,
    TagFileOptions,
    Workspace,
)
from boorulab.errors import ConfigError, BooruLabError
from boorulab.events import NEVER_CANCELLED, Cancellation, CollectingReporter
from boorulab.registry import POST, REGISTRY, schema_rows

from . import fixtures

OPTION_MODELS = [CdnLayout, DownloadOptions, TagFileOptions, ImagePolicy]


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("gui_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


# ------------------------------------------------------- R1: validation is pure


def test_nothing_in_the_read_path_touches_the_disk(tmp_path, ws):
    """Extends the options-level purity check to the query and download planning.

    A UI shows a live count and a preview of what a run would write while the user is
    still typing. None of that may create anything.
    """
    before = sorted(os.listdir(tmp_path))
    target = tmp_path / "not" / "yet"

    query = Query(min_score=1, require="cat")
    ws.count(query)
    ws.preview(query, 3)
    ws.explain(query)
    ws.plan_download(ws.collect(query), target, DownloadOptions())

    assert sorted(os.listdir(tmp_path)) == before
    assert not target.exists()


# ---------------------------------------------- R2/R3: plain data, and a schema


@pytest.mark.parametrize("model", OPTION_MODELS)
def test_every_options_model_round_trips_and_has_a_schema(model):
    original = model()
    assert model.model_validate(original.model_dump()) == original
    schema = model.model_json_schema()
    assert schema["properties"], model.__name__
    # Every field a UI would render carries a description to render it with.
    undocumented = [
        name
        for name, spec in schema["properties"].items()
        if not spec.get("description") and not spec.get("allOf") and not spec.get("$ref")
    ]
    assert not undocumented, f"{model.__name__} fields with no help text: {undocumented}"


def test_a_nested_options_model_survives_json():
    """CdnLayout sits inside DownloadOptions, which is where round-tripping usually
    breaks: a nested model that comes back as a dict compares unequal."""
    import json

    options = DownloadOptions(cdn=CdnLayout(base_url="https://host/data", variant="sample"))
    revived = DownloadOptions.model_validate(json.loads(json.dumps(options.model_dump())))
    assert revived == options
    assert isinstance(revived.cdn, CdnLayout)
    assert "$defs" in DownloadOptions.model_json_schema()


def test_a_profile_carries_the_whole_run_as_json(tmp_path):
    """The unit a UI's "save profile" button writes.

    json.dumps(profile.model_dump()) raises TypeError, because several fields are
    frozensets -- the obvious call is the wrong one, so the round trip is a method.
    """
    import json

    profile = Profile(
        name="nature",
        query=Query(min_score=300, require="cat", ratings={"safe"}).model_dump(exclude_none=True),
        download=DownloadOptions(concurrency=8, cdn=CdnLayout(variant="sample")),
        tag_files=TagFileOptions(remove_tags=frozenset({"comic"})),
    )

    revived = Profile.from_json(profile.to_json())
    assert revived == profile
    assert revived.build_query(Query).min_score == 300
    assert revived.download.cdn.variant == "sample"
    assert revived.tag_files.remove_tags == frozenset({"comic"})

    written = profile.save(tmp_path / "profiles" / "nature.json")
    assert Profile.load(written) == profile
    # And it really is JSON a UI could hand to anything else.
    assert json.loads(written.read_text(encoding="utf-8"))["name"] == "nature"


# --------------------------------------------------------- R4: structured errors


def test_errors_carry_a_field_path_a_widget_can_be_highlighted_from():
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as caught:
        Query(min_up_ratio=2.0)
    assert caught.value.errors()[0]["loc"] == ("min_up_ratio",)

    with pytest.raises(ValidationError) as caught:
        DownloadOptions(cdn=CdnLayout(base_url="not-a-url"))
    assert "base_url" in str(caught.value)


def test_domain_errors_serialise_for_a_ui():
    error = ConfigError("bad", field_path=("min_score",), input_value=-1)
    payload = error.as_dict()
    assert payload["field_path"] == ["min_score"]
    assert payload["input_value"] == -1
    assert issubclass(ConfigError, BooruLabError)


# ---------------------------------------------------------------- R5: no printing


def test_no_stage_writes_to_a_terminal():
    """Checked over the package, not per module, so a new stage cannot slip through."""
    # The command-line modules are the terminal front end, so they may print; the rule
    # is the cli_ prefix rather than a list, so the next subcommand needs no edit here.
    allowed = {"__main__.py", "reporters.py"}
    offenders = []
    for path in (Path(__file__).resolve().parents[1] / "boorulab").rglob("*.py"):
        if path.name in allowed or path.name.startswith("cli_"):
            continue
        # The code's own calls: an example in a docstring may print what a call gives.
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                offenders.append(f"{path}:{node.lineno}")
    assert not offenders, offenders


def test_progress_is_events_a_ui_can_render():
    from boorulab.events import Stage, StageFinished

    reporter = CollectingReporter()
    with Stage("demo", reporter=reporter, total=2, unit="things") as stage:
        stage.advance()
        stage.advance()
    kinds = [type(e).__name__ for e in reporter.events]
    assert kinds[0] == "StageStarted" and kinds[-1] == "StageFinished"
    assert reporter.of_type(StageFinished)[0].done == 2


# ------------------------------------------------------------- R6: cancellation


def test_the_shared_default_token_cannot_be_poisoned():
    """A stray cancel() on the shared default would abort every future stage.

    It is the default for any stage not given a token, so the failure would surface
    far from its cause and with nothing to point at.
    """
    with pytest.raises(RuntimeError, match="cannot be cancelled"):
        NEVER_CANCELLED.cancel()
    assert not NEVER_CANCELLED.is_cancelled


def test_a_cancellation_token_is_independent_per_run():
    first, second = Cancellation(), Cancellation()
    first.cancel()
    assert first.is_cancelled and not second.is_cancelled


# ------------------------------------------------- R7: no module-level run state


def test_mutable_run_state_lives_on_the_workspace(tmp_path_factory):
    """Two workspaces in one process must not see each other's caches.

    No state lives in module globals, so nothing depends on how the library was
    first entered.
    """
    from boorulab.db import build_database

    roots = []
    for name in ("a", "b"):
        root = tmp_path_factory.mktemp(f"iso_{name}")
        fixtures.write_all(root / "samples")
        build_database(root)
        roots.append(root)

    one, two = Workspace(roots[0]).load_db(), Workspace(roots[1]).load_db()
    one.collect(Query(min_score=1))
    assert len(one.cache) > 0
    assert len(two.cache) == 0
    assert one.cache is not two.cache
    assert one.vocab is not two.vocab


def test_the_registry_is_the_one_deliberate_global():
    """It is populated at import and only appended to, which is what a plugin point is.

    Anything else module-level and mutable would be per-run state in the wrong place,
    so this pins the exception rather than leaving it implicit.
    """
    import boorulab.cache
    import boorulab.collect
    import boorulab.download
    import boorulab.engine
    import boorulab.runner
    import boorulab.workspace

    for module in (
        boorulab.cache,
        boorulab.collect,
        boorulab.download,
        boorulab.engine,
        boorulab.runner,
        boorulab.workspace,
    ):
        for name, value in vars(module).items():
            if name.startswith("__") or inspect.ismodule(value):
                continue
            if isinstance(value, (dict, list, set)) and not name.isupper():
                pytest.fail(f"{module.__name__}.{name} is mutable module state")


# ------------------------------------------------- R8: cheap interactive feedback


def test_count_is_cheap_enough_to_follow_a_slider(ws):
    """The figure behind a live "N posts match" label."""
    started = time.perf_counter()
    for score in range(0, 10):
        ws.count(Query(min_score=score))
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0, f"ten counts took {elapsed:.2f}s"


def test_preview_returns_rows_a_table_can_show(ws):
    frame = ws.preview(Query(min_score=1), 3)
    assert frame.height <= 3
    assert {"id", "score", "rating", "media_type"} <= set(frame.columns)


# ------------------------------------------------------- R9: introspection


def test_a_ui_can_enumerate_the_filters_without_hardcoding_them():
    rows = schema_rows(POST)
    assert rows
    for row in rows:
        assert row["name"] and "cost" in row
    # The generated query exposes exactly the registered filters as fields.
    fields = set(Query.model_fields)
    assert {spec.name for spec in REGISTRY.for_entity(POST)} <= fields


def test_tag_search_can_drive_an_autocomplete(ws):
    hits = ws.search_tags("ca", limit=5)
    assert hits and all({"name", "category", "post_count"} <= set(h) for h in hits)


def test_a_query_can_explain_itself_before_being_run(ws):
    rows = Query(min_score=10, require="cat", sort_by="score_desc", top_n=5).explain()
    assert [r["name"] for r in rows][:2] == ["min_score", "require"]
    assert rows[-1]["name"] == "sort"


def test_db_status_is_data_not_a_printout(ws):
    import dataclasses

    status = ws.db_status()
    assert dataclasses.is_dataclass(status)
    assert hasattr(status, "ready")


def test_a_download_report_is_inspectable_as_data(ws):
    from boorulab.download import DownloadReport

    report = DownloadReport.empty("out")
    payload = report.as_dict()
    assert {"counts", "requested", "complete"} <= set(payload)
    assert report.df.columns == ["id", "status", "path", "bytes", "url", "reason"]


def test_set_operations_are_available_to_a_ui_as_named_methods(ws):
    """A GUI cannot type ``a | b``; it needs methods to bind buttons to."""
    a = ws.collect(Query(require="cat"))
    b = ws.collect(Query(require="solo"))
    for name in ("union", "intersect", "difference", "symmetric_difference"):
        assert callable(getattr(a, name))
        assert len(getattr(a, name)(b)) >= 0
