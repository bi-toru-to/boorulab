"""Image processing: fidelity first, then everything around it.

Every image here is generated with libvips itself, so the tests need no binary
fixtures and every expected value is known exactly. Each fidelity claim in
``boorulab/images.py`` has a test that would fail under
``cv2.imread(path, IMREAD_COLOR)``: alpha, 16-bit, ICC, animation, non-ASCII paths.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import polars as pl
import pytest

pyvips = pytest.importorskip("pyvips")

from boorulab.download import DownloadReport  # noqa: E402
from boorulab.errors import ConfigError  # noqa: E402
from boorulab.events import Cancellation  # noqa: E402
from boorulab.images import plan_images, resize_images  # noqa: E402
from boorulab.options import ImagePolicy  # noqa: E402


def solid(width, height, colour, fmt="uchar", interp="srgb"):
    image = pyvips.Image.black(width, height, bands=len(colour)) + list(colour)
    return image.cast(fmt).copy(interpretation=interp)


def rgba(path: Path, width=400, height=300) -> Path:
    """Left half opaque, right half 25% opaque -- values a flattening would destroy."""
    colour = solid(width, height, (200, 60, 20))
    alpha = (pyvips.Image.xyz(width, height)[0] < width // 2).ifthenelse(255, 64)
    colour.bandjoin(alpha.cast("uchar")).pngsave(str(path))
    return path


def rgb16(path: Path, width=400, height=300, value=(52428, 26214, 6553)) -> Path:
    solid(width, height, value, "ushort", "rgb16").pngsave(str(path))
    return path


def animated_gif(path: Path, frames=5, width=96, height=64) -> Path:
    pages = [solid(width, height, (i * 50, 100, 200 - i * 40)) for i in range(frames)]
    strip = pyvips.Image.arrayjoin(pages, across=1).copy()
    strip.set_type(pyvips.GValue.gint_type, "page-height", height)
    strip.set_type(pyvips.GValue.array_int_type, "delay", [80] * frames)
    strip.gifsave(str(path))
    return path


def load(path: Path, **kwargs):
    return pyvips.Image.new_from_file(str(path), **kwargs)


def policy(tmp_path, **kwargs) -> ImagePolicy:
    kwargs.setdefault("output_dir", str(tmp_path / "out"))
    return ImagePolicy(**kwargs)


def one(report) -> dict:
    assert report.df.height == 1, report.df
    return report.df.row(0, named=True)


# ------------------------------------------------------------------ fidelity


def test_transparency_survives_a_resize(tmp_path):
    src = rgba(tmp_path / "a.png")
    row = one(resize_images([src], policy(tmp_path, max_short_side=150)))
    out = load(Path(row["output"]))
    assert row["status"] == "resized" and (out.width, out.height) == (200, 150)
    assert out.bands == 4
    # Well inside each half, the alpha is exactly what it was.
    assert out.crop(10, 10, 60, 100)[3].avg() == 255
    assert out.crop(130, 10, 60, 100)[3].avg() == 64
    # Premultiplied resampling: the translucent half keeps its colour, no dark fringe.
    assert abs(out.crop(130, 10, 60, 100)[0].avg() - 200) < 1


def test_sixteen_bit_stays_sixteen_bit_and_exact(tmp_path):
    """libvips' thumbnail() was measured to cut 16-bit to 8; the explicit path does not."""
    src = rgb16(tmp_path / "deep.png")
    for linear in (True, False):
        row = one(
            resize_images(
                [src], policy(tmp_path, max_short_side=100, linear_light=linear, overwrite=True)
            )
        )
        out = load(Path(row["output"]))
        assert (out.format, out.interpretation) == ("ushort", "rgb16")
        assert [round(out[i].avg()) for i in range(3)] == [52428, 26214, 6553]


def test_sixteen_bit_into_an_eight_bit_format_says_so(tmp_path):
    src = rgb16(tmp_path / "deep.png")
    row = one(resize_images([src], policy(tmp_path, ext="webp")))
    assert row["status"] == "converted"
    assert "16-bit reduced to 8-bit" in row["reason"]
    assert load(Path(row["output"])).format == "uchar"


