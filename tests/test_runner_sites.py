"""A batch that searches several sites, run against a real local CDN (:mod:`boorulab.runner.sites`).

The three partly overlapping sites of ``tests.fixtures.OVERLAP_POSTS``: picture E on all
three, D on "one" and "two", G on "two" and "three", each site numbering its posts from
1. Saving what their grid shows means every picture once, in one folder, each through
its own site; run again, or in another order, nothing is fetched twice; two sites'
files never meet under one name, and a file in the way is never overwritten. Each
picture's file is its letter repeated, so its md5 is real and checked. Sample data is SFW.
"""

from __future__ import annotations

import json
import re

import polars as pl
import pytest

from boorulab import Batch, Cancellation, HistoryOptions, Profile, TagFileOptions, Workspace
from boorulab.db import build_database
from boorulab.download.report import ANOTHER_FILE
from boorulab.errors import ConfigError
from boorulab.events import StageFinished
from boorulab.options import CdnLayout, DownloadOptions

from . import fixtures
from .fake_cdn import CdnServer, FakeCdn
from .fixtures import overlap_body, overlap_md5

SITES = ("one", "two", "three")
LETTERS = "ABCDEFGH"


@pytest.fixture(scope="module")
def dbs(tmp_path_factory) -> dict[str, Workspace]:
    out = {}
    for name in SITES:
        root = tmp_path_factory.mktemp(f"sites_{name}")
        fixtures.write_overlap_exports(root / "samples", name)
        build_database(root, site="e621")
        out[name] = Workspace(root).load_db()
    return out


@pytest.fixture(scope="module")
def live():
    cdn = FakeCdn()
    for letter in LETTERS:
        cdn.add(f"{overlap_md5(letter)}.png", overlap_body(letter))
    with CdnServer(cdn) as server:
        yield server


def profile(
    live, out, *, name="grid", sites=("two", "three"), combine="any", prefer="order", **overrides
):
    """One batch saving what the grid of these sites shows, into ``out`` itself."""
    settings = dict(
        name=name,
        output_dir=str(out),
        batches={"grid": Batch(dest=".", sites=sites, combine=combine, prefer=prefer)},
        # As the Save dialog sets it: what the folder holds is left out.
        history=HistoryOptions(enabled=True, skip_obtained=True),
        download=DownloadOptions(
            filename="{id}",
            cdn=CdnLayout(base_url=live.base_url),
            concurrency=4,
            backoff_base=0.01,
            backoff_max=0.05,
        ),
    )
    settings.update(overrides)
    return Profile(**settings)


def run(dbs, prof, home="one", **kwargs):
    others = {n: ws for n, ws in dbs.items() if n != home}
    return dbs[home].run(prof, sites=others, home=home, **kwargs)


def pictures_in(folder) -> dict[str, str]:
    """File name -> picture letter, for every picture saved in ``folder``."""
    by_md5 = {overlap_md5(p): p for p in LETTERS}
    from boorulab.filehash import md5_of_file

    return {
        f.name: by_md5.get(md5_of_file(f), "?")
        for f in sorted(folder.iterdir())
        if f.suffix == ".png"
    }


def test_every_picture_once_each_from_the_first_site_that_has_it(dbs, live, tmp_path):
    report = run(dbs, profile(live, tmp_path))
    batch = report["grid"]
    assert report.ok and batch.selected == 8
    assert {db: p.selected for db, p in batch.parts.items()} == {"one": 5, "two": 2, "three": 1}
    # "one" gives posts 1-5, "two" posts 3 and 4, "three" post 3: 3 and 4 clash.
    assert pictures_in(tmp_path) == {
        "1.png": "A",
        "2.png": "B",
        "3_one.png": "C",
        "4_one.png": "D",
        "5.png": "E",
        "3_two.png": "F",
        "4_two.png": "G",
        "3_three.png": "H",
    }
    # Each picture's tag file is its own site's.
    assert sorted(p.name for p in tmp_path.glob("*.txt")) == sorted(
        n.replace(".png", ".txt") for n in pictures_in(tmp_path)
    )
    # Each part's record stays with its site.
    run_label = tmp_path.as_posix()
    for db, ids in (("one", {1, 2, 3, 4, 5}), ("two", {3, 4}), ("three", {3})):
        frame = dbs[db].history("grid").frame()
        landed = frame.filter((pl.col("run") == run_label) & (pl.col("status") == "ok"))
        assert set(landed["id"].to_list()) == ids
    assert set(report.as_dict()["batches"][0]["parts"]) == {"one", "two", "three"}


