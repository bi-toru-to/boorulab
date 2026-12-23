"""Resizing and format conversion, with libvips.

Reading every image with ``cv2.imread(path, IMREAD_COLOR)`` gives three 8-bit
channels, always. That one flag discards transparency (flattening every transparent image onto
black), truncated
16-bit images to 8, dropped colour profiles, and returned ``None`` for any path with a
non-ASCII character -- caught only because the next line happened to touch ``.shape``.

What this module keeps, and how it was checked:

* **Bit depth.** A 16-bit PNG stays 16-bit. libvips' convenient ``thumbnail`` was
  measured to *reduce 16-bit to 8-bit*, so the resize is written out explicitly --
  ``resize`` on the image in its own format, cast back to that format at the end.
* **Transparency**, resized with premultiplied alpha so edges do not gain dark fringes.
  Only a format that cannot hold alpha (JPEG) flattens it, onto ``background``, and
  the report says so.
* **Colour.** The ICC profile is carried through; with ``linear_light`` the resampling
  happens in linear scRGB rather than on gamma-encoded values, which is what keeps fine
  bright-on-dark detail from darkening when downscaled. The round trip through scRGB
  was checked to return 8- and 16-bit values exactly.
* **Animation.** Every frame of an animated GIF or WebP is kept. A target format that
  cannot animate (PNG, JPEG) is not applied to an animated image; it keeps its own.
* **Files needing nothing are not touched.** ``on_no_work="passthrough"`` copies them
  byte for byte instead of re-encoding them for no gain -- a generation of JPEG loss
  for nothing.

Video and flash are not images; they are copied to ``output_dir`` unchanged (or left
alone in place) and reported as ``not_image`` -- unless a file handler the policy
chooses takes them (:mod:`boorulab.file_handlers`): an extension's video resizer, or
another library's image work, in place of libvips.

Memory: libvips streams an image through the resize in strips rather than decoding it
whole, so a worker holds a fraction of a large image. Workers default to four.
"""

from __future__ import annotations

import logging

import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, cast

import polars as pl

from .errors import BooruLabError, ConfigError, message_arg
from .events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from .file_handlers import HANDLERS, FileHandler, HandlerJob, chosen_handlers, target_size
from .options import ImagePolicy
from .units import MB
from .i18n import msg

log = logging.getLogger(__name__)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .download.report import DownloadReport
    from types import ModuleType
    import pyvips

STAGE = "resize"  # the name it has in a profile's stages, so a UI matches them

#: What this module will decode. Anything else (webm, mp4, swf, a stray .txt) is not
#: an image and is passed over.
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif"}
#: Formats that can hold more than one frame.
ANIMATABLE = {"gif", "webp"}
#: Files the walker never treats as content: sidecars, partial downloads, reports.
_NOT_CONTENT = {".txt", ".part", ".parquet", ".csv", ".json"}

_REPORT_SCHEMA = {
    "source": pl.String,
    "output": pl.String,
    "status": pl.String,
    "reason": pl.String,
    "width": pl.UInt32,
    "height": pl.UInt32,
    "out_width": pl.UInt32,
    "out_height": pl.UInt32,
    "bytes_in": pl.UInt64,
    "bytes_out": pl.UInt64,
}

#: Statuses that mean the output exists and is correct.
DONE = ("resized", "converted", "reencoded", "copied", "unchanged", "skipped")


