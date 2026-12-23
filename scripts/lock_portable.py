"""Pin what the Windows portable zip installs: every package, with its SHA-256, for the
embedded Python's version. build_portable.py installs from this lock with
``--require-hashes``, so nothing unpinned or altered reaches the zip.

    py -3.14 scripts/lock_portable.py

Resolves BooruLab's dependencies and its images and keyring extras with
``pip install --dry-run --report`` (network: PyPI only), at the versions installed where it
runs -- the ones the tests ran with -- and writes scripts/portable.lock.
Run it on 64-bit Windows with the embedded Python's minor version, so what resolves here
is what the zip's Python takes: pyvips ships only as source, which pip can only resolve
for the Python it runs on. Run it when releasing, after changing a dependency, or to take
newer versions.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from build_portable import LOCK, PYTHON_VERSION, ROOT, check_host

EXTRAS = ("images", "keyring")


def requirements() -> list[str]:
    """BooruLab's dependencies and those of the extras the zip ships with."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    found = list(project["dependencies"])
    for extra in EXTRAS:
        found += project["optional-dependencies"][extra]
    return found


def tested_versions() -> str:
    """This environment's packages as pip constraints: the zip carries the versions the
    tests ran with, not whatever is newest on the day."""
    frozen = subprocess.run(
        [sys.executable, "-m", "pip", "freeze", "--exclude-editable"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    return "\n".join(line for line in frozen.splitlines() if "==" in line and " @ " not in line)


#: The same versions without hashes, for CI's Python 3.14 jobs to install against.
CONSTRAINTS = LOCK.with_name("constraints.txt")


def constraints_text(lock: str) -> str:
    """The lock's packages at its versions, as pip constraints."""
    pins = [
        line.split()[0] for line in lock.splitlines() if "==" in line and not line.startswith("#")
    ]
    head = (
        "# The versions the portable zip ships (portable.lock), as constraints: CI's Python\n"
        "# 3.14 jobs test them. Written by scripts/lock_portable.py with the lock.\n"
    )
    return head + "\n".join(pins) + "\n"


def write_constraints() -> None:
    text = constraints_text(LOCK.read_text(encoding="utf-8"))
    CONSTRAINTS.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {CONSTRAINTS}")


def main() -> int:
    check_host()
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.json"
        constraints = Path(scratch) / "constraints.txt"
        constraints.write_text(tested_versions(), encoding="utf-8")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--dry-run",
                "--quiet",
                "--ignore-installed",
                "--report",
                str(report),
                "-c",
                str(constraints),
                *requirements(),
            ],
            check=True,
        )
        items = json.loads(report.read_text(encoding="utf-8"))["install"]
    lines = [
        f"# For the embedded Python {PYTHON_VERSION} (win_amd64), by "
        "scripts/lock_portable.py: run it again rather than editing.",
        "",
    ]
    for item in sorted(items, key=lambda i: i["metadata"]["name"].lower()):
        archive = item["download_info"]["archive_info"]
        sha256 = archive.get("hashes", {}).get("sha256") or archive["hash"].split("=", 1)[1]
        meta = item["metadata"]
        lines.append(f"{meta['name']}=={meta['version']} --hash=sha256:{sha256}")
    LOCK.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {LOCK} ({len(items)} packages)")
    write_constraints()
    # A new package, or a new licence, is said now rather than when the zip is built.
    import portable_licences

    for item in items:
        meta = item["metadata"]
        recorded = portable_licences.LICENCES.get(meta["name"])
        found = (
            meta.get("license_expression")
            or meta.get("license")
            or ", ".join(c for c in meta.get("classifier", []) if c.startswith("License ::"))
        )
        if recorded is None or (found and found != recorded):
            print(
                f"  check the licence of {meta['name']} {meta['version']}: its metadata "
                f"says {found or 'nothing'}, portable_licences.py {recorded or 'nothing'}"
            )
    wrong = portable_licences.problems(LOCK)
    for problem in wrong:
        print("  " + problem)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