def test_run_again_or_in_another_order_nothing_is_fetched_twice(dbs, live, tmp_path):
    prof = profile(live, tmp_path, name="again")
    run(dbs, prof)
    before = pictures_in(tmp_path)
    again = run(dbs, prof)["grid"]
    assert (again.selected, again.already_obtained) == (0, 8)
    # Now "three" first: E and G are its too, but the folder already holds them.
    flipped = profile(live, tmp_path, name="again", sites=("two", "one"))
    other = run(dbs, flipped, home="three")["grid"]
    assert (other.selected, other.already_obtained) == (0, 8)
    assert pictures_in(tmp_path) == before


def test_the_plan_counts_each_sites_part(dbs, live, tmp_path):
    prof = profile(live, tmp_path, name="planned")
    others = {n: ws for n, ws in dbs.items() if n != "one"}
    plan = dbs["one"].plan(prof, sites=others, home="one")
    batch = plan.batches[0]
    assert (batch.posts, batch.already_obtained) == (8, 0)
    assert batch.sites == {"one": 5, "two": 2, "three": 1}
    assert batch.bytes == sum(len(overlap_body(p)) for p in LETTERS)
    assert not any(tmp_path.iterdir())  # a plan writes nothing
    run(dbs, prof)
    after = dbs["one"].plan(prof, sites=others, home="one").batches[0]
    assert (after.posts, after.already_obtained, after.bytes) == (0, 8, 0)


def test_the_plan_of_several_sites_says_which_sizes_it_does_not_know(dbs, live, tmp_path):
    """ "two" gives no file sizes: its two pictures are counted, their size is not."""
    root = tmp_path / "two"
    fixtures.blank_sizes(fixtures.write_overlap_exports(root / "samples", "two")["posts"])
    build_database(root, site="e621")
    sites = {"two": Workspace(root).load_db(), "three": dbs["three"]}
    prof = profile(live, tmp_path / "out", name="unsized")
    batch = dbs["one"].plan(prof, sites=sites, home="one").batches[0]
    assert (batch.posts, batch.sites["two"], batch.unsized) == (8, 2, 2)
    assert 0 < batch.bytes < sum(len(overlap_body(p)) for p in LETTERS)


def test_every_and_only_save_the_first_sites_pictures(dbs, live, tmp_path):
    every = run(dbs, profile(live, tmp_path / "every", name="every", combine="every"))
    assert pictures_in(tmp_path / "every") == {"5.png": "E"}
    assert set(every["grid"].parts) == {"one"}
    run(dbs, profile(live, tmp_path / "only", name="only", combine="only"))
    assert pictures_in(tmp_path / "only") == {"1.png": "A", "2.png": "B", "3.png": "C"}