def _ext(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    return "jpg" if ext == "jpeg" else ext


# ------------------------------------------------------------------- the report


@dataclass
class ResizeReport:
    """What happened to every file, as data.

    The statuses are ``resized`` (made smaller), ``converted`` (format changed, size
    kept), ``reencoded`` (``on_no_work="reencode"``), ``copied`` (needed nothing, and
    was copied byte for byte to ``output_dir``), ``unchanged`` (needed nothing, and
    was left in place), ``skipped`` (an output newer than its source is already
    there), ``not_image`` (a video or a Flash file, copied or left), ``failed`` (with
    the reason) and ``cancelled``.
    """

    df: pl.DataFrame
    elapsed: float = 0.0
    output_dir: str = ""

    @classmethod
    def empty(cls) -> ResizeReport:
        """A report of a resize that had nothing to do."""
        return cls(df=pl.DataFrame(schema=_REPORT_SCHEMA))

    def __len__(self) -> int:
        return self.df.height

    def summary(self) -> dict[str, int]:
        """How many files ended in each status."""
        grouped = self.df.group_by("status").len().sort("status")
        return dict(zip(grouped["status"].to_list(), grouped["len"].to_list(), strict=True))

    @property
    def failed(self) -> pl.DataFrame:
        """The files that could not be processed."""
        return self.df.filter(pl.col("status") == "failed")

    @property
    def done(self) -> pl.DataFrame:
        """The files that ended well: resized, converted, re-encoded, copied, or already as wanted."""
        return self.df.filter(pl.col("status").is_in(DONE))

    def describe(self) -> str:
        """The report in one line: the count of each status, the megabytes in and out,
        and the time taken."""
        parts = ", ".join(f"{n:,} {status}" for status, n in self.summary().items())
        before = self.df["bytes_in"].sum() or 0
        after = self.done["bytes_out"].sum() or 0
        return (
            f"{parts or 'nothing to do'}; {before / MB:,.1f} MB in, "
            f"{after / MB:,.1f} MB out, in {self.elapsed:.1f}s"
        )

    def as_dict(self) -> dict[str, Any]:
        """The report as plain data, with each status's count."""
        return {
            "output_dir": self.output_dir,
            "counts": self.summary(),
            "bytes_in": int(self.df["bytes_in"].sum() or 0),
            "bytes_out": int(self.done["bytes_out"].sum() or 0),
            "elapsed": self.elapsed,
        }

    def save(self, path: str | os.PathLike[str]) -> Path:
        """Write the per-file outcomes to a parquet file at ``path``."""
        from .paths import write_parquet_atomic

        return write_parquet_atomic(self.df, path, compression="zstd")


# ---------------------------------------------------------------------- planning


def _sources(
    source: str | os.PathLike[str] | list | DownloadReport, root: str | os.PathLike[str] | None
) -> tuple[list[Path], Path]:
    """The files to consider and the root their relative paths are taken from."""
    columns = getattr(getattr(source, "df", None), "columns", ())
    if "path" in columns and "status" in columns:
        # A DownloadReport: only what actually landed.
        source = cast("DownloadReport", source)
        landed = source.df.filter(pl.col("status").is_in(["ok", "skipped"]))
        files = [Path(p) for p in landed["path"].to_list()]
        base = Path(root) if root else Path(source.dest) if source.dest else None
    elif isinstance(source, (str, os.PathLike)) and Path(source).is_dir():
        base = Path(root) if root else Path(source)
        files = sorted(
            p
            for p in Path(source).rglob("*")
            if p.is_file()
            and p.suffix.lower() not in _NOT_CONTENT
            and not p.name.endswith(".part" + p.suffix)
        )
    elif isinstance(source, (str, os.PathLike)):
        raise ConfigError(
            msg("{source} is not a directory", source=source),
            field_path=("source",),
            input_value=str(source),
        )
    else:
        files = [Path(p) for p in cast(list, source)]
        base = Path(root) if root else None
    if base is None:
        base = Path(os.path.commonpath([str(p.parent) for p in files])) if files else Path(".")
    return files, base


def _target_ext(policy: ImagePolicy, ext: str) -> str:
    return ext if policy.ext == "same" else policy.ext.lstrip(".")


def _claimed(policy: ImagePolicy) -> dict[str, str]:
    """extension -> the name of the chosen handler that takes it: the first to. Only
    handlers registered now; one that is not is said when the save is checked."""
    out: dict[str, str] = {}
    for choice in policy.handlers:
        if choice["handler"] in HANDLERS:
            for ext in HANDLERS.get(choice["handler"]).exts:
                out.setdefault(ext, choice["handler"])
    return out


def _output_for(path: Path, base: Path, policy: ImagePolicy, handled: Iterable[str] = ()) -> Path:
    """Where a file's output goes. A file a handler takes keeps its own extension here:
    the handler's output decides the one it ends with."""
    ext = _ext(path)
    target = _target_ext(policy, ext) if ext in IMAGE_EXTS and ext not in handled else ext
    if policy.output_dir:
        try:
            relative = path.relative_to(base)
        except ValueError:
            relative = Path(path.name)
        out = Path(policy.output_dir) / relative
    else:
        out = path
    return out.with_suffix("." + target)


def plan_images(
    source: list, policy: ImagePolicy | None = None, *, root: str | os.PathLike[str] | None = None
) -> pl.DataFrame:
    """``(source, output)`` for every file, without reading or writing any.

    Pure (contract R1): a UI can show where every output would go before a run.
    """
    policy = policy or ImagePolicy()
    files, base = _sources(source, root)
    return pl.DataFrame(
        {
            "source": [p.as_posix() for p in files],
            "output": [_output_for(p, base, policy, _claimed(policy)).as_posix() for p in files],
        },
        schema={"source": pl.String, "output": pl.String},
    )


def plan_image(
    width: int, height: int, ext: str, policy: ImagePolicy | None = None
) -> dict[str, object]:
    """What resizing would do to one file, from the size and type the database records:
    ``action`` (resize, convert, reencode, keep, skip for what is not a still image, or
    handled -- with ``handler`` -- for a file a chosen handler takes), and the size and
    type it would end as. Pure, for a preview; the run reads the file itself, so an
    animated gif may yet stay a gif where the target cannot animate."""
    policy = policy or ImagePolicy()
    ext = str(ext).lower().lstrip(".")
    handler = _claimed(policy).get(ext)
    if handler:
        return {
            "action": "handled",
            "handler": handler,
            "width": width,
            "height": height,
            "ext": ext,
        }
    if ext not in IMAGE_EXTS or not width or not height:
        return {"action": "skip", "width": width, "height": height, "ext": ext}
    target = _target_ext(policy, ext)
    short = policy.max_short_side
    resize = short is not None and min(width, height) > short
    tw, th = _target_size(width, height, short) if resize and short is not None else (width, height)
    if resize:
        action = "resize"
    elif target != ext:
        action = "convert"
    else:
        action = "reencode" if policy.on_no_work == "reencode" else "keep"
    return {"action": action, "width": tw, "height": th, "ext": target}


def _check_policy(policy: ImagePolicy) -> list[tuple[FileHandler, Any]]:
    """Refuse a run that would overwrite originals the caller asked to keep, or names a
    handler that is not there or cannot run; the chosen handlers, with their settings."""
    in_place = policy.output_dir is None
    rewrites = policy.max_short_side is not None or policy.on_no_work == "reencode"
    if in_place and policy.ext == "same" and rewrites and not policy.delete_original:
        raise ConfigError(
            msg(
                "resizing in place to the same format would overwrite every original, but delete_original is False. Set output_dir to keep the originals, or delete_original=True to replace them."
            ),
            field_path=("output_dir",),
        )
    chosen = chosen_handlers(policy)
    for i, (handler, options) in enumerate(chosen):
        same = [e for e in sorted(handler.exts) if e in handler.output_exts(e, options)]
        if in_place and same and not policy.delete_original:
            raise ConfigError(
                msg(
                    "{name} would write its .{same} files over the originals in place, but delete_original is False. Set output_dir to keep the originals, or delete_original=True to replace them.",
                    name=handler.name,
                    same=same[0],
                ),
                field_path=("handlers", i),
            )
        if handler.check is not None:
            try:
                handler.check(options, policy)
            except ConfigError as exc:
                raise ConfigError(
                    message_arg(exc),
                    field_path=("handlers", i, *exc.field_path),
                    input_value=exc.input_value,
                ) from None
    return chosen


# ------------------------------------------------------------------- the work


def _vips() -> ModuleType:
    try:
        import pyvips
    except ImportError as exc:  # pragma: no cover - environment
        raise BooruLabError(
            msg(
                'image processing needs pyvips: install BooruLab again with its images extra. In the folder you cloned, run pipx uninstall boorulab, then pipx install ".[images,keyring]" (uv: uv tool install --reinstall ".[images,keyring]")'
            )
        ) from exc
    except OSError as exc:
        # pyvips is there, but its library would not load: Windows blocked the file (Smart
        # App Control does, in the portable zip), or a DLL it needs is missing.
        log.debug("pyvips did not load: %s", exc)
        raise BooruLabError(
            msg(
                "image processing can't start: the image library (libvips) is installed but did not load. Windows may have blocked it, as Smart App Control does where it is on. Resizing and converting images need it; everything else works without it"
            )
        ) from exc
    return pyvips


def _load(path: Path, data: bytes | None = None, **options: Any) -> pyvips.Image:
    """An image read through a source, or from ``data`` when given.

    Not ``new_from_file``: libvips caches what it loads by file name, and on Windows a
    cached webp keeps its file mapped after the image is gone, so the file can be
    neither replaced nor deleted. A source is let go with its image.
    """
    pyvips = _vips()
    if data is not None:
        return pyvips.Image.new_from_buffer(data, "", **options)
    return pyvips.Image.new_from_source(pyvips.Source.new_from_file(str(path)), "", **options)


def image_size(path: str | os.PathLike[str]) -> tuple[int, int] | None:
    """An image file's width and height from its header (one frame's, if animated), or
    None if it is not there or not an image. The file is not held afterwards."""
    pyvips = _vips()
    try:
        head = _load(Path(path), access="sequential")
        return head.width, head.height
    except (OSError, pyvips.Error):  # not there, or not an image
        return None


def _max_alpha(image: pyvips.Image) -> float:
    if image.interpretation == "scrgb":
        return 1.0
    if image.format == "ushort":
        return 65535.0
    return 255.0


def _resize(image: pyvips.Image, width: int, height: int, linear: bool) -> pyvips.Image:
    """Downscale to exactly ``width`` x ``height``, keeping format and interpretation.

    Written out rather than using ``thumbnail``, which was measured to reduce 16-bit
    images to 8-bit. Alpha is premultiplied for the resample; in linear light the
    image goes through scRGB, where alpha runs 0-1.

    The resample always runs in float. On integer pixels libvips uses fixed-point
    arithmetic, which is fine for 8-bit but was measured to darken a flat 16-bit
    colour by 0.1% (52428 -> 52378) -- a resize of a flat colour must return it
    unchanged, and in float it does.
    """
    fmt, interp = image.format, image.interpretation
    linear = linear and interp in ("srgb", "rgb16", "b-w", "grey16")
    work = image.colourspace("scrgb") if linear else image.cast("float")
    alpha = work.hasalpha()
    if alpha:
        work = work.premultiply(max_alpha=_max_alpha(work))
    work = work.resize(width / image.width, vscale=height / image.height, kernel="lanczos3")
    if alpha:
        work = work.unpremultiply(max_alpha=_max_alpha(work))
    if linear:
        return work.colourspace(interp).cast(fmt)
    return work.rint().cast(fmt)


_target_size = target_size  # the one rule, shared with file handlers


def _save(image: pyvips.Image, path: Path, ext: str, policy: ImagePolicy, notes: list[str]) -> None:
    pyvips = _vips()
    keep = (
        pyvips.enums.ForeignKeep.ALL
        if policy.keep_icc_profile
        else (pyvips.enums.ForeignKeep.ALL & ~pyvips.enums.ForeignKeep.ICC)
    )
    if image.hasalpha() and (ext == "jpg" or not policy.keep_alpha):
        top = _max_alpha(image)
        background = [c * top / 255 for c in policy.background]
        image = image.flatten(background=background)
        notes.append(
            f"transparency flattened onto {tuple(policy.background)}"
            + (" (jpg has no alpha)" if ext == "jpg" else "")
        )
    if image.format == "ushort" and ext in ("jpg", "webp", "gif"):
        image = image.colourspace("srgb" if image.bands >= 3 else "b-w").cast("uchar")
        notes.append(f"16-bit reduced to 8-bit ({ext} cannot hold 16)")
    if ext == "jpg":
        image.jpegsave(
            str(path),
            Q=policy.quality,
            optimize_coding=True,
            subsample_mode="off" if policy.jpeg_subsample == "off" else "auto",
            keep=keep,
        )
    elif ext == "png":
        image.pngsave(str(path), compression=policy.png_compression, keep=keep)
    elif ext == "webp":
        image.webpsave(
            str(path),
            Q=policy.quality,
            lossless=policy.webp_lossless,
            effort=policy.webp_effort,
            keep=keep,
        )
    elif ext == "gif":
        # The encoder otherwise folds identical consecutive frames into one with a
        # longer delay. Playback is the same -- a real 156-frame post came out as 73
        # frames with its 6,500 ms intact -- but a tool that extracts frames by index
        # would see a different animation. Fidelity first: the frames stay.
        image.gifsave(str(path), keep=keep, keep_duplicate_frames=True)
    else:  # pragma: no cover - guarded by IMAGE_EXTS
        raise BooruLabError(msg("no saver for .{ext}", ext=ext))


def _replace_from_part(write: Callable, out: Path) -> None:
    """Write to a temporary name with the right extension, then move into place."""
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.stem + ".part" + out.suffix)
    try:
        write(partial)
        os.replace(partial, out)
    finally:
        if partial.exists():
            partial.unlink()


