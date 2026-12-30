"""The docs site's procedure pages, followed as written, as tests/test_readme_steps.py follows
the README's Quick start.

Each page's `boorulab` commands run in its order, in a fresh folder with a config of its own,
and each must succeed; a `text` block right after one is what it prints (compared as the
Quick start's are). What a page has the reader do by hand is done here in their place: the
exports downloaded (`tests/fixtures.py`), a profile saved into the sites folder, a kit's
translation written. Left out: what reaches a site (`boorulab api …`, `boorulab db download`,
`boorulab db update`).

`BOORULAB_README_COMMAND`, as for the README, names the command to run them with; CI's docs
job runs this file with the command pipx and uv installed. The Python samples import
BooruLab, so they run only here, with this tree's.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
from pathlib import Path

import pytest

from tests.fixtures import QUICKSTART_POSTS, write_quickstart_exports
from tests.test_readme_steps import INSTALLED, _shows, run

DOCS = Path(__file__).resolve().parents[1] / "docs"
LEFT_OUT = ("boorulab api ", "boorulab db download", "boorulab db update")


def page(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def code(text: str, language: str) -> list[str]:
    return re.findall(rf"^[ \t]*```{language}\n(.*?)^[ \t]*```", text, re.M | re.S)


def steps(text: str) -> list[tuple[str, list[str]]]:
    """Each command in ``text``'s bash blocks, with the lines its `text` block says it prints."""
    found: list[tuple[str, list[str]]] = []
    for language, body in re.findall(r"^[ \t]*```(bash|text)\n(.*?)^[ \t]*```", text, re.M | re.S):
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if language == "bash":
            found += [(line, []) for line in lines]
        elif found and not found[-1][1]:
            found[-1] = (found[-1][0], lines)
    return [(c, shown) for c, shown in found if not c.startswith(LEFT_OUT)]


#: A check that finds something to report says so in its exit code too, as a page's check
#: of a file just started does: what it prints is what the page shows.
REPORTS = ("boorulab locale check",)


def follow(text: str, folder: Path, env: dict[str, str]) -> list[str]:
    """Run every step of ``text``; returns each command's output."""
    printed = []
    for command, shown in steps(text):
        done = run(command, folder, env)
        output = done.stdout + "\n" + done.stderr
        allowed = (0, 1) if command.startswith(REPORTS) else (0,)
        assert done.returncode in allowed, f"{command}\n{output[-3000:]}"
        missing = _shows(output, shown)
        assert missing is None, f"the page says {command!r} prints {missing!r}:\n{output[-2000:]}"
        printed.append(output)
    return printed


@pytest.fixture
def reader(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A fresh folder and a config of its own, as the README's test gives the reader."""
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
        "POLARS_MAX_THREADS": "2",
        "PYTHONIOENCODING": "utf-8",
    }
    if INSTALLED:
        env.pop("PYTHONPATH", None)  # the installed command uses its own copy
    write_quickstart_exports(tmp_path / "my_workspace")
    return tmp_path, env


# -- Build a database --------------------------------------------------------------------


def test_build_a_database_has_the_steps_this_test_follows():
    found = [c.split()[1:3] for c, _ in steps(page("sites/build-a-database.md"))]
    assert found == [["db", "build"], ["db", "export"], ["db", "build"]], found


def test_build_a_database_runs_as_written(reader):
    folder, env = reader
    write_quickstart_exports(folder / "e621")  # steps 1 and 2: the folder and its exports
    follow(page("sites/build-a-database.md"), folder, env)
    assert (folder / "e621" / "db" / "tags.parquet").is_file()
    assert (folder / "forest_copy" / "db" / "tags.parquet").is_file()


# -- Add a site ----------------------------------------------------------------------------


def _mybooru_exports(folder: Path) -> None:
    """Exports with the columns step 2's profile reads, as mybooru would publish them."""
    folder.mkdir(parents=True)
    posts = "post_id,hash,rating,tags,extension,points\n" + "".join(
        f"{i},{f'{i:x}' * 32 if i < 10 else 'c' * 32},g,{tags},png,{i}\n"
        for i, tags in enumerate(("forest river", "forest", "river night"), start=1)
    )
    tags = "name,type,count\nforest,0,2\nriver,0,2\nnight,0,1\n"
    for stem, text in (("posts", posts), ("tags", tags)):
        with gzip.open(folder / f"{stem}-2026-01-01.csv.gz", "wt", encoding="utf-8") as file:
            file.write(text)