def test_a_stopped_run_picks_up_where_it_stopped(dbs, live, tmp_path):
    cancel = Cancellation()

    class StopAfterFirstDownload:
        def emit(self, event):
            if isinstance(event, StageFinished) and event.stage == "download":
                cancel.cancel()

    prof = profile(live, tmp_path, name="stopped")
    first = run(dbs, prof, reporter=StopAfterFirstDownload(), cancel=cancel)
    assert first.cancelled and set(first["grid"].parts) == {"one"}
    assert len(pictures_in(tmp_path)) == 5 and not list(tmp_path.glob("*.txt"))
    # The five that landed have no tag file yet, so they are not "saved here before":
    # the next run takes them up again, fetches none of them, and finishes them.
    before = sum(live.requests.values())
    rest = run(dbs, prof)["grid"]
    assert (rest.selected, rest.already_obtained) == (8, 0)
    assert rest.parts["one"]["download"].counts() == {"skipped": 5}
    assert sum(live.requests.values()) - before == 3
    assert set(pictures_in(tmp_path).values()) == set(LETTERS)
    assert len(list(tmp_path.glob("*.txt"))) == 8  # a tag file beside every picture
    done = run(dbs, prof)["grid"]
    assert (done.selected, done.already_obtained) == (0, 8)


@pytest.mark.parametrize("extra", [0, 7], ids=["same size", "another size"])
def test_a_file_in_the_way_is_never_overwritten(dbs, live, tmp_path, extra):
    """A name can hold another picture from an earlier save: of the same size, the
    download alone would keep it as this post's; of another size, it would replace it."""
    tmp_path.mkdir(exist_ok=True)
    stranger = tmp_path / "1.png"
    content = b"Z" * (len(overlap_body("A")) + extra)  # not A
    stranger.write_bytes(content)
    report = run(dbs, profile(live, tmp_path, name="in_the_way"))
    one = report["grid"].parts["one"]["download"].df
    row = one.filter(pl.col("id") == 1).row(0, named=True)
    assert row["status"] == "failed" and row["reason"].startswith(ANOTHER_FILE)
    assert stranger.read_bytes() == content
    assert report.failures == 1


def test_a_file_an_earlier_run_saved_is_fetched_again_when_its_size_changed(dbs, live, tmp_path):
    """The folder's ledger says post 1 was saved there before, so a file of another size
    at its name is this run's to replace -- a picture resized since, or damaged -- not
    someone else's to protect."""
    prof = profile(
        live, tmp_path, name="again", history=HistoryOptions(enabled=True, skip_obtained=False)
    )
    assert run(dbs, prof).ok
    saved = tmp_path / "1.png"
    saved.write_bytes(b"Z" * (len(overlap_body("A")) + 7))  # "resized": another size
    report = run(dbs, prof)
    one = report["grid"].parts["one"]["download"].df
    assert one.filter(pl.col("id") == 1).row(0, named=True)["status"] == "ok"
    assert pictures_in(tmp_path)["1.png"] == "A"
    assert report.failures == 0


def test_each_other_site_writes_its_own_tag_file(dbs, live, tmp_path):
    prof = profile(
        live,
        tmp_path,
        name="tagged",
        tag_files=TagFileOptions(other_sites=True, write_tag_counts=False),
    )
    report = run(dbs, prof)
    extra = sorted(p.name for p in tmp_path.glob("*.*.txt"))
    # E (5.png, from one) is on two and three; D (4_one.png) on two; G (4_two.png) on three.
    assert extra == ["4_one.two.txt", "4_two.three.txt", "5.three.txt", "5.two.txt"]
    # In each site's own words: "three" tags E without "lake".
    assert "lake" in (tmp_path / "5.txt").read_text(encoding="utf-8")
    assert "lake" not in (tmp_path / "5.three.txt").read_text(encoding="utf-8")
    assert report["grid"]["other_sites_tag_files"].df.height == 4
    assert not list(tmp_path.glob("*.one.txt"))  # never a file's own site


