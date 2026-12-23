"""File handlers and further save steps: code an extension adds that makes some files'
outputs -- a video resizer, another library's image work, the smallest of several
formats -- in place of libvips or a copy, and steps a save goes through besides the
library's own, chosen in the Save dialog and kept by a collection.

The resize step does what every output needs whoever makes it: an output made before
is kept, the file moves into place whole, its tag file goes with it, and what was asked
of a handler that is missing or wrong is named by its place.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel, Field, ValidationError

from boorulab.errors import ConfigError
from boorulab.file_handlers import HANDLERS, FileHandler, register_handler
from boorulab.images import plan_image, plan_images, resize_images
from boorulab.options import ImagePolicy


class Times(BaseModel):
    times: int = Field(default=1, ge=1)


def _reverse(job):
    out = job.temp("rev")
    out.write_bytes(job.source.read_bytes()[::-1] * job.options.times)
    return {"path": out}


@pytest.fixture()
def reverse():
    """A handler of webm files that writes them backwards, as .rev: no library needed."""
    register_handler(
        FileHandler(
            name="reverse",
            run=_reverse,
            exts=frozenset({"webm"}),
            options=Times,
            outputs=lambda ext, options: ("rev",),
        )
    )
    yield
    HANDLERS.discard("reverse")


def _files(folder: Path, **files: bytes) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for name, data in files.items():
        path = folder / name.replace("_", ".")
        path.write_bytes(data)
        out.append(path)
    return out


def test_a_handler_makes_the_output_and_the_step_does_the_rest(tmp_path, reverse, monkeypatch):
    import boorulab.images as images

    # Nothing here is an image libvips would read, so it is not needed at all.
    monkeypatch.setattr(images, "_vips", lambda: pytest.fail("libvips was loaded"))
    src = tmp_path / "src"
    clip, other = _files(src, a_webm=b"abc", c_mp4=b"x")
    (src / "a.txt").write_text("cat", encoding="utf-8")
    out = tmp_path / "out"
    policy = ImagePolicy(output_dir=str(out), handlers=[{"handler": "reverse", "times": 2}])
    rows = {
        Path(r["source"]).name: r
        for r in resize_images([clip, other], policy, root=src).df.to_dicts()
    }
    assert rows["a.webm"]["status"] == "converted" and rows["a.webm"]["reason"] == "by reverse"
    assert (out / "a.rev").read_bytes() == b"cbacba"
    assert (out / "a.txt").read_text(encoding="utf-8") == "cat"  # the tag file went with it
    assert rows["c.mp4"]["status"] == "not_image" and (out / "c.mp4").read_bytes() == b"x"
    assert not [p for p in out.iterdir() if ".part" in p.name]
    # Made before, and newer than its source: kept.
    again = resize_images([clip], policy, root=src).df.to_dicts()[0]
    assert again["status"] == "skipped" and again["output"].endswith("a.rev")


def test_what_is_wrong_with_a_handler_is_named_by_its_place(tmp_path, reverse):
    (clip,) = _files(tmp_path, a_webm=b"abc")
    with pytest.raises(ConfigError) as unknown:
        resize_images(
            [clip], ImagePolicy(output_dir=str(tmp_path / "o"), handlers=[{"handler": "missing"}])
        )
    assert unknown.value.field_path == ("handlers", 0, "handler")
    assert "may not be loaded" in str(unknown.value)
    with pytest.raises(ConfigError) as bad:
        resize_images(
            [clip],
            ImagePolicy(
                output_dir=str(tmp_path / "o"), handlers=[{"handler": "reverse", "times": 0}]
            ),
        )
    assert bad.value.field_path == ("handlers", 0, "times")
    # One writing its own format over the originals needs leave to.
    register_handler(FileHandler(name="same", run=lambda job: None, exts=frozenset({"webm"})))
    try:
        with pytest.raises(ConfigError) as over:
            resize_images([clip], ImagePolicy(handlers=[{"handler": "same"}]))
        assert over.value.field_path == ("handlers", 0)
    finally:
        HANDLERS.discard("same")
    with pytest.raises(ValidationError):
        ImagePolicy(handlers=[{"name": "reverse"}])
    # Plain data until it runs: a profile loads where the extension is missing.
    assert ImagePolicy(handlers=[{"handler": "missing", "x": 1}]).handlers[0]["x"] == 1


def test_a_failing_handler_fails_its_file_and_leaves_nothing(tmp_path):
    def broken(job):
        job.temp().write_bytes(b"half")
        raise RuntimeError("the encoder crashed")

    register_handler(FileHandler(name="broken", run=broken, exts=frozenset({"webm"})))
    try:
        (clip,) = _files(tmp_path / "src", a_webm=b"abc")
        out = tmp_path / "out"
        row = resize_images(
            [clip],
            ImagePolicy(output_dir=str(out), handlers=[{"handler": "broken"}]),
            root=tmp_path / "src",
        ).df.to_dicts()[0]
        assert row["status"] == "failed" and "the encoder crashed" in row["reason"]
        assert not out.exists() or not list(out.iterdir())
    finally:
        HANDLERS.discard("broken")


def test_a_handler_with_nothing_to_do_keeps_the_file(tmp_path):
    register_handler(FileHandler(name="idle", run=lambda job: None, exts=frozenset({"webm"})))
    try:
        (clip,) = _files(tmp_path / "src", a_webm=b"abc")
        row = resize_images(
            [clip],
            ImagePolicy(output_dir=str(tmp_path / "out"), handlers=[{"handler": "idle"}]),
            root=tmp_path / "src",
        ).df.to_dicts()[0]
        assert row["status"] == "copied" and (tmp_path / "out" / "a.webm").read_bytes() == b"abc"
    finally:
        HANDLERS.discard("idle")


def test_the_plan_says_which_handler_takes_a_file(tmp_path, reverse):
    policy = ImagePolicy(output_dir="out", ext=".png", handlers=[{"handler": "reverse"}])
    assert plan_image(640, 480, "webm", policy) == {
        "action": "handled",
        "handler": "reverse",
        "width": 640,
        "height": 480,
        "ext": "webm",
    }
    assert plan_image(640, 480, "jpg", policy)["action"] == "convert"
    planned = plan_images([tmp_path / "a.webm", tmp_path / "b.jpg"], policy, root=tmp_path)
    assert [Path(p).name for p in planned["output"]] == ["a.webm", "b.png"]


def test_a_handler_says_how_far_along_a_file_is(tmp_path):
    """A handler slow over one file -- a video -- says how far along it is, and the save's
    progress shows it beside its count of files."""
    from boorulab.events import CollectingReporter, Progress

    def halfway(job):
        job.progress(0.5)
        job.progress(7)  # more than done is done
        return None

    register_handler(FileHandler(name="halfway", run=halfway, exts=frozenset({"webm"})))
    try:
        (clip,) = _files(tmp_path / "src", a_webm=b"abc")
        reporter = CollectingReporter()
        resize_images(
            [clip],
            ImagePolicy(output_dir=str(tmp_path / "out"), handlers=[{"handler": "halfway"}]),
            root=tmp_path / "src",
            reporter=reporter,
        )
        said = [e.detail for e in reporter.of_type(Progress) if e.detail]
        assert said and said[0] == "a.webm: 50%" and said[-1] in ("a.webm: 50%", "a.webm: 100%")
    finally:
        HANDLERS.discard("halfway")