def test_add_a_site_has_the_steps_this_test_follows():
    text = page("sites/add-a-site.md")
    assert len(code(text, "json")) == 2, "step 2's profile, and a built-in site's changed rule"
    found = [c for c, _ in steps(text)]
    assert found == [
        "boorulab sites",
        "boorulab site mybooru",
        "boorulab db build --root mybooru",
        "boorulab site e621 --save",
    ]


def test_add_a_site_runs_as_written(reader):
    folder, env = reader
    text = page("sites/add-a-site.md")
    profile, changed_rule = code(text, "json")
    sites = Path(env["BOORULAB_CONFIG_DIR"]) / "sites"
    sites.mkdir(parents=True)
    (sites / "mybooru.json").write_text(profile, encoding="utf-8")  # step 3
    _mybooru_exports(folder / "mybooru")  # step 5: its exports, in a workspace folder
    listed, shown, _built, _saved = follow(text, folder, env)
    assert re.search(r"^\s*mybooru\s+exports", listed, re.M), listed
    assert "My booru" in shown
    counted = run("boorulab query --root mybooru --require forest", folder, env)
    assert counted.returncode == 0, counted.stderr
    assert "2 posts match" in counted.stdout
    # The file the last command saved holds the rule the page shows, but for the new name.
    rule = json.loads((sites / "e621.json").read_text("utf-8"))["exports"]["posts"]["drop_rows"]
    rule["sources"].append("deleted")
    assert json.loads("{" + changed_rule + "}") == {"drop_rows": rule}


@pytest.mark.skipif(bool(INSTALLED), reason="the sample imports BooruLab")
def test_add_a_site_extra_table_sample_registers_its_table():
    from boorulab.sites.tables import EXTRA_TABLES

    (sample,) = code(page("sites/add-a-site.md"), "python")
    assert "post_info" not in EXTRA_TABLES.names("mybooru")
    exec(compile(sample, "add-a-site.md", "exec"), {})  # noqa: S102 -- the page's own sample
    try:
        table = EXTRA_TABLES.get("post_info", "mybooru")
        assert table.site == "mybooru"
    finally:
        EXTRA_TABLES.discard("post_info", "mybooru")


# -- Site modules (the reference page's hook samples) ----------------------------------------


def _hook_sample(hook: str):
    """The function site-modules.md's sample gives ``hook``, defined as the page writes it
    (everything before its ``register_site`` line, whose ``...`` stands for the rest)."""
    for sample in code(page("reference/site-modules.md"), "python"):
        named = re.search(rf"\b{hook}=(\w+)", sample)
        if named:
            scope: dict = {}
            body = sample[: sample.index("register_site(")]
            exec(compile(body, "site-modules.md", "exec"), scope)  # noqa: S102 -- the page's sample
            return scope[named.group(1)]
    raise AssertionError(f"site-modules.md has no sample for {hook}")


@pytest.mark.skipif(bool(INSTALLED), reason="the sample is run by this tree's BooruLab")
def test_site_modules_transform_posts_sample_in_a_build(tmp_path):
    """The page's `tidy`, on posts whose md5s and tags come in capitals as its docstring
    says, in a real build: the database holds them in lower case, the tags found."""
    import polars as pl

    from boorulab import E621, Query, Workspace
    from boorulab.db import build_database

    tidy = _hook_sample("transform_posts")

    def capitals(posts: pl.DataFrame) -> pl.DataFrame:
        return posts.with_columns(
            pl.col("md5").str.to_uppercase(),
            pl.col("_tag_names").list.eval(pl.element().str.to_uppercase()),
        )

    plain, shouted, tidied = (tmp_path / name for name in ("plain", "shouted", "tidied"))
    for root in (plain, shouted, tidied):
        write_quickstart_exports(root)
    build_database(plain, site=E621)
    build_database(shouted, site=E621.replace(transform_posts=capitals))
    build_database(tidied, site=E621.replace(transform_posts=lambda p: tidy(capitals(p))))

    def posts(root: Path) -> pl.DataFrame:
        return pl.read_parquet(root / "db" / "posts" / "*.parquet").sort("id")

    assert posts(tidied).equals(posts(plain))
    assert posts(shouted)["md5"].str.contains("^[0-9A-F]{32}$").all()
    # A name the site's tag list lacks is left out of the post, as the page says.
    assert Workspace(shouted).load_db().count(Query(require="forest")) == 0
    forest = sum("forest" in tags.split() for _, tags, _ in QUICKSTART_POSTS)
    assert Workspace(tidied).load_db().count(Query(require="forest")) == forest
    # Twice gives what once gives.
    once = tidy(pl.DataFrame({"md5": ["AB" * 16], "_tag_names": [["Blue_Sky", "forest"]]}))
    assert once.rows() == [("ab" * 16, ["blue_sky", "forest"])]
    assert tidy(once).equals(once)