def test_the_clash_ending_and_other_sites_tag_file_names_are_yours(dbs, live, tmp_path):
    prof = profile(
        live,
        tmp_path,
        name="named",
        download=DownloadOptions(
            filename="{id}",
            cdn=CdnLayout(base_url=live.base_url),
            clash_suffix="-from-{site}-{database}",
        ),
        tag_files=TagFileOptions(
            other_sites=True, write_tag_counts=False, other_sites_name="{database}/{name}.caption"
        ),
    )
    report = run(dbs, prof)
    assert report.ok
    names = set(pictures_in(tmp_path))
    # The three sites are all e621's format: {site} is e621, {database} tells them apart.
    assert {"3-from-e621-one.png", "4-from-e621-two.png", "3-from-e621-three.png"} <= names
    captions = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.caption"))
    assert captions == [
        "three/4-from-e621-two.caption",
        "three/5.caption",
        "two/4-from-e621-one.caption",
        "two/5.caption",
    ]
    assert not list(tmp_path.glob("*.*.txt"))


@pytest.mark.parametrize(
    ("field", "value", "why"),
    [
        ("clash_suffix", "_{id}", "can't be used here"),
        ("clash_suffix", "_x", "needs {database} or {site}"),
        ("clash_suffix", "/{database}", "can't hold /"),
        ("clash_suffix", "_{database}:", "can't hold :"),
        ("other_sites_name", "{database}.txt", "needs {name}"),
        ("other_sites_name", "{name}.txt", "needs {database} or {site}"),
        ("other_sites_name", "../{database}/{name}.txt", "inside the batch's folder"),
        ("other_sites_name", "/{database}/{name}.txt", "inside the batch's folder"),
        ("other_sites_name", "{name}.{database}}.txt", "a brace"),
    ],
)
def test_a_name_template_is_checked(field, value, why):
    model = DownloadOptions if field == "clash_suffix" else TagFileOptions
    with pytest.raises(ValueError, match=re.escape(why)):
        model(**{field: value})


def test_a_site_can_take_its_own_tag_file_options(dbs, live, tmp_path):
    prof = profile(
        live,
        tmp_path,
        name="own_tags",
        tag_files=TagFileOptions(other_sites=True, write_tag_counts=False),
        tag_files_by_site={"two": {"remove_tags": ["lake"]}, "three": {"enabled": False}},
    )
    report = run(dbs, prof)
    assert report.ok
    # E (5.png) is one's: its own file keeps "lake"; two's leaves it out.
    assert "lake" in (tmp_path / "5.txt").read_text(encoding="utf-8")
    assert "lake" not in (tmp_path / "5.two.txt").read_text(encoding="utf-8")
    assert "forest" in (tmp_path / "5.two.txt").read_text(encoding="utf-8")
    # Three writes none: not for its own H (3_three.png), not for one's E.
    assert (tmp_path / "3_three.png").exists() and not (tmp_path / "3_three.txt").exists()
    assert not list(tmp_path.glob("*.three.txt"))
    assert "tag_files" not in report["grid"].parts["three"].stages


def test_a_sites_own_tag_options_are_checked_for_it(dbs, live, tmp_path):
    with pytest.raises(ConfigError, match="for 'three'"):
        run(dbs, profile(live, tmp_path, tag_files_by_site={"three": {"categories": ["nope"]}}))
    with pytest.raises(ValueError, match="the batch's, for every site"):
        Profile(name="p", tag_files_by_site={"two": {"other_sites": True}})
    with pytest.raises(ValueError, match="two: escape"):
        Profile(name="p", tag_files_by_site={"two": {"escape": "sideways"}})
    with pytest.raises(ValueError, match="replaces tag_files for every site"):
        Profile(
            name="p",
            tag_pipeline={"ops": [{"op": "dedupe"}]},
            tag_files_by_site={"two": {"remove_tags": ["lake"]}},
        )
    kept = Profile(name="p", tag_files_by_site={"two": {"remove_tags": ["lake"]}})
    back = Profile.from_json(kept.to_json())
    assert back.tag_files_for("two").remove_tags == frozenset({"lake"})
    assert back.for_site("one") is back


def test_a_site_that_cant_be_found_is_named_before_anything_runs(dbs, live, tmp_path):
    with pytest.raises(ConfigError, match="'four'") as found:
        run(dbs, profile(live, tmp_path, sites=("two", "four")))
    assert tuple(found.value.field_path) == ("batches", "grid", "sites", 1)
    with pytest.raises(ConfigError, match="the database it is run on"):
        run(dbs, profile(live, tmp_path, sites=("one", "two")))
    assert not any(tmp_path.iterdir())


