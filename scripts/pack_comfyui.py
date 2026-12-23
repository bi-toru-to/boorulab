"""Build the ComfyUI node pack's archive: the tracked files of ``comfyui/``, with BooruLab's
LICENSE and NOTICE, in a ``comfyui-boorulab/`` folder -- the name ComfyUI's
``custom_nodes`` expects. Unzip it there.

    python scripts/pack_comfyui.py [--out dist] [--tag vX.Y.Z]

``--tag`` refuses to build when the tag is not the version both BooruLab and the pack say,
so a release can never carry files of another version. Run by the release workflow.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = "comfyui-boorulab"
#: What a pack may import beyond the standard library: what ComfyUI itself provides. It
#: installs nothing into ComfyUI's Python, so anything else would fail there.
COMFYUI_PROVIDES = frozenset(
    {
        "aiohttp",
        "comfy",
        "comfy_api",
        "folder_paths",
        "nodes",
        "numpy",
        "PIL",
        "server",
        "torch",
        "torchvision",
    }
)


def foreign_imports(folder: Path) -> list[str]:
    """The pack's imports of anything ComfyUI does not provide, as ``file:line module``;
    imports inside the pack itself (relative ones) are its own."""
    found = []
    for path in sorted(folder.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names and top not in COMFYUI_PROVIDES:
                    found.append(f"{path.relative_to(folder).as_posix()}:{node.lineno} {name}")
    return found


def versions() -> tuple[str, str]:
    """BooruLab's version and the pack's."""
    text = (ROOT / "boorulab" / "_version.py").read_text(encoding="utf-8")
    library = re.search(r'^__version__ = "([^"]+)"', text, re.M).group(1)
    pack = tomllib.loads((ROOT / "comfyui" / "pyproject.toml").read_text(encoding="utf-8"))
    return library, pack["project"]["version"]


def check_tag(tag: str) -> str:
    """The version ``tag`` releases; SystemExit when the files say another."""
    library, pack = versions()
    if tag != f"v{library}" or pack != library:
        raise SystemExit(
            f"the tag {tag} does not match the files: BooruLab {library}, the pack {pack}"
        )
    return library


def build(out: Path) -> Path:
    if foreign := foreign_imports(ROOT / "comfyui"):
        listed = "\n  ".join(foreign)
        raise SystemExit(f"the pack imports what ComfyUI does not provide:\n  {listed}")
    library, _ = versions()
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "comfyui"],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    files = sorted(Path(name) for name in listed.split("\0") if name)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{FOLDER}-{library}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in files:
            zipped.write(ROOT / path, f"{FOLDER}/{path.relative_to('comfyui').as_posix()}")
        for notice in ("LICENSE", "NOTICE"):
            zipped.write(ROOT / notice, f"{FOLDER}/{notice}")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", default=str(ROOT / "dist"), help="where the zip goes")
    parser.add_argument("--tag", help="the release's tag, checked against the versions")
    args = parser.parse_args()
    if args.tag:
        check_tag(args.tag)
    target = build(Path(args.out))
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
