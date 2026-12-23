"""The registries' promises, checked over everything registered rather than a sample.

A filter is "one class plus one test" only if the machinery around it really is derived
from the registration: the query keyword, the JSON Schema a UI renders, the CLI flag,
the cache identity, the round trip through plain data, and an expression that runs
against the real columns. Each test here walks every registered filter of every entity,
so a new filter -- or a new entity -- is held to all of it with no edit to this file,
except where a value has to be chosen for it (``SAMPLES``), and then the failure says so.
"""

from __future__ import annotations

import argparse
import json

import pytest

from boorulab import Query, Workspace
from boorulab.options import query_model
from boorulab.registry import POOL, POST, REGISTRY, cli_flag
from boorulab.runner import STAGES, describe_stages

from . import fixtures


def _sample_lists() -> tuple[str, str]:
    """Two post-list files, by path, for the list filters' sample values. They are made
    when the module is read, before any fixture, and removed when the run ends."""
    import atexit
    import shutil
    import tempfile
    from pathlib import Path

    folder = Path(tempfile.mkdtemp(prefix="boorulab-lists-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    (folder / "one.txt").write_text("1\n", encoding="utf-8")
    (folder / "two.txt").write_text("2\n", encoding="utf-8")
    return str(folder / "one.txt"), str(folder / "two.txt")


_ONE, _TWO = _sample_lists()

#: Opposite ends that are deliberately not registered, with the reason. A filter with
#: a ``min_`` and no ``max_`` (or an ``_after`` and no ``_before``) fails the suite
#: until it gets its twin or an entry here -- so the symmetry stays true rather than
#: describing the day it was checked.
DECLINED_OPPOSITES: dict[str, str] = {}

#: Two different values, valid against the fixture database, for each filter whose
#: values cannot be derived from its field's type and bounds.
SAMPLES: dict[tuple[str, str], tuple] = {
    (POST, "in_lists"): ((_ONE,), (_TWO,)),
    (POST, "pools"): ((1,), (2,)),
    (POST, "not_in_lists"): ((_ONE,), (_TWO,)),
    (POST, "ratings"): ({"safe"}, {"questionable"}),
    (POST, "extensions"): ({"jpg"}, {"png"}),
    (POST, "exclude_extensions"): ({"jpg"}, {"png"}),
    (POST, "media"): ({"image"}, {"video"}),
    (POST, "min_date"): ("2020", "2020-06"),
    (POST, "max_date"): ("2020", "2020-06"),
    (POST, "require"): ("cat", "dog"),
    (POST, "exclude"): ("cat", "dog"),
    (POST, "in_pool"): ({"categories": ["series"]}, {"categories": ["collection"]}),
    (POOL, "categories"): ({"series"}, {"collection"}),
    (POOL, "created_after"): ("2020", "2020-03"),
    (POOL, "created_before"): ("2020", "2020-03"),
    (POOL, "dominant_rating"): ({"s"}, {"q"}),
    (POOL, "dominant_media"): ({"image"}, {"video"}),
    (POOL, "name"): ("cat comic", "dog"),
    (POOL, "name_matches"): ("Cat*", "Dog*"),
    (POOL, "any_top_tag"): ("cat", "dog"),
    (POOL, "all_top_tags"): ("cat", "dog"),
    (POOL, "description_contains"): ("comic", "collection"),
    (POOL, "any_post"): ({"require": "cat"}, {"require": "dog"}),
    (POOL, "all_posts"): ({"require": "cat"}, {"require": "dog"}),
    (POOL, "frac_posts"): ((Query(require="cat"), 0.5), (Query(require="cat"), 0.9)),
}

#: The subcommands whose flags are generated from each entity's filters.
COMMANDS = {POST: ("query", "get"), POOL: ("pools",)}


def every_filter():
    """The library's own filters, for every entity. Filters other tests register --
    a dummy on an invented entity, say -- are their authors' business, and the
    registry being append-only means they would otherwise leak in by test order."""
    return [
        (entity, spec)
        for entity in REGISTRY.entities()
        for spec in REGISTRY.for_entity(entity)
        if type(spec).__module__.startswith("boorulab.")
    ]


def sample_values(entity: str, spec) -> tuple:
    if (entity, spec.name) in SAMPLES:
        return SAMPLES[(entity, spec.name)]
    field = spec.field
    kind = field.annotation
    if kind is bool:
        return (True, False)
    if kind in (int, float):
        low = next((b for b in (field.ge, field.gt) if b is not None), 0)
        high = next((b for b in (field.le, field.lt) if b is not None), None)
        if kind is float and high is not None:
            return (low + (high - low) / 4, low + (high - low) / 2)
        return (kind(low) + 1, kind(low) + 2)
    if kind is tuple:
        return ((1,), (2,))
    pytest.fail(f"{entity} filter {spec.name!r} needs two sample values in SAMPLES")


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("contract_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def _ids(item):
    entity, spec = item
    return f"{entity}.{spec.name}"


# ------------------------------------------------------------------- the filters


def test_every_bound_has_its_opposite_or_a_reason():
    pairs = (
        ("min_", "max_", "prefix"),
        ("max_", "min_", "prefix"),
        ("_after", "_before", "suffix"),
        ("_before", "_after", "suffix"),
    )
    missing = []
    for entity in REGISTRY.entities():
        names = {spec.name for e, spec in every_filter() if e == entity}
        for name in sorted(names):
            for this, that, where in pairs:
                if where == "prefix" and name.startswith(this):
                    twin = that + name[len(this) :]
                elif where == "suffix" and name.endswith(this):
                    twin = name[: -len(this)] + that
                else:
                    continue
                if twin not in names and name not in DECLINED_OPPOSITES:
                    missing.append(f"{entity}.{name} has no {twin}")
    assert not missing, missing


def test_the_declined_table_is_not_stale():
    registered = {spec.name for _, spec in every_filter()}
    assert set(DECLINED_OPPOSITES) <= registered


@pytest.mark.parametrize("item", every_filter(), ids=_ids)
def test_every_filter_is_a_keyword_with_a_schema_and_a_flag(item):
    entity, spec = item
    model = query_model(entity)
    schema = model.model_json_schema()["properties"]
    assert spec.name in schema
    assert schema[spec.name].get("x-cost") == spec.cost
    assert schema[spec.name].get("title"), "a UI needs a label"

    from boorulab.__main__ import build_parser

    subcommands = next(
        a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction)
    ).choices
    for command in COMMANDS[entity]:
        assert cli_flag(spec.name) in subcommands[command]._option_string_actions, (
            f"boorulab {command} has no {cli_flag(spec.name)}"
        )


@pytest.mark.parametrize("item", every_filter(), ids=_ids)
def test_every_filter_round_trips_and_keys_by_its_value(item):
    entity, spec = item
    model = query_model(entity)
    first, second = (model(**{spec.name: v}) for v in sample_values(entity, spec))
    for query in (first, second):
        assert model.model_validate(json.loads(query.model_dump_json())) == query
        assert model.model_validate(query.model_dump()) == query
    assert first.steps() != second.steps(), "two values must not share a cache entry"
    assert first.steps() == model(**{spec.name: sample_values(entity, spec)[0]}).steps()


@pytest.mark.parametrize("item", every_filter(), ids=_ids)
def test_every_filter_runs_against_the_database(ws, item):
    """The expression meets real columns: no filter is registered against a column the
    build does not write."""
    entity, spec = item
    model = query_model(entity)
    for value in sample_values(entity, spec):
        query = model(**{spec.name: value})
        counted = ws.count(query) if entity == POST else ws.count_pools(query)
        assert counted >= 0


# -------------------------------------------------------------------- the stages


def test_every_stage_describes_itself_for_a_ui():
    rows = describe_stages()
    assert [r["name"] for r in rows] == [s.name for s in STAGES]
    for row in rows:
        assert row["label"] and row["help"], row["name"]
        json.dumps(row)


def test_the_built_in_stages_read_the_profiles_own_fields():
    from boorulab import Profile

    for name, field in (("download", "download"), ("tag_files", "tag_files"), ("resize", "images")):
        spec = STAGES.lookup(name)
        assert spec.profile_field == field and field in Profile.model_fields
        assert spec.options is type(getattr(Profile(name="x"), field))


def test_a_filter_registered_after_a_query_was_made_is_not_ignored(tmp_path):
    """A script may register a filter after it has imported ``Query`` and made a query.
    ``.where()`` then moves the query to the class that has the filter's field, and
    ``boorulab.Query`` gives that class: the filter's value was once left out of the
    search without a word. Run on its own, so the filter is in no other test's registry."""
    import os
    import subprocess
    import sys

    fixtures.write_quickstart_exports(tmp_path / "ws")
    code = """
import polars as pl
import boorulab
from boorulab import POST, FieldSpec, FilterSpec, Query, Workspace, register_filter
from boorulab.db import build_database

build_database("ws")
ws = Workspace("ws").load_db()
before = Query(require="forest")

@register_filter
class WiderThan(FilterSpec):
    entity = POST
    name = "wider_than"
    column = "image_width"
    field = FieldSpec(annotation=int, label="Wider than", help="Skip narrower pictures.")

    def expr(self, value, ctx):
        return pl.col("image_width") > value

narrowed = before.where(wider_than=5000)
print(ws.count(before), ws.count(narrowed), narrowed.require == before.require)
print(ws.count(boorulab.Query(wider_than=5000)), ws.count(boorulab.Query(wider_than=1000)))
"""
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={**os.environ, "BOORULAB_CONFIG_DIR": str(tmp_path / "config")},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.stdout.split("\n")[-3:-1] == ["10 0 True", "0 12"], done.stdout + done.stderr
