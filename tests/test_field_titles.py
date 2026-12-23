"""Every setting the app shows in a form has a label written for a reader.

Pydantic titles an untitled field from its name ("Verify Md5", "Tag Sep"), and the app
shows that title as the label. A form field needs ``Field(title=...)`` or an entry in
``boorulab.field_titles.FIELD_TITLES``.
"""

from __future__ import annotations

from pydantic import BaseModel

from boorulab import tagfiles
from boorulab.field_titles import FIELD_TITLES, written_title
from boorulab.options import DownloadOptions, ImagePolicy, ReportOptions, TagFileOptions
from boorulab.options.stage_options import CdnLayout
from boorulab.runner.stages import STAGES


def _form_models() -> list[type[BaseModel]]:
    models: list[type[BaseModel]] = [
        CdnLayout,
        DownloadOptions,
        ImagePolicy,
        ReportOptions,
        TagFileOptions,
    ]
    models += [item.cls for item in tagfiles.OPS]
    models += [spec.options for spec in STAGES if spec.options]
    return list(dict.fromkeys(models))


def _untitled() -> list[str]:
    missing = []
    for model in _form_models():
        for name, info in model.model_fields.items():
            if name == "op":  # a tag step's own name, never shown as a setting
                continue
            explicit = info.title is not None and info.title != written_title(name)
            if not explicit and name not in FIELD_TITLES:
                missing.append(f"{model.__name__}.{name}")
    return missing


def test_every_form_field_has_a_written_title():
    assert _untitled() == []


def test_the_schemas_carry_the_written_titles():
    props = DownloadOptions.model_json_schema()["properties"]
    assert props["verify_md5"]["title"] == "Check each file's md5"
    assert TagFileOptions.model_json_schema()["properties"]["tag_sep"]["title"] == "Between tags"


def test_titles_are_sentence_case_labels():
    for name, title in FIELD_TITLES.items():
        assert title and title[0].isupper(), name
        assert title == title.strip() and not title.endswith("."), name
