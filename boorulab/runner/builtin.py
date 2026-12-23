"""The stages every profile can use: download, tag files and resize, each with its
checks and its one-line summary.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
import polars as pl
from ..errors import ConfigError, message_arg
from ..options import DownloadOptions, ImagePolicy, Profile, TagFileOptions

if TYPE_CHECKING:  # pragma: no cover - typing only
    pass
    from ..sites.base import Site
    from ..download.report import DownloadReport
    from ..images import ResizeReport
    from ..tag_writer import TagFileReport
from .stages import StageContext, StageSpec, register_stage
from ..i18n import msg, translate
from ..tagfiles.opbase import op_label


#: A download report's reason for a post whose resized file is already in place: it is
#: already there, and the resize step has nothing to do for it.
RESIZED_BEFORE = "resized before"


def _download(ctx: StageContext) -> DownloadReport:
    from dataclasses import replace

    finished = _already_resized(ctx)
    posts = (
        ctx.posts
        if finished.is_empty()
        else ctx.posts._derive(
            ctx.posts.df.filter(~pl.col("id").cast(pl.UInt32).is_in(finished["id"].implode()))
        )
    )
    report = ctx.workspace.download(
        posts,
        ctx.dest,
        options=ctx.options,
        reporter=ctx.reporter,
        cancel=ctx.cancel,
        paths=ctx.paths,
        replaceable=() if ctx.saved_before is None else ctx.saved_before.to_list(),
    )
    if finished.is_empty():
        return report
    done = finished.select(
        "id",
        pl.lit("skipped").alias("status"),
        "path",
        "bytes",
        pl.lit("").alias("url"),
        pl.lit(RESIZED_BEFORE).alias("reason"),
    )
    return replace(
        report,
        df=pl.concat([report.df, done]).sort("id"),
        requested=report.requested + done.height,
        dest=report.dest or str(ctx.dest),
    )


def _already_resized(ctx: StageContext) -> pl.DataFrame:
    """``(id, path, bytes)`` of the posts whose original is gone or replaced but whose
    resized file -- what this run's resize step would make -- is in place, so neither
    fetching nor resizing them again is needed.

    The original is not at hand to compare against, so the file must have the size and
    format the step would give it now: after a change of policy (1024 px to 2048) it is
    fetched and made again. Only for originals, whose sizes the database records.
    """
    from ..download.files import _already_present
    from ..images import ANIMATABLE, _output_for, image_size, plan_image

    empty = pl.DataFrame(schema={"id": pl.UInt32, "path": pl.String, "bytes": pl.UInt64})
    profile = ctx.profile
    if "resize" not in profile.stages or ctx.options.cdn.variant != "original":
        return empty
    policy = _resize_policy(profile.images, profile, ctx.batch)
    if policy.overwrite:
        return empty
    planned = ctx.workspace.plan_download(ctx.posts, ctx.dest, ctx.options, paths=ctx.paths).join(
        ctx.posts.df.select(
            pl.col("id").cast(pl.UInt32), "image_width", "image_height", "file_ext"
        ),
        on="id",
        how="inner",
    )
    rows = []
    for post_id, path, expected, width, height, ext in planned.select(
        "id", "path", "expected_size", "image_width", "image_height", "file_ext"
    ).iter_rows():
        original = Path(path)
        if _already_present(original, expected, ctx.options) is not None:
            continue  # the downloader skips it, and resizing follows as usual
        will = plan_image(width, height, ext or "", policy)
        if will["action"] in ("skip", "keep", "handled"):
            # Not resized, or by a handler whose output cannot be foreseen: the folder's
            # record keeps it from being fetched again.
            continue
        out = _output_for(original, ctx.dest, policy)
        candidates = [out]
        if str(ext).lower() in ANIMATABLE and out.suffix != "." + str(ext).lower():
            candidates.append(out.with_suffix("." + str(ext).lower()))  # kept animated
        for candidate in candidates:
            if image_size(candidate) == (will["width"], will["height"]):
                rows.append((post_id, candidate.as_posix(), candidate.stat().st_size))
                break
    return pl.DataFrame(rows, schema=empty.schema, orient="row") if rows else empty


def _check_download(
    options: DownloadOptions, profile: Profile, *, site: Site | None = None
) -> None:
    from ..template import Template, stem_template

    # Attribute names are otherwise checked only when the first batch renders, which
    # would be after its selection; a typo here should stop the run before it starts.
    # Against the site: {contributor} is an e621 attribute, not every booru's.
    stem_template(options.filename, field_path=("download", "filename")).check(site=site)
    if options.subdir:
        Template(options.subdir, field_path=("download", "subdir")).check(site=site)
    options.cdn.check(site, field_path=("download", "cdn"))


def _summarise_download(options: DownloadOptions, profile: Profile) -> str:
    name = (options.subdir + "/" if options.subdir else "") + options.filename
    if options.cdn.variant == "original":
        return msg(
            "named {name}.<ext>, up to {concurrency} at once",
            name=name,
            concurrency=options.concurrency,
        )
    return msg(
        "named {name}.<ext>, up to {concurrency} at once, {variant} files",
        name=name,
        concurrency=options.concurrency,
        variant=options.cdn.variant,
    )


def _tag_files(ctx: StageContext) -> TagFileReport:
    profile = ctx.profile
    pipeline = profile.tag_pipeline or profile.tag_files
    landed = ctx.results.get("download")
    # After a download, sidecars follow what actually landed (an alternative source
    # can change a file's extension); without one, they follow the naming options.
    where = (
        {"report": landed}
        if landed is not None
        else {
            "dest": ctx.dest,
            "options": profile.download,
        }
    )
    report = ctx.workspace.write_tag_files(
        ctx.posts, pipeline, reporter=ctx.reporter, cancel=ctx.cancel, **where
    )
    if profile.tag_files.write_tag_counts and ctx.reports_dir is not None:
        report.save_counts(ctx.reports_dir / "tag_counts")
    return report


def _check_tag_files(
    options: TagFileOptions, profile: Profile, *, site: Site | None = None
) -> None:
    from ..template import Template

    # Category and rating names are the site's, and added tags are templates
    # ("by {artist}"); either would otherwise fail only when the first batch's files
    # are written.
    if profile.tag_pipeline is not None:
        profile.tag_pipeline.check(site, field_path=("tag_pipeline",))
        return
    options.check(site, field_path=("tag_files",))
    for name in ("prepend_tags", "append_tags"):
        for index, text in enumerate(getattr(options, name)):
            Template(text, field_path=("tag_files", name, index), path=False).check(site=site)


def _summarise_tag_files(options: TagFileOptions, profile: Profile) -> str:
    pipeline = profile.tag_pipeline or options.to_pipeline()
    steps = ", ".join(translate(op_label(type(op))) for op in pipeline.ops)
    if options.write_tag_counts:
        return msg("a .txt beside each file: {steps}; tag counts too", steps=steps)
    return msg("a .txt beside each file: {steps}", steps=steps)


def _resize_policy(policy: ImagePolicy, profile: Profile, batch: str) -> ImagePolicy:
    """A relative ``output_dir`` sits under the profile's folder, one per batch, named
    as the batch's own folder is -- ``5_forest`` with repeats, so a tool reading repeat counts sees
    the
    resized copies the same way."""
    if policy.output_dir and not Path(policy.output_dir).is_absolute():
        target = Path(profile.output_dir) / policy.output_dir / profile.batch_folder(batch)
        return policy.model_copy(update={"output_dir": str(target)})
    return policy


def _resize(ctx: StageContext) -> ResizeReport:
    policy = _resize_policy(ctx.options, ctx.profile, ctx.batch)
    # The download's report is exactly the files that landed; without a download
    # stage, whatever is already in the batch's folder.
    source = ctx.results.get("download")
    if source is not None and "reason" in source.df.columns:
        from dataclasses import replace

        source = replace(source, df=source.df.filter(pl.col("reason") != RESIZED_BEFORE))
    return ctx.workspace.resize(
        ctx.dest if source is None else source,
        policy,
        root=ctx.dest,
        reporter=ctx.reporter,
        cancel=ctx.cancel,
    )


def _check_resize(policy: ImagePolicy, profile: Profile) -> None:
    from ..images import IMAGE_EXTS, _check_policy, _claimed, _vips

    try:
        _check_policy(policy)
    except ConfigError as exc:
        raise ConfigError(
            message_arg(exc), field_path=("images", *exc.field_path), input_value=exc.input_value
        ) from None
    # A missing optional dependency is found now, not after the download it follows --
    # unless handlers take every image there is.
    if IMAGE_EXTS - set(_claimed(policy)):
        _vips()


def _summarise_resize(policy: ImagePolicy, profile: Profile) -> str:
    size = (
        msg("shorter side at most {px}", px=policy.max_short_side)
        if policy.max_short_side
        else msg("no resizing")
    )
    ext = msg("same format") if policy.ext == "same" else policy.ext.lstrip(".")
    if policy.output_dir:
        where = msg(
            "into {folder}/<batch>",
            folder=(Path(profile.output_dir) / policy.output_dir).as_posix(),
        )
    else:
        where = msg("in place, deleting originals") if policy.delete_original else msg("in place")
    return msg("{size}, {ext}, {where}", size=size, ext=ext, where=where)


register_stage(
    StageSpec(
        name="download",
        run=_download,
        order=10,
        label="Download",
        help="Fetch each post's file into the batch's folder, resuming and retrying as needed.",
        options=DownloadOptions,
        profile_field="download",
        check=_check_download,
        summary=_summarise_download,
    )
)


register_stage(
    StageSpec(
        name="tag_files",
        run=_tag_files,
        order=20,
        label="Tag files",
        help="Write a .txt of tags beside each file, and tag counts to the reports.",
        options=TagFileOptions,
        profile_field="tag_files",
        check=_check_tag_files,
        summary=_summarise_tag_files,
        enabled=lambda profile: profile.tag_files.enabled,
    )
)


register_stage(
    StageSpec(
        name="resize",
        run=_resize,
        order=30,
        label="Resize",
        help="Downscale and convert images with libvips. Tag files follow them.",
        options=ImagePolicy,
        profile_field="images",
        check=_check_resize,
        summary=_summarise_resize,
    )
)