def test_a_batch_says_its_sites_once_each_and_combine_needs_them():
    with pytest.raises(ValueError, match="listed once"):
        Batch(sites=("two", "two"))
    with pytest.raises(ValueError, match="list them in sites"):
        Batch(combine="every")
    with pytest.raises(ValueError, match="list them in sites"):
        Batch(prefer="score")
    assert Batch(sites=("two",), combine="only").combine == "only"


def test_a_batch_saves_each_shared_picture_from_the_post_it_prefers(dbs, live, tmp_path):
    report = run(dbs, profile(live, tmp_path, name="by_score", prefer="score"))
    batch = report["grid"]
    assert report.ok and batch.selected == 8
    # D and E from two, G from three: their higher-scored posts.
    assert {db: p.selected for db, p in batch.parts.items()} == {"one": 3, "two": 3, "three": 2}
    by_letter = {letter: name for name, letter in pictures_in(tmp_path).items()}
    assert (by_letter["D"], by_letter["E"], by_letter["G"]) == (
        "1_two.png",
        "2_two.png",
        "2_three.png",
    )
    # The plan agrees, and a run in "order" afterwards finds them all in the folder.
    again = run(dbs, profile(live, tmp_path, name="by_score"))
    assert again["grid"].already_obtained == 8


def test_a_batch_saves_the_pictures_its_combine_rule_keeps(dbs, live, tmp_path):
    report = run(dbs, profile(live, tmp_path, name="agreed", combine="at_least:2"))
    batch = report["grid"]
    assert report.ok and batch.selected == 3
    assert sorted(pictures_in(tmp_path).values()) == ["D", "E", "G"]
    with pytest.raises(ConfigError, match="needs a value") as found:
        run(dbs, profile(live, tmp_path / "no", combine="at_least"))
    assert tuple(found.value.field_path) == ("batches", "grid", "combine")
    with pytest.raises(ConfigError, match="unknown combine") as found:
        run(dbs, profile(live, tmp_path / "no", combine="most"))
    assert tuple(found.value.field_path) == ("batches", "grid", "combine")


def test_a_batch_can_shape_its_sites_together(dbs, live, tmp_path):
    """Groups of at least 6 a year: no site has 6 posts, all three together have 8."""
    query = {"shape": [{"op": "min_group_size", "group": "year", "n": 6}]}
    each = run(dbs, profile(live, tmp_path / "each", name="each", query=query))
    assert each["grid"].selected == 0
    together = profile(live, tmp_path / "together", name="together", query=query)
    together = together.model_copy(
        update={"batches": {"grid": Batch(dest=".", sites=("two", "three"), shape_across=True)}}
    )
    report = run(dbs, together)
    assert report.ok and report["grid"].selected == 8
    assert len(pictures_in(tmp_path / "together")) == 8
    with pytest.raises(ValueError, match="list them in sites"):
        Batch(shape_across=True)


def test_a_preference_no_rule_has_is_named_before_anything_runs(dbs, live, tmp_path):
    with pytest.raises(ConfigError, match="no rule for choosing") as found:
        run(dbs, profile(live, tmp_path, prefer="newest"))
    assert tuple(found.value.field_path) == ("batches", "grid", "prefer")
    assert not any(tmp_path.iterdir())


def test_a_collection_of_several_sites_round_trips_at_format_1(tmp_path):
    prof = Profile(name="c", batches={"grid": Batch(sites=("two", "three"), combine="every")})
    data = json.loads(prof.to_json())
    assert data["format_version"] == 1
    back = Profile.from_json(prof.to_json())
    assert back.batches["grid"].sites == ("two", "three")
    assert back.batch_sites("grid") == (("two", "three"), "every")
    assert back.batch_prefer("grid") == "order" and back.batch_prefer("other") == "order"
    scored = Profile(name="c", batches={"grid": Batch(sites=("two",), prefer="most_tags")})
    assert Profile.from_json(scored.to_json()).batch_prefer("grid") == "most_tags"


