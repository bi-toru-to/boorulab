"""The release's own tools: the ComfyUI pack's archive (``scripts/pack_comfyui.py``)."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import pack_comfyui  # noqa: E402


def test_the_pack_imports_only_what_comfyui_provides(tmp_path):
    assert pack_comfyui.foreign_imports(ROOT / "comfyui") == []
    (tmp_path / "nodes.py").write_text(
        "import os\nimport polars\nfrom . import bridge\n", encoding="utf-8"
    )
    assert pack_comfyui.foreign_imports(tmp_path) == ["nodes.py:2 polars"]


def test_the_archive_is_the_pack_in_its_folder_with_the_licence(tmp_path):
    target = pack_comfyui.build(tmp_path)
    library, pack = pack_comfyui.versions()
    assert target.name == f"comfyui-boorulab-{library}.zip" and pack == library
    names = zipfile.ZipFile(target).namelist()
    assert all(n.startswith("comfyui-boorulab/") for n in names)
    assert {
        "comfyui-boorulab/__init__.py",
        "comfyui-boorulab/LICENSE",
        "comfyui-boorulab/NOTICE",
    } <= set(names)


def test_a_tag_of_another_version_is_refused():
    library, _ = pack_comfyui.versions()
    assert pack_comfyui.check_tag(f"v{library}") == library
    with pytest.raises(SystemExit, match="does not match"):
        pack_comfyui.check_tag("v999.0.0")
