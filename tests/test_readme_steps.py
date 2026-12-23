"""The README's Quick start, followed as written.

Every `boorulab` command in the Quick start's code blocks runs, in the README's order, in a
fresh folder. That folder holds a database built from hand-written exports
(`tests/fixtures.py`), in place of the one step 1 downloads e621's export files for and
builds, and each command must succeed. Three are left out: `boorulab app`, which serves
until stopped, and `boorulab api fetch` and `boorulab db download`, which reach a site. The
Python sample runs too.

A `text` block right after a command's block is what the README says the reader will see:
each of its lines must appear in that command's output, in order. Numbers are compared as
numbers-in-general (the README shows one e621 export's, these exports have their own), path
separators as `/`, runs of spaces as one, and a `…` stands for whatever the output holds
there -- alone on a line, for any number of lines.

`BOORULAB_README_COMMAND` names the command to run them with. CI's docs job sets it to
`boorulab`, the command pipx installed from the checkout, so the steps are followed as a
reader would follow them. It is unset here, where this tree's `python -m boorulab` runs them.

"Using it from Python" is followed too, where `BOORULAB_README_INSTALLS` is set: its
commands download and install BooruLab's requirements (several minutes, a few hundred
megabytes), so CI's docs job sets it and a run of the suite here leaves them out.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixtures import write_quickstart_exports

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
INSTALLED = os.environ.get("BOORULAB_README_COMMAND")
#: Not run here: the app serves until stopped; an API fetch and a download of a site's
#: export files reach a site.
LEFT_OUT = ("boorulab app", "boorulab api ", "boorulab db download")


def quick_start() -> str:
    start = README.index("\n## Quick start\n")
    return README[start : README.index("\n## ", start + 1)]


def blocks(section: str, language: str) -> list[str]:
    return re.findall(rf"^[ \t]*```{language}\n(.*?)^[ \t]*```", section, re.M | re.S)


def commands() -> list[str]:
    lines = [
        line.strip()
        for block in blocks(quick_start(), "bash")
        for line in block.splitlines()
        if line.strip()
    ]
    return [line for line in lines if not line.startswith(LEFT_OUT)]


def steps() -> list[tuple[str, list[str]]]:
    """Each command in the Quick start, with the lines its `text` block says it prints."""
    found: list[tuple[str, list[str]]] = []
    for language, body in re.findall(
        r"^[ \t]*```(bash|text)\n(.*?)^[ \t]*```", quick_start(), re.M | re.S
    ):
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if language == "bash":
            found += [(line, []) for line in lines]
        elif found and not found[-1][1]:
            found[-1] = (found[-1][0], lines)
    return [(c, shown) for c, shown in found if not c.startswith(LEFT_OUT)]


def _normal(text: str) -> str:
    text = text.replace("\\", "/")
    text = re.sub(r"\d[\d,.]*", "#", text)
    return " ".join(text.split())


def _shows(output: str, shown: list[str]) -> str | None:
    """None when every line of ``shown`` is in ``output`` in order, else the first missing one."""
    lines = [_normal(line) for line in output.splitlines()]
    at = 0
    for expected in shown:
        if expected == "…":
            continue
        parts = [_normal(part) for part in expected.split("…")]
        while at < len(lines):
            line, at = lines[at], at + 1
            position = 0
            for part in parts:
                position = line.find(part, position)
                if position < 0:
                    break
                position += len(part)
            else:
                break
        else:
            return expected
    return None


def _installed() -> list[str]:
    """The installed command: a path to the program (a Windows path keeps its backslashes),
    or a command line such as `boorulab` or `python -m boorulab`."""
    assert INSTALLED
    if Path(INSTALLED).is_file():
        return [INSTALLED]
    return shlex.split(INSTALLED, posix=os.name != "nt")


def run(command: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    argv = shlex.split(command)
    assert argv[0] == "boorulab", command
    prefix = _installed() if INSTALLED else [sys.executable, "-m", "boorulab"]
    return subprocess.run(  # noqa: S603 -- the README's own commands, in a temporary folder
        [*prefix, *argv[1:]],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


@pytest.fixture
def reader(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A reader's folder after step 1: the exports in `my_workspace` and the database
    built from them, a config of its own."""
    write_quickstart_exports(tmp_path / "my_workspace")
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
        "POLARS_MAX_THREADS": "2",
        "PYTHONIOENCODING": "utf-8",
    }
    if INSTALLED:
        # conftest.py points PYTHONPATH at this tree; the installed command must use its own copy.
        env.pop("PYTHONPATH", None)
    built = run("boorulab db build --root my_workspace", tmp_path, env)
    assert built.returncode == 0, built.stderr[-2000:]
    return tmp_path, env


def test_step_1_is_the_one_command_that_downloads_builds_and_adds_the_posts_since():
    """The first command that names the workspace makes it: nothing is downloaded by hand
    before it."""
    first = next(
        line.strip()
        for block in blocks(quick_start(), "bash")
        for line in block.splitlines()
        if "my_workspace" in line
    )
    assert first == "boorulab db download --root my_workspace --build --topup"


def test_the_quick_start_has_the_steps_this_test_follows():
    found = commands()
    assert [c.split()[1] for c in found] == ["db", "query", "tags", "get", "profile", "run"], found
    assert all("my_workspace" in c for c in found if c.split()[1] != "profile")


def test_the_quick_start_commands_run_as_written(reader):
    folder, env = reader
    for command, shown in steps():
        done = run(command, folder, env)
        assert done.returncode == 0, f"{command}\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}"
        missing = _shows(done.stdout + "\n" + done.stderr, shown)
        assert missing is None, (
            f"the README says {command!r} prints {missing!r}; it printed:\n{done.stdout[-2000:]}"
            f"\n{done.stderr[-2000:]}"
        )