@pytest.mark.skipif(bool(INSTALLED), reason="the sample is run by this tree's BooruLab")
def test_site_modules_transform_posts_may_leave_rows_out(tmp_path):
    """The page: "Change their values, or leave rows out". A post left out isn't built."""
    import polars as pl

    from boorulab import E621, Query, Workspace
    from boorulab.db import build_database

    write_quickstart_exports(tmp_path)
    build_database(
        tmp_path, site=E621.replace(transform_posts=lambda p: p.filter(pl.col("id") != 2))
    )
    ws = Workspace(tmp_path).load_db()
    assert ws.count(Query()) == len(QUICKSTART_POSTS) - 1
    assert 2 not in ws.collect(Query()).df["id"].to_list()


@pytest.mark.skipif(bool(INSTALLED), reason="the sample is run by this tree's BooruLab")
def test_site_modules_url_expr_sample_gives_the_addresses_it_says():
    """The page's `files`: post 1234's original in /original/1/, a thumbnail as .jpg, and
    BooruLab's own addresses built with it, on the cdn's host or the one a save names."""
    import polars as pl

    from boorulab import E621
    from boorulab.download.urls import post_urls
    from boorulab.options import CdnLayout

    files = _hook_sample("url_expr")
    md5 = ["ab" * 16, "cd" * 16]
    posts = pl.DataFrame({"id": [1234, 5], "md5": md5, "file_ext": ["png", "webm"]})

    def addresses(**keywords) -> list[str]:
        return posts.select(files(**keywords).alias("url"))["url"].to_list()

    host = "https://files.example"
    assert addresses(base_url=host, variant="original", has_media=False) == [
        f"{host}/original/1/{md5[0]}.png",
        f"{host}/original/0/{md5[1]}.webm",
    ]
    assert addresses(base_url=host, variant="preview", has_media=False) == [
        f"{host}/preview/1/{md5[0]}.jpg",
        f"{host}/preview/0/{md5[1]}.jpg",
    ]
    site = E621.replace(url_expr=files)
    own = E621.cdn.base_url
    assert post_urls(posts, site=site).to_list() == [
        f"{own}/original/1/{md5[0]}.png",
        f"{own}/original/0/{md5[1]}.webm",
    ]
    mirror = CdnLayout(base_url=host, variant="sample")
    assert post_urls(posts, mirror, site=site).to_list()[0] == f"{host}/sample/1/{md5[0]}.jpg"


# -- Translating -----------------------------------------------------------------------------


def test_translating_has_the_steps_this_test_follows():
    found = [c.split()[1:3] for c, _ in steps(page("translating.md"))]
    assert found == [
        ["locale", "new"],
        ["locale", "check"],
        ["locale", "kit"],
        ["locale", "import"],
    ]


@pytest.mark.skipif(bool(INSTALLED), reason="the translator's part uses this tree's test helper")
def test_translating_runs_as_written(reader):
    from tests.test_i18n_kit import translate_all

    folder, env = reader
    text = page("translating.md")
    kit_at = text.index("boorulab locale import")
    before, after = text[:kit_at], text[kit_at - len("```bash\n") - 3 :]
    follow(before, folder, env)
    translate_all(folder / "my_kit", "uk")  # step 2: the translator's work, into out/
    follow(after, folder, env)
    written = json.loads(
        (Path(env["BOORULAB_CONFIG_DIR"]) / "locales" / "uk.json").read_text(encoding="utf-8")
    )
    assert any(value for value in written.values() if isinstance(value, str))


# -- Writing an extension ---------------------------------------------------------------------


def test_extending_runs_its_commands_as_written(reader):
    folder, env = reader
    build = run("boorulab db build --root my_workspace --threads 4", folder, env)
    assert build.returncode == 0, build.stderr[-2000:]
    listed, counted = follow(page("extending.md"), folder, env)
    assert re.search(r"^count\s", listed, re.M), listed
    # The page's count asks for the posts with `forest`: its answer is JSON, printed first.
    answer, _ = json.JSONDecoder().raw_decode(counted[counted.index("{") :])
    forest = sum("forest" in tags.split() for _, tags, _ in QUICKSTART_POSTS)
    assert (answer["count"], answer["total"]) == (forest, len(QUICKSTART_POSTS)), counted


