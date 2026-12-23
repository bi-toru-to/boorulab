"""``boorulab schema --of ...``: JSON Schemas a tool can check a collection's file or a site
profile against, made from the same models BooruLab reads them with."""

from __future__ import annotations

import json

from boorulab.__main__ import main
from boorulab.options import Profile
from boorulab.sites import E621


def _schema(capsys, of):
    assert main(["schema", "--of", of]) == 0
    return json.loads(capsys.readouterr().out)


def test_a_saved_collection_is_described_by_its_schema(capsys, tmp_path):
    schema = _schema(capsys, "collection")
    path = tmp_path / "mine.json"
    Profile(name="mine", output_dir="out").save(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert set(saved) <= set(schema["properties"])
    assert schema["properties"]["format_version"]["type"] == "integer"


def test_a_site_profile_is_described_by_its_schema(capsys):
    schema = _schema(capsys, "site")
    assert set(E621.model_dump(mode="json")) <= set(schema["properties"])


def test_a_query_schema_is_still_the_default(capsys):
    assert main(["schema"]) == 0
    assert "min_score" in json.loads(capsys.readouterr().out)["properties"]