def _sidecar(src: Path, out: Path, policy: ImagePolicy) -> None:
    """Keep a tag file next to its image when the image moves or is renamed.

    ``copy`` or ``move``. When the original is deleted, its sidecar is moved rather
    than copied, so none is orphaned.
    """
    text = src.with_suffix(".txt")
    target = out.with_suffix(".txt")
    if policy.sidecars == "leave" or text == target or not text.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if policy.sidecars == "move" or policy.delete_original:
        os.replace(text, target)
    else:
        shutil.copyfile(text, target)


@dataclass
class _Chosen:
    """A run's handlers: by the extension each takes, with its settings, and how many
    files each may work on at once."""

    by_ext: dict[str, tuple[FileHandler, Any]]
    limits: dict[str, threading.BoundedSemaphore]

    @classmethod
    def of(cls, chosen: list[tuple[FileHandler, Any]]) -> _Chosen:
        by_ext: dict[str, tuple[FileHandler, Any]] = {}
        for handler, options in chosen:
            for ext in handler.exts:
                by_ext.setdefault(ext, (handler, options))
        return cls(
            by_ext, {h.name: threading.BoundedSemaphore(h.threads) for h, _ in chosen if h.threads}
        )


_NONE_CHOSEN = _Chosen({}, {})


def _process(
    src: Path,
    out: Path,
    policy: ImagePolicy,
    cancel: Cancellation,
    chosen: _Chosen = _NONE_CHOSEN,
    say: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "source": src.as_posix(),
        "output": out.as_posix(),
        "status": "",
        "reason": "",
        "width": None,
        "height": None,
        "out_width": None,
        "out_height": None,
        "bytes_in": None,
        "bytes_out": None,
    }
    if cancel.is_cancelled:
        return {**row, "status": "cancelled"}
    try:
        row["bytes_in"] = src.stat().st_size
        if _ext(src) in chosen.by_ext:
            return _handled(src, out, policy, cancel, row, chosen, say)
        return _early(src, out, policy, row) or _process_image(src, out, policy, row)
    except Exception as exc:  # one bad file must not stop the run
        log.warning("could not process %s: %s", src, exc)
        message = str(exc).strip().splitlines()
        return {
            **row,
            "status": "failed",
            "reason": f"{type(exc).__name__}: {' / '.join(message[:3])}",
        }