def test_the_quick_start_says_what_most_commands_print():
    shown = [command for command, lines in steps() if lines]
    assert len(shown) >= len(steps()) - 1, steps()


@pytest.mark.skipif(
    bool(INSTALLED), reason="the sample imports BooruLab, which the docs job's Python lacks"
)
def test_the_quick_start_python_sample_runs(reader):
    folder, env = reader
    build = run("boorulab db build --root my_workspace --threads 4", folder, env)
    assert build.returncode == 0, build.stderr[-2000:]
    (sample,) = blocks(quick_start(), "python")
    # The sample saves its selection over the network; everything before that runs here.
    offline = sample.replace('ws.download(posts, "saved/forest")', 'print(len(posts), "posts")')
    assert offline != sample, "the sample no longer ends with the download this test leaves out"
    script = folder / "sample.py"
    script.write_text(offline, encoding="utf-8")
    done = subprocess.run(  # noqa: S603 -- the README's sample, in a temporary folder
        [sys.executable, str(script)],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.splitlines()[0] == "5"  # forest and river, score 50 or more, no night


def from_python() -> list[str]:
    """The commands of "Using it from Python" for this system: uv's one line, then the
    virtual environment's three steps (each given once for Windows and once for the
    others, told apart by how they write `.venv`'s Python)."""
    start = README.index("\n### Using it from Python\n")
    section = README[start : re.compile(r"\n#{2,3} ").search(README, start + 1).start()]
    lines = [line.strip() for block in blocks(section, "bash") for line in block.splitlines()]
    other = ".venv/" if os.name == "nt" else ".venv\\"
    return [line for line in lines if line and not line.startswith(other)]


def test_using_it_from_python_has_the_steps_this_test_follows():
    found = [command.split()[0] for command in from_python()]
    venv_python = ".venv\\Scripts\\python" if os.name == "nt" else ".venv/bin/python"
    assert found == ["uv", "python", venv_python, venv_python], from_python()
    assert all("path/to/boorulab[" in c for c in from_python() if " install " in c or "--with" in c)


@pytest.mark.skipif(
    not os.environ.get("BOORULAB_README_INSTALLS"),
    reason="downloads and installs BooruLab's requirements: set BOORULAB_README_INSTALLS",
)
def test_using_it_from_python_runs_as_written(tmp_path):
    """Each command runs in a folder holding only the reader's script, with this checkout
    as the `boorulab` folder they cloned, and the script's `import boorulab` works."""
    version = re.search(
        r'^__version__ = "([^"]+)"',
        (ROOT / "boorulab" / "_version.py").read_text(encoding="utf-8"),
        re.M,
    ).group(1)
    (tmp_path / "forest.py").write_text(
        "import boorulab\nprint(boorulab.__version__)\n", encoding="utf-8"
    )
    # Without this tree on the path: the script must find the BooruLab the step installed.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    printed = {}
    for command in from_python():
        # The reader's own folder in place of the README's: with a `/`, as it says to keep.
        written = command.replace("path/to/boorulab", ROOT.as_posix())
        argv = [part.strip('"') for part in shlex.split(written, posix=os.name != "nt")]
        if argv[0] == "python":
            argv[0] = sys.executable
        elif argv[0] == "uv":
            argv[:1] = [shutil.which("uv")] if shutil.which("uv") else [sys.executable, "-m", "uv"]
        else:  # .venv's Python, which a program is started by its whole path
            argv[0] = str(tmp_path / argv[0])
        done = subprocess.run(  # noqa: S603 -- the README's own commands, in a temporary folder
            argv,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1200,
        )
        assert done.returncode == 0, f"{command}\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}"
        printed[command] = done.stdout.strip().splitlines()
    uv_run, _venv, install, run_script = from_python()
    assert printed[uv_run][-1] == version, "uv run: what the script prints"
    # pip's own last line; its notice of a newer pip, when there is one, is an error-stream line.
    assert printed[install][-1].startswith("Successfully installed"), printed[install][-1:]
    assert printed[run_script] == [version], "the virtual environment: what the script prints"


def test_the_readme_lists_its_sections_after_the_first():
    """A table of contents between the opening and the first section, naming every
    section in order: a section added or renamed without it fails here."""
    opening, rest = README.split("\n## ", 1)
    sections = re.findall(r"^## (.+)$", "## " + rest, re.M)
    contents = opening[opening.index("**Contents**") :]
    listed = re.findall(r"\[([^\]]+)\]\(#([^)]+)\)", contents)
    assert [name for name, _ in listed] == sections
    for name, anchor in listed:
        assert anchor == re.sub(r"[^\w -]", "", name).lower().replace(" ", "-"), name


def test_the_readme_opens_with_its_features():
    """As a software page goes: what it is and what it does first, then how to install
    it. The opening already promotes it, so the features follow it at once, grouped with
    it, not after the Quick start. "What to expect" then gives facts about the app, from
    which a reader sees whether it suits them, not kinds of people."""
    sections = re.findall(r"^## (.+)$", README, re.M)
    assert sections[:3] == ["Features", "What to expect", "Install"], sections[:3]
    expect = README[README.index("## What to expect") : README.index("## Install")]
    assert "People who" not in expect and "collectors" not in expect


def test_the_readme_names_the_version_it_covers():
    text = (ROOT / "boorulab" / "_version.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__ = "([^"]+)"', text, re.M).group(1)
    assert f"This README covers BooruLab {version};" in README, (
        f"the README's License section should say it covers BooruLab {version}"
    )
