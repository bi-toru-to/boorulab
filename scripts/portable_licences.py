"""The licence of everything the Windows portable zip redistributes, and the check of it.

``scripts/portable.lock`` says which packages go into the zip; this says under what
licence each is redistributed, so a package added to the lock without one -- or under a
licence BooruLab cannot pass on beside Apache-2.0 -- fails ``tests/test_portable_licences.py``
in CI before a zip is ever built. ``build_portable.py`` then copies every package's own
licence files into the zip's ``licenses/`` folder, adds the texts named in ``NOTICES``,
and writes ``THIRD-PARTY-NOTICES.txt``.

When ``lock_portable.py`` adds or upgrades a package, check its licence (its metadata's
``License-Expression``, ``License`` or classifiers) and update the table.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

#: Each locked package's licence, as an SPDX expression.
LICENCES = {
    "aiohappyeyeballs": "PSF-2.0",
    "aiohttp": "Apache-2.0 AND MIT",
    "aiosignal": "Apache-2.0",
    "annotated-types": "MIT",
    "attrs": "MIT",
    "cffi": "MIT-0",
    "frozenlist": "Apache-2.0",
    "idna": "BSD-3-Clause",
    "jaraco.classes": "MIT",
    "jaraco.context": "MIT",
    "jaraco.functools": "MIT",
    "keyring": "MIT",
    "markdown-it-py": "MIT",
    "mdurl": "MIT",
    "more-itertools": "MIT",
    "multidict": "Apache-2.0",
    "numpy": "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0",
    "polars": "MIT",
    "polars-runtime-32": "MIT",
    "propcache": "Apache-2.0",
    "pycparser": "BSD-3-Clause",
    "pydantic": "MIT",
    "pydantic_core": "MIT",
    "Pygments": "BSD-2-Clause",
    "pyvips": "MIT",
    "pyvips-binary": "LGPL-3.0-or-later",
    "pywin32-ctypes": "BSD-3-Clause",
    "rich": "MIT",
    "typing-inspection": "MIT",
    "typing_extensions": "PSF-2.0",
    "yarl": "Apache-2.0",
}

#: Licences whose terms are met by shipping the package's own licence files.
PERMISSIVE = {
    "0BSD",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "MIT",
    "MIT-0",
    "PSF-2.0",
    "Zlib",
}

#: Licences that need more than the package ships, and the files in ``licenses/`` that
#: supply it: the licence texts, and what the package bundles and where its source is.
NOTICES = {
    "LGPL-3.0-or-later": ("LGPL-3.0.txt", "GPL-3.0.txt", "libvips-NOTICES.md"),
}


def terms(expression: str) -> list[str]:
    """The licences an SPDX expression of ANDs names."""
    return [part.strip("() ") for part in expression.split(" AND ")]


def locked(lock: Path = HERE / "portable.lock") -> dict[str, str]:
    """The lock's packages and their versions."""
    out = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith("#"):
            name, version = line.split()[0].split("==")
            out[name] = version
    return out


def problems(lock: Path = HERE / "portable.lock") -> list[str]:
    """What stops the zip's licences being honoured; empty when nothing does."""
    found = []
    packages = locked(lock)
    for name in sorted(set(packages) - set(LICENCES)):
        found.append(f"{name} is in the lock with no licence recorded here")
    for name in sorted(set(LICENCES) - set(packages)):
        found.append(f"{name} has a licence recorded but is not in the lock")
    for name, expression in sorted(LICENCES.items()):
        for term in terms(expression):
            if term in NOTICES:
                found += [
                    f"{name} ({term}) needs licenses/{f}, which is missing"
                    for f in NOTICES[term]
                    if not (HERE / "licenses" / f).is_file()
                ]
            elif term not in PERMISSIVE:
                found.append(
                    f"{name} is under {term}, which is not known to be "
                    "redistributable beside Apache-2.0"
                )
    notes = (HERE / "licenses" / "libvips-NOTICES.md").read_text(encoding="utf-8")
    binary = packages.get("pyvips-binary")
    if binary and f"`pyvips-binary` {binary}" not in notes:
        found.append(
            f"licenses/libvips-NOTICES.md describes another pyvips-binary than the lock's {binary}"
        )
    return found


if __name__ == "__main__":
    import sys

    wrong = problems()
    for problem in wrong:
        print(problem)
    print("the portable zip's licences are met" if not wrong else f"{len(wrong)} problem(s)")
    sys.exit(1 if wrong else 0)