@pytest.mark.skipif(bool(INSTALLED), reason="the sample is read by this tree's BooruLab")
def test_extending_manifest_sample_is_read_as_the_page_says(tmp_path, monkeypatch):
    import types

    from boorulab.extensions import Extension, _read_manifest

    (sample,) = code(page("extending.md"), "python")
    module = types.ModuleType("checksum_file")
    module.__file__ = str(tmp_path / "checksum_file.py")
    exec(compile(sample, "extending.md", "exec"), module.__dict__)  # noqa: S102 -- the page's sample
    ext = Extension(id="checksum_file", source=str(tmp_path))
    _read_manifest(ext, module)
    assert (ext.name, ext.version, ext.api) == ("Checksum file", "1.0.0", 1)
    assert ext.repository.startswith("https://github.com/")


# -- Installing an extension (the extensions' README) ---------------------------------------

EXTENSIONS = Path(__file__).resolve().parents[1] / "extensions"


@pytest.mark.skipif(not (EXTENSIONS / "README.md").is_file(), reason="no extensions here")
def test_installing_an_extension_by_copying_its_package(reader):
    """The README's first way: its package into the config folder's `extensions`, and
    BooruLab lists it when it starts. (The second way installs from GitHub.)"""
    folder, env = reader
    readme = (EXTENSIONS / "README.md").read_text(encoding="utf-8")
    assert "**Copy its package** (the inner folder, e.g. `drop_implied/drop_implied/`)" in readme
    target = Path(env["BOORULAB_CONFIG_DIR"]) / "extensions" / "drop_implied"
    shutil.copytree(EXTENSIONS / "drop_implied" / "drop_implied", target)
    done = run("boorulab call info", folder, env)
    assert done.returncode == 0, done.stderr[-2000:]
    names = [e.get("id") or e.get("name") for e in json.loads(done.stdout)["extensions"]]
    assert "drop_implied" in names, names


# -- The Python reference's examples -------------------------------------------------------

#: A call that reaches a site. An example with one is compiled, and not run.
REACHES_A_SITE = ("ws.download(", "download(posts", "ws.run(", "fetch(")

#: Runs each example on its own copy of the names a reader of the reference has by then:
#: everything `from boorulab import ...` gives, a loaded workspace, a query and its posts.
#: An example's `print(...)  # text` lines say what they print, and that is checked.
_EXAMPLE_RUNNER = """
import contextlib, io, json, re, sys, traceback

from tests.offline import refuse_the_network

refuse_the_network()  # a sample not marked as reaching a site fails, not reaches one

import boorulab
from boorulab import *  # noqa: F403
from boorulab.db import build_database

build_database("my_workspace")
ws = Workspace("my_workspace").load_db()
query = Query(require="forest, river", exclude="night", min_score=50)
posts = ws.collect(query.sort("score_desc", top_n=3))
names = dict(globals())
failed = []
for number, (where, code) in enumerate(json.load(open("examples.json", encoding="utf-8"))):
    said = re.findall(r"^\\s*print\\(.*\\)  # (.*)$", code, re.M)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(code, where, "exec"), dict(names))
    except Exception:
        failed.append(f"{where} example {number}:\\n{code}\\n{traceback.format_exc(limit=3)}")
        continue
    printed = iter(out.getvalue().splitlines())
    for text in said:
        if text not in printed:  # in order: each search goes on from the last match
            failed.append(f"{where} example {number} did not print {text!r}:\\n{out.getvalue()}")
            break
print(json.dumps(failed))
"""


