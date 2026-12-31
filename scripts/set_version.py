"""Set BooruLab's version everywhere a release names it, in one step:

- boorulab/_version.py and comfyui/pyproject.toml (the tag must match both);
- the README's "This README covers BooruLab X;" line, and the same line of its translations;
- every docs page's front matter: ``version`` -- so read the pages whose features changed
  before you tag;
- the generated reference pages (scripts/docs_reference.py), which carry it too;
- the "Checked against" line that ends each page beside the code (``BESIDE``). Like the
  site's footer it names no date.

    python scripts/set_version.py 0.1.1

The CHANGELOG's entry is yours to write and date. The tests check every one of these
places names the version in boorulab/_version.py.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
#: Pages outside the docs site that end with "Checked against BooruLab X by OWNER."
BESIDE = (
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "comfyui/README.md",
    "boorulab/i18n/kit_files/README.md",
    "boorulab/skill/SKILL.md",
    "extensions/README.md",
    "extensions/SECURITY.md",
    "extensions/CHANGELOG.md",
    "extensions/*/README.md",
)
CHECKED_LINE = r"^Checked against BooruLab [0-9.]+ by (\S+)\.$"


def beside() -> list[Path]:
    found = []
    for pattern in BESIDE:
        found += sorted(p for p in ROOT.glob(pattern) if p.is_file())
    # Of the extensions' folders, only the extensions themselves (each has its project file).
    return [p for p in found if _is_page(p)]


def _is_page(path: Path) -> bool:
    folder = path.parent
    return folder.parent.name != "extensions" or (folder / "pyproject.toml").is_file()


def swap(path: Path, pattern: str, new: str, *, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    changed, n = re.subn(pattern, new, text, flags=re.M)
    if n < count:
        raise SystemExit(f"{path.relative_to(ROOT)}: found {n} of {pattern!r}, expected {count}")
    path.write_text(changed, encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("version", help="the new version, X.Y.Z")
    args = parser.parse_args()
    if not VERSION.match(args.version):
        raise SystemExit("a version is X.Y.Z, such as 0.1.1")
    new = args.version
    swap(ROOT / "boorulab" / "_version.py", r'^__version__ = "[^"]+"', f'__version__ = "{new}"')
    swap(ROOT / "comfyui" / "pyproject.toml", r'^version = "[^"]+"', f'version = "{new}"')
    swap(
        ROOT / "README.md",
        r"This README covers BooruLab [0-9.]+;",
        f"This README covers BooruLab {new};",
    )
    for page in sorted(ROOT.glob("README.*.md")):
        swap(page, r"^(Apache-2\.0.* BooruLab )\d+\.\d+\.\d+", rf"\g<1>{new}")
    for page in beside():
        swap(page, CHECKED_LINE, rf"Checked against BooruLab {new} by \1.")
    pages = 0
    for page in sorted((ROOT / "docs").rglob("*.md")):
        text = page.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            continue
        end = text.index("\n---\n", 4)
        head = re.sub(r"^version: .*$", f"version: {new}", text[:end], flags=re.M)
        page.write_text(head + text[end:], encoding="utf-8", newline="\n")
        pages += 1
    # The generated pages read the version from the code just written.
    subprocess.run([sys.executable, str(ROOT / "scripts" / "docs_reference.py")], check=True)
    print(f"BooruLab {new}: the version files, the README and {pages} docs pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
