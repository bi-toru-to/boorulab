"""Build the Windows portable zip: an embedded Python, BooruLab and everything it needs,
start.bat and update.bat -- for people without Python. Unzip anywhere, double-click
start.bat; update.bat brings the folder up to the latest release.

    py -3.14 scripts/build_portable.py [--out dist]

Downloads the embeddable Python from python.org and the wheels from PyPI -- about 200 MB
in all -- so the release workflow runs it, not the tests. Both are pinned: the Python by
its version and the SHA-256 python.org publishes for it, the wheels by
scripts/portable.lock (scripts/lock_portable.py), installed with --require-hashes. It
runs on 64-bit Windows with the embedded Python's minor version: pyvips ships only as
source, so pip builds it for the Python it runs on, which must be the zip's kind.
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portable_licences  # noqa: E402  (beside this script, not a package)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from boorulab.updates import ASSET, UPDATE_BAT  # noqa: E402  (what the updater reads)

ROOT = Path(__file__).resolve().parent.parent
#: The embedded Python, and the SHA-256 python.org publishes for its zip. The wheels in
#: the lock are for this version: change the two together, then run lock_portable.py.
PYTHON_VERSION = "3.14.7"
PYTHON_SHA256 = "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15"
LOCK = ROOT / "scripts" / "portable.lock"
EMBED = "https://www.python.org/ftp/python/{v}/python-{v}-embed-amd64.zip"
START = """@echo off
rem BooruLab, portable: the app opens in your browser; close this window to stop it.
cd /d "%~dp0"
"%~dp0python\\python.exe" -m boorulab app %*
rem One line, read whole: update.bat may replace this file while the window waits.
if errorlevel 1 (pause & exit /b 1) else exit /b 0
"""


def version_of_tree() -> str:
    text = (ROOT / "boorulab" / "_version.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.M).group(1)


def check_host() -> None:
    """Refuse a Python unlike the zip's: what pip resolves here is what the zip gets."""
    wanted = tuple(int(part) for part in PYTHON_VERSION.split(".")[:2])
    if (
        sys.platform != "win32"
        or platform.machine().lower() not in ("amd64", "x86_64")
        or sys.version_info[:2] != wanted
    ):
        raise SystemExit(
            f"run this with a 64-bit Windows Python {wanted[0]}.{wanted[1]}, as the zip's"
        )


#: What in a package's dist-info is a licence or a notice to pass on.
_NOTICE_FILE = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors|copyright)")


def write_notices(site: Path, build: Path) -> list[str]:
    """Put every package's own licence files under ``build/licenses/<name>-<version>/``,
    the extra texts a licence needs beside them, and ``THIRD-PARTY-NOTICES.txt`` saying
    what is under which licence. Returns the packages written."""
    licences = {
        name.lower().replace("_", "-"): (name, expression)
        for name, expression in portable_licences.LICENCES.items()
    }
    out = build / "licenses"
    rows, written, missing = [], [], []
    for info in sorted(site.glob("*.dist-info")):
        meta = Parser().parsestr((info / "METADATA").read_text(encoding="utf-8"))
        name, version = meta["Name"], meta["Version"]
        if name.lower() == "boorulab":
            continue  # its own LICENSE and NOTICE are at the zip's top
        recorded = licences.get(name.lower().replace("_", "-"))
        if recorded is None:
            missing.append(f"{name} is in the zip with no licence recorded")
            continue
        files = sorted(f for f in info.rglob("*") if f.is_file() and _NOTICE_FILE.match(f.name))
        if not files:
            missing.append(f"{name} {version} ships no licence file to pass on")
            continue
        folder = out / f"{name}-{version}"
        for path in files:
            target = folder / path.relative_to(info)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, target)
        rows.append(f"{name} {version}: {recorded[1]} -- licenses/{folder.name}/")
        written.append(name)
        for term in portable_licences.terms(recorded[1]):
            for extra in portable_licences.NOTICES.get(term, ()):
                shutil.copy(portable_licences.HERE / "licenses" / extra, out / extra)
                rows.append(f"    and licenses/{extra}")
    if missing:
        raise SystemExit("not built, the licences are not all met:\n  " + "\n  ".join(missing))
    (build / "THIRD-PARTY-NOTICES.txt").write_text(
        "\n".join(
            [
                "BooruLab is under the Apache License 2.0 (LICENSE, NOTICE). The zip also holds:",
                "",
                "Python itself: the Python Software Foundation License -- python/LICENSE.txt.",
                *rows,
                "",
            ]
        ),
        encoding="utf-8",
        newline="\r\n",
    )
    return written


def run(*command: str) -> None:
    print("  $", " ".join(command))
    subprocess.run(command, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", default=str(ROOT / "dist"), help="where the zip goes")
    args = parser.parse_args()
    check_host()
    if wrong := portable_licences.problems(LOCK):
        raise SystemExit("not built:\n  " + "\n  ".join(wrong))
    py = PYTHON_VERSION
    if f"Python {py} " not in LOCK.read_text(encoding="utf-8").splitlines()[0]:
        raise SystemExit(f"{LOCK.name} was made for another Python: run lock_portable.py")
    # One name in every release, so a link to the latest zip never changes; the folder in
    # it is BooruLab, which update.bat keeps current in place.
    version_of_tree()  # the tree says its version, or nothing is built
    name = "BooruLab"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        build = scratch / name
        python_dir = build / "python"
        site = python_dir / "Lib" / "site-packages"
        site.mkdir(parents=True)

        print(f"1. Python {py}, embeddable")
        archive = scratch / "python.zip"
        # urlretrieve has no timeout: a stalled download would hang the release.
        with (
            urllib.request.urlopen(EMBED.format(v=py), timeout=120) as got,  # noqa: S310 -- a fixed https URL, checked by its SHA-256
            open(archive, "wb") as f,
        ):
            shutil.copyfileobj(got, f)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != PYTHON_SHA256:
            raise SystemExit(
                f"the downloaded Python is not the one pinned (SHA-256 {digest}); nothing was built"
            )
        zipfile.ZipFile(archive).extractall(python_dir)
        # The embedded Python ignores site-packages until its ._pth file says otherwise.
        pth = next(python_dir.glob("python*._pth"))
        lines = [
            line
            for line in pth.read_text(encoding="utf-8").splitlines()
            if line.strip() != "#import site"
        ]
        pth.write_text(
            "\n".join([*lines, "Lib\\site-packages", "import site", ""]), encoding="utf-8"
        )

        print("2. BooruLab's wheel")
        wheels = scratch / "wheels"
        run(sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "-q", "-w", str(wheels))
        wheel = next(wheels.glob("boorulab-*.whl"))

        print("3. Its dependencies, as pinned")
        run(
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "--target",
            str(site),
            "--no-deps",
            "--require-hashes",
            "-r",
            str(LOCK),
        )
        run(
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "--target",
            str(site),
            "--no-deps",
            str(wheel),
        )

        print("4. start.bat, the licences, and the zip")
        (build / "start.bat").write_text(START, encoding="utf-8", newline="\r\n")
        (build / "update.bat").write_text(UPDATE_BAT, encoding="utf-8", newline="\r\n")
        for notice in ("LICENSE", "NOTICE"):
            shutil.copy(ROOT / notice, build / notice)
        write_notices(site, build)
        target = out / ASSET
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zipped:
            for path in sorted(build.rglob("*")):
                zipped.write(path, path.relative_to(scratch))
    print(f"wrote {target} ({target.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