def reference_examples() -> list[tuple[str, str]]:
    """Every example in the Python reference, as (page, code), each once: the blocking
    form of a function shows the same example as the function."""
    found: list[tuple[str, str]] = []
    for path in sorted((DOCS / "reference" / "python").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for sample in re.findall(r"^For example:\n\n```python\n(.*?)^```", text, re.M | re.S):
            if sample not in [s for _, s in found]:
                found.append((path.name, sample))
    return found


def test_the_python_reference_has_examples_and_each_is_python():
    examples = reference_examples()
    assert len(examples) >= 30, len(examples)
    for where, sample in examples:
        compile(sample, where, "exec")
    left_out = [s for _, s in examples if any(call in s for call in REACHES_A_SITE)]
    assert 1 <= len(left_out) <= 4, left_out  # the rest run, in the test below


@pytest.mark.skipif(bool(INSTALLED), reason="the samples import BooruLab, from this tree")
def test_the_python_reference_examples_run_and_print_what_they_say(tmp_path):
    """Run from this tree, on the Quick start's database, in one Python of their own: an
    example may register a filter, a site or a stage, which no other test should see."""
    import subprocess
    import sys

    write_quickstart_exports(tmp_path / "my_workspace")
    runs = [e for e in reference_examples() if not any(call in e[1] for call in REACHES_A_SITE)]
    (tmp_path / "examples.json").write_text(json.dumps(runs), encoding="utf-8")
    (tmp_path / "run_examples.py").write_text(_EXAMPLE_RUNNER, encoding="utf-8")
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
        "POLARS_MAX_THREADS": "2",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(DOCS.parent),
    }
    done = subprocess.run(  # noqa: S603 -- the reference's own examples, in a temporary folder
        [sys.executable, "run_examples.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    failed = json.loads(done.stdout.splitlines()[-1])
    assert not failed, "\n\n".join(failed)


# -- The Python library's guide pages --------------------------------------------------------

GUIDE = DOCS / "python"

#: What marks a sample that reaches a site, or needs what such a sample made. It is
#: compiled, and not run.
GUIDE_LEFT_OUT = (
    "ws.download(",
    "ws.run(profile)",
    "fetch(",
    "sync(",
    "plan_exports(",
    "download_database(",
    "update_database(",
    "report=report",
    "ws.resize(",
)

#: Runs each page's samples in order, as a reader's one script: what a sample makes, the
#: next one has. Each page has its own folder with the Quick start's database in it.
_GUIDE_RUNNER = """
import contextlib, io, json, os, re, shutil, traceback

from tests.offline import refuse_the_network

refuse_the_network()  # a sample not marked as reaching a site fails, not reaches one

from boorulab.db import build_database

build_database("my_workspace")
home = os.getcwd()
failed = []
for page, samples in json.load(open("samples.json", encoding="utf-8")).items():
    folder = os.path.join(home, "pages", page)
    os.makedirs(folder)
    shutil.copytree(os.path.join(home, "my_workspace"), os.path.join(folder, "my_workspace"))
    os.chdir(folder)
    names = {"__name__": "__main__"}
    for number, code in enumerate(samples):
        said = re.findall(r"^\\s*print\\(.*\\)  # (.*)$", code, re.M)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                exec(compile(code, page, "exec"), names)
        except Exception:
            failed.append(f"{page} sample {number}:\\n{code}\\n{traceback.format_exc(limit=3)}")
            break
        printed = iter(out.getvalue().splitlines())
        for text in said:
            if text not in printed:  # in order: each search goes on from the last match
                failed.append(f"{page} sample {number} did not print {text!r}:\\n{out.getvalue()}")
                break
    os.chdir(home)
print(json.dumps(failed))
"""


def guide_samples() -> dict[str, list[str]]:
    """Each guide page's `python` samples, in order, with a step's indent taken off."""
    import textwrap

    found = {}
    for path in sorted(GUIDE.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        blocks = re.findall(r"^[ \t]*```python\n(.*?)^[ \t]*```", text, re.M | re.S)
        found[path.name] = [textwrap.dedent(block) for block in blocks]
    return found


def test_the_guide_has_its_eight_pages_and_every_sample_is_python():
    samples = guide_samples()
    assert len(samples) == 8, sorted(samples)
    for page, blocks in samples.items():
        assert blocks, f"{page} has no sample"
        for block in blocks:
            compile(block, page, "exec")
    left_out = [b for blocks in samples.values() for b in blocks if _left_out(b)]
    assert 4 <= len(left_out) <= 8, left_out  # the rest run, in the test below


def _left_out(sample: str) -> bool:
    return any(mark in sample for mark in GUIDE_LEFT_OUT)


@pytest.mark.skipif(bool(INSTALLED), reason="the samples import BooruLab, from this tree")
def test_the_guide_samples_run_and_print_what_the_pages_say(tmp_path):
    """Run from this tree in one Python of their own, since a sample may register a step."""
    import subprocess
    import sys

    write_quickstart_exports(tmp_path / "my_workspace")
    runs = {
        page: [b for b in blocks if not _left_out(b)] for page, blocks in guide_samples().items()
    }
    (tmp_path / "samples.json").write_text(json.dumps(runs), encoding="utf-8")
    (tmp_path / "run_samples.py").write_text(_GUIDE_RUNNER, encoding="utf-8")
    env = {
        **os.environ,
        "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
        "POLARS_MAX_THREADS": "2",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(DOCS.parent),
    }
    done = subprocess.run(  # noqa: S603 -- the guide's own samples, in a temporary folder
        [sys.executable, "run_samples.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    failed = json.loads(done.stdout.splitlines()[-1])
    assert not failed, "\n\n".join(failed)
