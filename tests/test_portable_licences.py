"""The portable zip passes on the licence of everything it redistributes
(``scripts/portable_licences.py``, ``scripts/build_portable.py``). Runs in CI, so a
package added to the lock under an unrecorded or unsuitable licence fails before any zip
is built."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_portable  # noqa: E402
import portable_licences  # noqa: E402


def test_every_locked_package_has_a_licence_that_is_met():
    assert portable_licences.problems() == []


def test_a_package_without_a_suitable_licence_is_caught(monkeypatch, tmp_path):
    lock = tmp_path / "portable.lock"
    lock.write_text(
        (SCRIPTS / "portable.lock").read_text(encoding="utf-8")
        + "newthing==1.0 --hash=sha256:00\n",
        encoding="utf-8",
    )
    assert portable_licences.problems(lock) == [
        "newthing is in the lock with no licence recorded here"
    ]
    monkeypatch.setitem(portable_licences.LICENCES, "newthing", "GPL-3.0-only")
    assert portable_licences.problems(lock) == [
        "newthing is under GPL-3.0-only, which is not known to be redistributable beside Apache-2.0"
    ]


def _dist(site: Path, name: str, version: str, *files: str) -> None:
    info = site / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n", encoding="utf-8"
    )
    (info / "RECORD").write_text("", encoding="utf-8")
    for file in files:
        (info / file).parent.mkdir(parents=True, exist_ok=True)
        (info / file).write_text(f"{name} licence", encoding="utf-8")


def test_the_zip_carries_each_licence_and_libvips_its_lgpl(tmp_path):
    site, build = tmp_path / "site", tmp_path / "build"
    _dist(site, "pyvips-binary", "8.18.7", "licenses/LICENSE")
    _dist(site, "rich", "15.0.0", "licenses/LICENSE")
    _dist(site, "boorulab", "0.1.0", "licenses/LICENSE")

    assert build_portable.write_notices(site, build) == ["pyvips-binary", "rich"]

    licences = build / "licenses"
    assert (licences / "rich-15.0.0" / "licenses" / "LICENSE").is_file()
    for text in ("LGPL-3.0.txt", "GPL-3.0.txt", "libvips-NOTICES.md"):
        assert (licences / text).read_bytes() == (SCRIPTS / "licenses" / text).read_bytes()
    notices = (build / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
    assert "pyvips-binary 8.18.7: LGPL-3.0-or-later" in notices
    assert "python/LICENSE.txt" in notices and "boorulab" not in notices.split("\n", 1)[1]


def test_a_package_with_no_licence_file_stops_the_build(tmp_path):
    site = tmp_path / "site"
    _dist(site, "rich", "15.0.0")
    with pytest.raises(SystemExit, match="rich 15.0.0 ships no licence file"):
        build_portable.write_notices(site, tmp_path / "build")


def test_ci_installs_the_versions_the_zip_ships():
    import lock_portable

    lock = (SCRIPTS / "portable.lock").read_text(encoding="utf-8")
    written = (SCRIPTS / "constraints.txt").read_text(encoding="utf-8")
    assert written == lock_portable.constraints_text(lock)