def test_boorulab_run_finds_the_other_sites(dbs, live, tmp_path, monkeypatch, capsys):
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    path = profile(live, tmp_path / "out", name="cli").save(tmp_path / "cli.json")
    roots = {n: str(ws.paths.root) for n, ws in dbs.items()}
    given = ["--db", f"two={roots['two']}", "--db", f"three={roots['three']}", "--home", "one"]
    assert main(["run", str(path), "--root", roots["one"], *given, "--dry-run", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["batches"][0]["sites"] == {"one": 5, "two": 2, "three": 1}
    assert main(["run", str(path), "--root", roots["one"], *given, "--plain"]) == 0
    assert len(pictures_in(tmp_path / "out")) == 8
    assert main(["run", str(path), "--root", roots["one"], "--plain"]) == 2
    assert "'two'" in capsys.readouterr().err


def test_a_site_name_never_becomes_a_path(dbs, live, tmp_path):
    """Site names go into file names (3_two.png, 5.two.txt): a collection from someone
    else, or --home, must not steer a file outside the folder."""
    with pytest.raises(ValueError, match="not a database's name"):
        Batch(sites=("../../elsewhere",))
    others = {n: ws for n, ws in dbs.items() if n != "one"}
    with pytest.raises(ConfigError, match="not a database's name") as found:
        dbs["one"].run(profile(live, tmp_path), sites=others, home="../one")
    assert tuple(found.value.field_path) == ("home",)
    assert not any(tmp_path.iterdir())


def test_site_is_one_value_a_post_wherever_it_is_used(dbs):
    """{site} was a single literal: fine in a file name, a one-row column in a tag step,
    which then failed on any batch of more than one post."""
    from boorulab import Query

    posts = dbs["two"].collect(Query())
    steps = ({"op": "prepend", "templates": ["from {site}"]},)
    lines = TagFileOptions(steps=steps).to_pipeline().lines(posts, dbs["two"].vocab)
    assert lines.height == len(posts) > 1
    assert all(line.startswith("from e621") for line in lines["line"].to_list())


def test_a_folder_stage_runs_once_and_sees_every_sites_files(dbs, live, tmp_path):
    """A checksum file, a manifest, a trainer's config: written per site, each site's
    pass would overwrite the last's. scope="folder" runs it once, after every part."""
    from boorulab.runner import STAGES, stage

    seen = []

    @stage("folder_probe", order=90, scope="folder")
    def folder_probe(ctx):
        seen.append(
            (ctx.results["download"].ok.height, sorted(ctx.parts or {}), ctx.site, ctx.dest)
        )
        return {"files": ctx.results["download"].ok.height}

    @stage("posts_probe", order=91)
    def posts_probe(ctx):
        seen.append(("posts", ctx.site, len(ctx.posts)))
        return {}

    try:
        prof = profile(
            live, tmp_path, name="folder", stages=("download", "folder_probe", "posts_probe")
        )
        report = run(dbs, prof)
        assert ("posts", "one", 5) in seen and ("posts", "three", 1) in seen
        folder = [s for s in seen if s[0] != "posts"]
        assert folder == [(8, ["one", "three", "two"], None, tmp_path)]
        assert report["grid"]["folder_probe"] == {"files": 8}
        assert "folder_probe" not in report["grid"].parts["one"].stages
        # One site: it runs as any stage does.
        seen.clear()
        one = profile(
            live, tmp_path / "one", name="one", sites=(), stages=("download", "folder_probe")
        )
        dbs["one"].run(one)
        assert [s[0] for s in seen] == [5]
    finally:
        STAGES.discard("folder_probe")
        STAGES.discard("posts_probe")
