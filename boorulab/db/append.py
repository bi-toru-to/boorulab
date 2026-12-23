"""Adding a BooruLab export's posts to a database that already exists.

The site's exports come out daily at best and are gigabytes; a database built from one
is a day or a week behind. An API fetch of what came since (``boorulab api topup``) is a
few dozen requests, and appending it is seconds -- where rebuilding from the exports
takes many minutes.

Appending never renumbers anything. Posts store their tags as ids into the vocabulary,
so tags the database has not seen are given new ids after the last one, and every
stored post keeps meaning what it meant. Posts the database already has are skipped.
The new posts go in parts of their own beside the score bands; a query reads them like
any other part. The next build from a newer export replaces all of it.

What is not updated: the existing tags' counts (they stay the export's) and the pool
tables (a new post's pools are not looked up). Both are said in the report.
"""

from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path
from typing import cast

import polars as pl

from ..errors import ConfigError, DbNotFoundError
from ..events import NEVER_CANCELLED, Cancellation, NullReporter, Reporter, Stage
from ..paths import DbPaths
from .common import BuildReport
from .replacing import recover, replacing
from ..i18n import msg


def append_export(
    root: str | Path,
    directory: str | Path,
    *,
    reporter: Reporter | None = None,
    cancel: Cancellation = NEVER_CANCELLED,
) -> BuildReport:
    """Add the posts in the export at ``directory`` that the database under ``root``
    does not have yet. Returns a report of what was added.

    All of it is added or none of it: an append that is stopped leaves the database
    as it was.

    With no database under ``root``, it raises a :class:`DbNotFoundError`.
    """
    paths = DbPaths.of(root)
    recover(paths)
    if not paths.tags.exists() or not any(paths.posts.glob("*.parquet")):
        raise DbNotFoundError(
            msg("there is no database here to add to; build one first ('boorulab db build')"),
            root=str(paths.root),
        )
    with replacing(paths):
        return _append(paths, directory, reporter or NullReporter(), cancel)


def _append(
    paths: DbPaths, directory: str | Path, reporter: Reporter, cancel: Cancellation
) -> BuildReport:
    from ..exchange import iter_posts, read_manifest, read_table
    from ..sites import UNRECORDED_SITE, get_site
    from .post_rows import _typed_batch

    meta = BuildReport.load(paths.meta) if paths.meta.exists() else BuildReport()
    site = get_site(meta.site or UNRECORDED_SITE)
    directory = Path(directory).expanduser().resolve()
    manifest = read_manifest(directory)
    if manifest.site != site.name:
        raise ConfigError(
            msg(
                "{directory} holds {site} posts; this database is {name}",
                directory=directory,
                site=manifest.site,
                name=site.name,
            ),
            field_path=("directory",),
            input_value=str(directory),
        )
    report = BuildReport(source=f"{directory.name} (appended)", site=site.name)

    with Stage(
        msg("append posts"),
        reporter,
        total=manifest.rows("posts"),
        unit=msg("posts"),
        cancel=cancel,
    ) as stage:
        have = pl.scan_parquet(paths.posts_glob).select("id").collect()["id"]
        vocab = pl.read_parquet(paths.tags).sort("local_id")
        tags = read_table(directory, manifest, "tags")
        added_names = 0
        if tags is not None:
            new = tags.filter(~pl.col("name").is_in(vocab["name"].implode())).unique(
                subset=["name"], keep="first", maintain_order=True
            )
            if new.height:
                rows = (
                    new.with_columns(
                        pl.Series(
                            "local_id",
                            range(vocab.height, vocab.height + new.height),
                            dtype=pl.UInt32,
                        ),
                        pl.col("category").fill_null(0),
                        pl.col("post_count").fill_null(0),
                    )
                    .select(vocab.columns)
                    .cast(vocab.schema)
                )
                vocab = pl.concat([vocab, rows])
                _replace(paths.tags, vocab)
                added_names = new.height
        enum = pl.Enum(vocab["name"].to_list())
        template = pl.read_parquet_schema(next(iter(sorted(paths.posts.glob("*.parquet")))))
        stamp = base = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d%H%M%S")
        count = 1
        # Named by the second: a second append within it takes a name of its own, or
        # its parts would be written over the first one's.
        while any(paths.posts.glob(f"part_append_{stamp}_*.parquet")):
            count += 1
            stamp = f"{base}-{count}"
        added = missing_refs = parts = 0
        for batch in iter_posts(directory, manifest):
            cancel.check()
            fresh = batch.filter(~pl.col("id").is_in(have.implode()))
            if fresh.height:
                frame = _typed_batch(fresh, enum, site)
                missing_refs += int(frame["_n_missing"].sum() or 0)
                frame = frame.drop("_n_missing", "_bad_date").with_columns(
                    pl.col("created_at_estimated").fill_null(False)
                    if "created_at_estimated" in frame.columns
                    else pl.lit(False).alias("created_at_estimated")
                )
                frame = frame.select([pl.col(n).cast(t) for n, t in template.items()]).sort(
                    "score", descending=True, nulls_last=True
                )
                frame.write_parquet(
                    paths.posts / f"part_append_{stamp}_{parts:03d}.parquet",
                    compression="zstd",
                    statistics=True,
                )
                added += frame.height
                parts += 1
                have = pl.concat([have, frame["id"]])
            stage.advance(batch.height)

    # The export's extra tables hold what every fetch into it found: they replace the
    # database's whole.
    from ..exchange import extra_tables, read_extra
    from .extra import write_extra

    for name in extra_tables(manifest):
        extra = read_extra(directory, manifest, name)
        if extra is not None:  # listed in the manifest, but no file of it
            report.notes[f"{name} rows"] = write_extra(extra, name, paths)

    report.rows = added
    report.notes["posts added"] = added
    report.notes["posts already present"] = manifest.rows("posts") - added
    report.notes["tags added"] = added_names
    if missing_refs:
        report.notes["missing tag references"] = missing_refs
    report.notes["not updated"] = (
        "existing tags' counts, and the pool tables: a new post's pools are not looked up"
    )
    if added or added_names:
        meta.rows += added
        recorded = cast(int, meta.notes.get("posts.parquet_rows") or 0)
        meta.notes["posts.parquet_rows"] = int(recorded) + added
        appended = list(cast(list, meta.notes.get("appended", [])))
        appended.append(
            {
                "from": str(directory),
                "posts": added,
                "newest_id": manifest.max_id,
                "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            }
        )
        meta.notes["appended"] = appended
        meta.save(paths.meta)
    return report


def _replace(path: Path, frame: pl.DataFrame) -> None:
    """Write a parquet beside ``path`` and swap it in, so a reader never sees half."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    frame.write_parquet(tmp, compression="zstd", statistics=True)
    os.replace(tmp, path)


__all__ = ["append_export"]