def test_linear_light_keeps_fine_detail_from_darkening(tmp_path):
    """One-pixel black/white stripes, halved. Averaged on gamma-encoded values they
    become 50% grey (sRGB 128) -- visibly darker than the stripes look. Averaged as
    light they become sRGB ~188, which is what the eye sees from a distance."""
    stripes = (pyvips.Image.xyz(512, 512)[0] % 2 == 0).ifthenelse(255, 0).cast("uchar")
    stripes = stripes.bandjoin([stripes, stripes]).copy(interpretation="srgb")
    src = tmp_path / "stripes.png"
    stripes.pngsave(str(src))
    means = {}
    for linear in (True, False):
        row = one(
            resize_images(
                [src], policy(tmp_path, max_short_side=256, linear_light=linear, overwrite=True)
            )
        )
        means[linear] = load(Path(row["output"]))[0].avg()
    assert abs(means[False] - 127.5) < 2
    assert abs(means[True] - 188) < 3


def test_the_colour_profile_is_kept_unless_declined(tmp_path):
    src = tmp_path / "p.jpg"
    solid(300, 300, (120, 130, 140)).jpegsave(str(src), profile="srgb")
    kept = one(resize_images([src], policy(tmp_path, max_short_side=100)))
    assert "icc-profile-data" in load(Path(kept["output"])).get_fields()
    dropped = one(
        resize_images(
            [src], policy(tmp_path, max_short_side=100, keep_icc_profile=False, overwrite=True)
        )
    )
    assert "icc-profile-data" not in load(Path(dropped["output"])).get_fields()


def test_animation_keeps_every_frame(tmp_path):
    src = animated_gif(tmp_path / "anim.gif")
    row = one(resize_images([src], policy(tmp_path, max_short_side=32)))
    out = load(Path(row["output"]), n=-1)
    assert out.get("n-pages") == 5
    assert (out.width, out.get("page-height")) == (48, 32)
    assert (row["out_width"], row["out_height"]) == (48, 32)