def _early(src: Path, out: Path, policy: ImagePolicy, row: dict[str, Any]) -> dict[str, Any] | None:
    """The result for a file that needs no image work -- not an image, or an output
    already newer -- else None."""
    if _ext(src) not in IMAGE_EXTS:
        if out != src and not (out.exists() and out.stat().st_size == row["bytes_in"]):
            _replace_from_part(lambda p: shutil.copyfile(src, p), out)
            _sidecar(src, out, policy)
        return {
            **row,
            "status": "not_image",
            "bytes_out": out.stat().st_size,
            "reason": "copied" if out != src else "left in place",
        }
    if (
        out != src
        and out.exists()
        and not policy.overwrite
        and out.stat().st_mtime >= src.stat().st_mtime
    ):
        return {
            **row,
            "status": "skipped",
            "bytes_out": out.stat().st_size,
            "reason": "output already newer than its source",
        }
    return None


def _process_image(
    src: Path, out: Path, policy: ImagePolicy, row: dict[str, Any]
) -> dict[str, Any]:
    """Resize, convert or re-encode one image; ``row`` gains its size as it is read."""
    ext = _ext(src)
    fail_on = "truncated" if policy.fail_on_truncated else "none"
    # An output that may take the source's own name is made from the source in
    # memory: the source is still open while its output is moved into place.
    data = src.read_bytes() if out.with_suffix("") == src.with_suffix("") else None
    head = _load(src, data, access="sequential", fail_on=fail_on)
    pages = head.get("n-pages") if "n-pages" in head.get_fields() else 1
    animated = pages > 1 and policy.keep_animation
    # The header was read as one frame, so its height is one frame's height.
    width, height = head.width, head.height
    head = None
    row.update(width=width, height=height)

    notes: list[str] = []
    target = _ext(out)
    if animated and target not in ANIMATABLE:
        notes.append(f"animated: kept as .{ext}, since .{target} cannot animate")
        target = ext
        out = out.with_suffix("." + ext)
        row["output"] = out.as_posix()
    elif pages > 1 and not policy.keep_animation:
        notes.append(f"first of {pages} frames only")

    short = policy.max_short_side
    needs_resize = short is not None and min(width, height) > short
    needs_convert = target != ext
    if not needs_resize and not needs_convert and policy.on_no_work == "passthrough":
        return _passthrough(src, out, policy, row, notes)

    # Only the multi-page loaders accept n; png and jpeg refuse it.
    image = _load(
        src, data, access="sequential", fail_on=fail_on, **({"n": -1} if animated else {})
    )
    tw, th = width, height
    if needs_resize and short is not None:
        tw, th = _target_size(width, height, short)
        image = _resized(image, tw, th, pages if animated else 1, policy)
    _replace_from_part(lambda p: _save(image, p, target, policy, notes), out)
    image = None  # let go of the source before it is deleted
    _sidecar(src, out, policy)
    if policy.delete_original and out != src:
        src.unlink()
    status = "resized" if needs_resize else "converted" if needs_convert else "reencoded"
    return {
        **row,
        "status": status,
        "reason": "; ".join(notes),
        "out_width": tw,
        "out_height": th,
        "bytes_out": out.stat().st_size,
    }


def _handled(
    src: Path,
    out: Path,
    policy: ImagePolicy,
    cancel: Cancellation,
    row: dict[str, Any],
    chosen: _Chosen,
    say: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """A file a handler takes: an output it made before is kept; else it makes one in
    a temporary file, which moves into place whole, with its tag file."""
    handler, options = chosen.by_ext[_ext(src)]
    for ext in handler.output_exts(_ext(src), options):
        made = out.with_suffix("." + ext)
        if (
            made != src
            and made.exists()
            and not policy.overwrite
            and made.stat().st_mtime >= src.stat().st_mtime
        ):
            return {
                **row,
                "output": made.as_posix(),
                "status": "skipped",
                "bytes_out": made.stat().st_size,
                "reason": "output already newer than its source",
            }
    job = HandlerJob(
        source=src, output=out, policy=policy, options=options, cancel=cancel, on_progress=say
    )
    try:
        with chosen.limits.get(handler.name) or nullcontext():
            result = dict(handler.run(job) or {})
        done = {
            "reason": str(result.get("reason") or f"by {handler.name}"),
            **{k: result.get(k) for k in ("width", "height", "out_width", "out_height")},
        }
        if result.get("path") is None:  # nothing to change: the source is the output
            return _passthrough(src, out, policy, {**row, **done}, [])
        made = Path(result["path"])
        if made not in job.temps:
            raise BooruLabError(
                msg(
                    "{name} returned {made}, which is not one of the files job.temp() gave it",
                    name=handler.name,
                    made=made,
                )
            )
        final = out.with_suffix(made.suffix)
        os.replace(made, final)
        _sidecar(src, final, policy)
        if policy.delete_original and final != src and src.exists():
            src.unlink()
        # Resized when its sizes say so, or say nothing and the format stayed.
        sized = (done["out_width"], done["out_height"]) != (done["width"], done["height"])
        converted = final.suffix.lower() != src.suffix.lower()
        status = result.get("status") or ("resized" if sized or not converted else "converted")
        return {
            **row,
            **done,
            "output": final.as_posix(),
            "status": status,
            "bytes_out": final.stat().st_size,
        }
    finally:
        for temp in job.temps:
            temp.unlink(missing_ok=True)


def _passthrough(
    src: Path, out: Path, policy: ImagePolicy, row: dict[str, Any], notes: list[str]
) -> dict[str, Any]:
    """An image with nothing to change: left in place, or copied to its output."""
    done = {
        **row,
        "reason": "; ".join(notes) or row["reason"],
        "out_width": row["width"],
        "out_height": row["height"],
    }
    if out == src:
        return {**done, "status": "unchanged", "bytes_out": row["bytes_in"]}
    _replace_from_part(lambda p: shutil.copyfile(src, p), out)
    _sidecar(src, out, policy)
    return {**done, "status": "copied", "bytes_out": out.stat().st_size}


def _resized(
    image: pyvips.Image, width: int, height: int, pages: int, policy: ImagePolicy
) -> pyvips.Image:
    """``image`` at ``width`` by ``height``; an animation's frames, stacked as one strip,
    each so."""
    if pages == 1:
        return _resize(image, width, height, policy.linear_light)
    image = _resize(image, width, height * pages, policy.linear_light).copy()
    image.set_type(_vips().GValue.gint_type, "page-height", height)
    return image


def resize_images(
    source: str | os.PathLike[str] | list | DownloadReport,
    policy: ImagePolicy | None = None,
    *,
    root: str | os.PathLike[str] | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> ResizeReport:
    """Resize and convert images per ``policy``, returning what happened to each.

    ``source`` is a :class:`~boorulab.download.DownloadReport` (only the files that
    landed), a directory (walked recursively), or an iterable of paths. With
    ``output_dir`` set, outputs mirror the source layout under it, relative to the
    download destination, the directory, or ``root``.

    A file that fails is reported, not raised; the rest continue. Cancelling stops new
    files from starting and reports the rest as ``cancelled``.
    """
    policy = policy or ImagePolicy()
    chosen = _Chosen.of(_check_policy(policy))
    started = time.perf_counter()
    rep = reporter or NullReporter()
    files, base = _sources(source, root)
    if not files:
        return ResizeReport.empty()
    outputs = [_output_for(p, base, policy, chosen.by_ext) for p in files]
    # libvips only for images no handler takes: a save of videos alone needs none.
    vips = any(_ext(p) in IMAGE_EXTS and _ext(p) not in chosen.by_ext for p in files)
    pyvips = _vips() if vips else None

    # libvips caches recent operations, and with them their images; across thousands of
    # distinct files that cache only holds memory. Off for the run, then restored.
    previous = (pyvips.cache_get_max(), pyvips.cache_get_max_mem()) if pyvips else None
    if pyvips:
        pyvips.cache_set_max(0)
    workers = policy.threads or min(4, os.cpu_count() or 1)
    rows: list[dict[str, Any]] = []
    try:
        with (
            Stage(STAGE, rep, total=len(files), unit=msg("files")) as stage,
            ThreadPoolExecutor(max_workers=workers) as pool,
        ):
            # A handler's word on the file it is on goes beside the count of files.
            def say(detail: str) -> None:
                stage.advance(0, detail)

            for row in pool.map(
                lambda pair: _process(pair[0], pair[1], policy, cancel, chosen, say),
                zip(files, outputs, strict=True),
            ):
                rows.append(row)
                if row["status"] == "failed":
                    stage.fail(row["source"], row["reason"])
                stage.advance(1)
    finally:
        if pyvips and previous:
            pyvips.cache_set_max(previous[0])
            pyvips.cache_set_max_mem(previous[1])
    return ResizeReport(
        df=pl.DataFrame(rows, schema=_REPORT_SCHEMA, orient="row")
        if rows
        else pl.DataFrame(schema=_REPORT_SCHEMA),
        elapsed=time.perf_counter() - started,
        output_dir=policy.output_dir or "",
    )


__all__ = [
    "IMAGE_EXTS",
    "ResizeReport",
    "plan_images",
    "resize_images",
]