def test_repeated_frames_are_kept_with_their_timing(tmp_path):
    """Found on a real post: 156 frames, 118 of them repeats of the one before. The
    GIF encoder merged them (73 frames, same 6,500 ms) unless told not to."""
    pages = [solid(64, 48, (200 if i // 3 % 2 else 20, 90, 90)) for i in range(9)]
    strip = pyvips.Image.arrayjoin(pages, across=1).copy()
    strip.set_type(pyvips.GValue.gint_type, "page-height", 48)
    strip.set_type(pyvips.GValue.array_int_type, "delay", [40, 40, 50] * 3)
    src = tmp_path / "repeats.gif"
    strip.gifsave(str(src), keep_duplicate_frames=True)
    assert load(src, n=-1).get("n-pages") == 9

    row = one(resize_images([src], policy(tmp_path, max_short_side=24)))
    out = load(Path(row["output"]), n=-1)
    assert out.get("n-pages") == 9
    assert out.get("delay") == [40, 40, 50] * 3


def test_an_animated_image_is_not_flattened_into_a_still_format(tmp_path):
    src = animated_gif(tmp_path / "anim.gif")
    row = one(resize_images([src], policy(tmp_path, ext="png")))
    assert row["output"].endswith("anim.gif")
    assert "cannot animate" in row["reason"]
    assert load(Path(row["output"]), n=-1).get("n-pages") == 5
    webp = one(resize_images([src], policy(tmp_path, ext="webp", max_short_side=32)))
    assert load(Path(webp["output"]), n=-1).get("n-pages") == 5


def test_jpeg_output_flattens_transparency_onto_the_background_and_says_so(tmp_path):
    src = rgba(tmp_path / "a.png")
    row = one(resize_images([src], policy(tmp_path, ext="jpg", background=(0, 0, 255))))
    out = load(Path(row["output"]))
    assert out.bands == 3
    assert "flattened" in row["reason"]
    # 25% opaque orange over blue: the blue shows through.
    assert out.crop(300, 100, 50, 50)[2].avg() > 150


def test_jpeg_is_written_four_four_four(tmp_path):
    src = rgba(tmp_path / "a.png")
    row = one(resize_images([src], policy(tmp_path, ext="jpg")))
    out = load(Path(row["output"]))
    assert out.get("jpeg-chroma-subsample") == "4:4:4"


def test_non_ascii_paths_work(tmp_path):
    folder = tmp_path / "紅葉の森"
    folder.mkdir()
    rgba(folder / "ゴジラ.png")
    row = one(resize_images(folder, policy(tmp_path, max_short_side=100)))
    assert row["status"] == "resized"
    assert Path(row["output"]).exists()


# ----------------------------------------------------------- doing nothing well


def test_a_file_needing_nothing_is_copied_byte_for_byte(tmp_path):
    src = tmp_path / "small.jpg"
    solid(80, 60, (10, 20, 30)).jpegsave(str(src), Q=73)
    row = one(resize_images([src], policy(tmp_path, max_short_side=512)))
    assert row["status"] == "copied"
    assert Path(row["output"]).read_bytes() == src.read_bytes()


def test_in_place_a_file_needing_nothing_is_not_touched(tmp_path):
    src = tmp_path / "small.png"
    solid(80, 60, (10, 20, 30)).pngsave(str(src))
    stamp = src.stat().st_mtime_ns
    row = one(resize_images([src], ImagePolicy(max_short_side=512, delete_original=True)))
    assert row["status"] == "unchanged" and src.stat().st_mtime_ns == stamp


def test_reencode_normalises_even_files_needing_nothing(tmp_path):
    src = tmp_path / "small.png"
    solid(80, 60, (10, 20, 30)).pngsave(str(src))
    row = one(resize_images([src], policy(tmp_path, on_no_work="reencode")))
    assert row["status"] == "reencoded"


def test_video_and_flash_are_passed_over_and_copied(tmp_path):
    clip = tmp_path / "clip.webm"
    clip.write_bytes(b"\x1aE\xdf\xa3" + b"not really a video" * 10)
    row = one(resize_images([clip], policy(tmp_path, max_short_side=100)))
    assert row["status"] == "not_image" and row["reason"] == "copied"
    assert Path(row["output"]).read_bytes() == clip.read_bytes()


def test_existing_outputs_are_skipped_unless_overwrite(tmp_path):
    src = rgba(tmp_path / "a.png")
    p = policy(tmp_path, max_short_side=100)
    assert one(resize_images([src], p))["status"] == "resized"
    assert one(resize_images([src], p))["status"] == "skipped"
    again = ImagePolicy(**{**p.model_dump(), "overwrite": True})
    assert one(resize_images([src], again))["status"] == "resized"
    time.sleep(0.02)
    os.utime(src)  # a newer source is redone without being asked
    assert one(resize_images([src], p))["status"] == "resized"


# --------------------------------------------------- originals and sidecars


def test_resizing_in_place_to_the_same_format_needs_delete_original(tmp_path):
    src = rgba(tmp_path / "a.png")
    with pytest.raises(ConfigError, match="overwrite every original"):
        resize_images([src], ImagePolicy(max_short_side=100))
    row = one(resize_images([src], ImagePolicy(max_short_side=100, delete_original=True)))
    assert row["status"] == "resized" and row["output"] == src.as_posix()
    assert load(src).width == 133


def test_converting_in_place_keeps_the_original_unless_asked(tmp_path):
    src = rgba(tmp_path / "a.png")
    (tmp_path / "a.txt").write_text("tree, sky", encoding="utf-8")
    one(resize_images([src], ImagePolicy(ext="webp")))
    assert src.exists() and (tmp_path / "a.webp").exists()
    src2 = rgba(tmp_path / "b.png")
    one(resize_images([src2], ImagePolicy(ext="webp", delete_original=True)))
    assert not src2.exists() and (tmp_path / "b.webp").exists()


@pytest.mark.parametrize(
    "mode, kept, moved",
    [
        ("copy", True, True),
        ("move", False, True),
        ("leave", True, False),
    ],
)
def test_tag_sidecars_follow_their_image(tmp_path, mode, kept, moved):
    src = rgba(tmp_path / "a.png")
    (tmp_path / "a.txt").write_text("tree, sky", encoding="utf-8")
    one(resize_images([src], policy(tmp_path, max_short_side=100, sidecars=mode)))
    assert (tmp_path / "a.txt").exists() == kept
    assert (tmp_path / "out" / "a.txt").exists() == moved


def test_deleting_originals_moves_their_sidecars(tmp_path):
    src = rgba(tmp_path / "a.png")
    (tmp_path / "a.txt").write_text("tree, sky", encoding="utf-8")
    one(resize_images([src], policy(tmp_path, max_short_side=100, delete_original=True)))
    assert not src.exists() and not (tmp_path / "a.txt").exists()
    assert (tmp_path / "out" / "a.txt").read_text(encoding="utf-8") == "tree, sky"


# ------------------------------------------------------------- inputs, failure


def test_a_download_report_contributes_only_what_landed(tmp_path):
    dest = tmp_path / "dl"
    (dest / "artist_one").mkdir(parents=True)
    landed = rgba(dest / "artist_one" / "1.png")
    report = DownloadReport(
        df=pl.DataFrame(
            {
                "id": [1, 2],
                "status": ["ok", "missing"],
                "path": [landed.as_posix(), (dest / "2.png").as_posix()],
                "bytes": [1, 0],
                "url": ["", ""],
                "reason": ["", "404"],
            },
            schema={
                "id": pl.UInt32,
                "status": pl.String,
                "path": pl.String,
                "bytes": pl.UInt64,
                "url": pl.String,
                "reason": pl.String,
            },
        ),
        dest=dest.as_posix(),
    )
    result = resize_images(report, policy(tmp_path, max_short_side=100))
    assert result.df["source"].to_list() == [landed.as_posix()]
    # The layout under the download directory is mirrored.
    assert (tmp_path / "out" / "artist_one" / "1.png").exists()


def test_a_bad_file_fails_alone(tmp_path):
    good = rgba(tmp_path / "good.png")
    whole = tmp_path / "whole.jpg"
    solid(400, 300, (1, 2, 3)).jpegsave(str(whole))
    cut = tmp_path / "cut.jpg"
    cut.write_bytes(whole.read_bytes()[: whole.stat().st_size // 2])
    report = resize_images([good, cut], policy(tmp_path, max_short_side=100))
    statuses = dict(zip(report.df["source"], report.df["status"], strict=True))
    assert statuses[good.as_posix()] == "resized"
    assert statuses[cut.as_posix()] == "failed"
    assert report.failed["reason"][0]  # says why


def test_planning_touches_nothing(tmp_path):
    src = rgba(tmp_path / "a.png")
    before = sorted(os.listdir(tmp_path))
    plan = plan_images([src], policy(tmp_path, ext="webp"))
    assert plan["output"][0].endswith("/out/a.webp")
    assert sorted(os.listdir(tmp_path)) == before


def test_cancelling_reports_the_rest_as_cancelled(tmp_path):
    files = [rgba(tmp_path / f"{i}.png") for i in range(3)]
    token = Cancellation()
    token.cancel()
    report = resize_images(files, policy(tmp_path, max_short_side=100), cancel=token)
    assert report.summary() == {"cancelled": 3}
    assert not (tmp_path / "out").exists()


def test_the_libvips_cache_is_restored(tmp_path):
    before = (pyvips.cache_get_max(), pyvips.cache_get_max_mem())
    resize_images([rgba(tmp_path / "a.png")], policy(tmp_path, max_short_side=100))
    assert (pyvips.cache_get_max(), pyvips.cache_get_max_mem()) == before


def test_a_library_that_will_not_load_is_said_plainly(monkeypatch):
    """pyvips is installed, but Windows blocked its library (Smart App Control does, in the
    portable zip): pyvips then raises OSError, which was shown as a traceback."""
    import builtins

    from boorulab.errors import BooruLabError
    from boorulab.images import _vips

    real = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "pyvips":
            raise OSError("cannot load library 'libvips-42.dll': error 0x7e")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with pytest.raises(BooruLabError, match="did not load") as caught:
        _vips()
    assert "Smart App Control" in str(caught.value)
    assert "libvips-42.dll" not in str(caught.value)


def test_without_pyvips_the_error_names_the_extra(monkeypatch):
    import sys

    from boorulab.errors import BooruLabError
    from boorulab.images import _vips

    monkeypatch.setitem(sys.modules, "pyvips", None)
    # Install again from the clone, with the images extra: a new environment, as pipx
    # builds without running the old one's Python.
    with pytest.raises(
        BooruLabError, match=r'pipx uninstall boorulab, then pipx install "\.\[images,keyring\]"'
    ):
        _vips()
