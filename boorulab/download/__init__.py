"""Fetching post files, in-process.

The outcome of every post is a value, returned in a :class:`DownloadReport`. Running a
download tool and reading its log back would answer "did this post download?" by
matching text -- and anything the tool phrased differently would pass as a success.

Three things that makes possible:

* **Verify.** ``file_size`` is in the parquet, so a file already on disk is skipped
  only when its size matches exactly, a short or truncated file is treated as
  corruption and re-fetched rather than accepted, and the total byte count is known
  before the first request -- which is what makes progress a real percentage.
* **Resume.** Downloads land in a sibling ``.part`` file and are renamed into place
  only once complete and verified, so an interrupted run never leaves a truncated file
  that looks finished. The next run continues it with a ``Range`` request.
* **Report per post.** Every post of every batch has its own row, so a retry pass sees
  each batch's failures and not only the last batch's.

Memory: the plan is a narrow polars frame streamed into a bounded queue, so the number
of posts in flight is set by ``concurrency`` rather than by how many were selected.

The parts: :mod:`.urls` (where a post's file is), :mod:`.plan` (the plan of paths),
:mod:`.files` (on-disk checks and the throttle), :mod:`.fetcher` (one transfer) and
:mod:`.report` (the outcome); this module drives them.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
import time
import types
from pathlib import Path
from urllib.parse import urlsplit
from typing import TYPE_CHECKING, AbstractSet, Any, Iterable, Iterator, Mapping

import polars as pl

from ..events import NEVER_CANCELLED, Cancellation, Note, NullReporter, Reporter, Stage
from ..options import DownloadOptions
from .._aio import blocking
from ..paths import ensure_dirs, file_sizes, free_space, safe_extension
from ..units import MB, size_text
from .urls import (
    _site_for,
    _variant_rule,
    direct_source_links,
    is_local_host,
    link_extension,
    post_urls,
    url_expr,
)
from .plan import plan_downloads
from .report import DownloadReport, _Outcome, _report
from .files import _Item, _Throttle, parse_retry_after
from .fetcher import _Fetcher
from ..i18n import msg

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..collect import PostSet
    from ..db.tags import TagVocab
    import aiohttp

STAGE = "download"

#: Seconds a resolved host name is reused before it is looked up again.
_DNS_CACHE_SECONDS = 300


def _items_from_plan(plan: pl.DataFrame, variant: str = "original") -> Iterator[_Item]:
    """Stream the plan row by row, so the whole run is never in memory as objects."""
    # A null URL is a post the variant has no file for -- e621 makes no preview of a
    # flash file -- or one whose columns cannot build a URL.
    no_url = f"no {variant} file for this post"
    for post_id, url, path, size, md5 in plan.select(
        "id", "url", "path", "expected_size", "expected_md5"
    ).iter_rows():
        yield _Item(
            post_id=int(post_id),
            urls=(url,) if url else (),
            paths=(path,),
            expected_size=int(size) if size is not None else None,
            no_url=no_url,
            expected_md5=md5,
        )


def check_space(plan: pl.DataFrame, dest: str | os.PathLike[str]) -> None:
    """Raise :class:`~boorulab.errors.NotEnoughSpaceError` when ``dest``'s disk cannot
    hold the files of ``plan`` still to fetch.

    Only sizes the database knows count (a sample's is unknown). Files already in place
    count for nothing; they are looked for only when the whole plan would not fit, by
    reading the folder once -- what it costs is what the folder holds, not the plan.
    """
    from ..errors import NotEnoughSpaceError

    known = int(plan["expected_size"].cast(pl.UInt64).sum() or 0)
    free = free_space(dest)
    if known <= free:
        return
    sizes = file_sizes(dest)
    present = 0
    if sizes:
        on_disk = pl.DataFrame(
            {"path": list(sizes), "on_disk": list(sizes.values())},
            schema={"path": pl.String, "on_disk": pl.Int64},
        )
        present = int(
            plan.join(on_disk, on="path")
            .filter(pl.col("on_disk") == pl.col("expected_size").cast(pl.Int64))["on_disk"]
            .sum()
            or 0
        )
    needed = known - present
    if needed > free:
        words = {"needed": size_text(needed), "free": size_text(free), "dest": dest}
        raise NotEnoughSpaceError(
            msg(
                "not enough space for this save: those of the files still to fetch with a known size need {needed}, and {free} is free at {dest}; free some space, choose another folder, or turn off “Check free disk space first” (check_free_space)",
                **words,
            )
            if plan["expected_size"].null_count()
            else msg(
                "not enough space for this save: the files still to fetch need {needed}, and {free} is free at {dest}; free some space, choose another folder, or turn off “Check free disk space first” (check_free_space)",
                **words,
            ),
            needed=needed,
            free=free,
            path=str(dest),
        )


async def _drive(
    items: Iterable[_Item],
    total: int,
    options: DownloadOptions,
    reporter: Reporter,
    cancel: Cancellation,
    cdn: tuple[str, Mapping[str, str]] | None = None,
    replaceable: AbstractSet[int] | bool = frozenset(),
    ask: Any = None,
    patient: bool = False,
) -> tuple[list[_Outcome], int, bool]:
    """Fetch the items. ``patient`` waits out a site that answers "too many requests"
    rather than failing its files: for a save from the site's own file server. Not for a
    thumbnail, which someone is looking at, nor for links to many hosts, where one
    host's refusal would hold up all the others."""
    outcomes: list[_Outcome] = []
    queue: asyncio.Queue = asyncio.Queue(maxsize=options.concurrency * 2)
    session = _session(options)

    with Stage(
        STAGE, reporter=reporter, total=total, unit=msg("posts"), cancel=NEVER_CANCELLED
    ) as stage:
        throttle = _Throttle(
            options.concurrency,
            floor=options.min_concurrency,
            adaptive=options.adaptive_concurrency,
            # No retries asked for: none here either.
            patience=options.max_retry_after if patient and options.max_retries else None,
            first_rest=options.backoff_base,
            longest_rest=options.backoff_max,
            cancel=cancel,
            on_rest=lambda: stage.advance(0, msg("waiting: the site asked for fewer requests")),
        )
        fetcher = _Fetcher(
            session, options, cancel, throttle, cdn=cdn, replaceable=replaceable, ask=ask
        )
        workers = [
            asyncio.create_task(_worker(queue, fetcher, cancel, stage, outcomes))
            for _ in range(options.concurrency)
        ]
        try:
            interrupted = await _feed(items, queue, len(workers), cancel)
            await asyncio.gather(*workers)
        except (asyncio.CancelledError, KeyboardInterrupt):
            interrupted = True
            cancel.cancel()
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
        finally:
            await session.close()

        if throttle.backoffs:
            # Worth saying out loud: it means the ceiling is above what this server
            # wants, and the next run can start lower to avoid the wasted retries.
            stage.note(
                f"server asked us to slow down {throttle.backoffs} times; "
                f"concurrency fell to {throttle.lowest} of {throttle.ceiling}",
                backoffs=throttle.backoffs,
                lowest_concurrency=throttle.lowest,
            )

    return outcomes, fetcher.bytes_downloaded, interrupted or cancel.is_cancelled


def _session(options: DownloadOptions) -> aiohttp.ClientSession:
    import aiohttp

    return aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(
            limit=options.concurrency,
            limit_per_host=options.concurrency,
            ttl_dns_cache=_DNS_CACHE_SECONDS,
        ),
        timeout=aiohttp.ClientTimeout(
            total=None,
            sock_connect=options.connect_timeout,
            sock_read=options.timeout,
        ),
        headers={
            "User-Agent": options.user_agent,
            # Media files are already compressed. Asking for identity keeps
            # Content-Length equal to the bytes on the wire, which is what both the
            # size check and Range resume are counting on.
            "Accept-Encoding": "identity",
        },
        auto_decompress=False,
    )


async def _feed(
    items: Iterable[_Item], queue: asyncio.Queue, workers: int, cancel: Cancellation
) -> bool:
    """Queue the items, then one stop per worker; returns whether it was stopped early."""
    interrupted = False
    for item in items:
        if cancel.is_cancelled:
            interrupted = True
            break
        await queue.put(item)
    for _ in range(workers):
        await queue.put(None)
    return interrupted


async def _worker(
    queue: asyncio.Queue,
    fetcher: _Fetcher,
    cancel: Cancellation,
    stage: Stage,
    outcomes: list[_Outcome],
) -> None:
    """Fetch queued items until a stop arrives, recording each outcome."""
    while True:
        item = await queue.get()
        try:
            if item is None:
                return
            outcome = await _outcome_of(item, fetcher, cancel)
            outcomes.append(outcome)
            if outcome.status in {"missing", "failed"}:
                stage.fail(str(outcome.post_id), outcome.reason)
            # A post stopped before it was fetched is not progress: counting it sent a
            # stopped job's bar racing to the end.
            if outcome.status != "cancelled":
                stage.advance(
                    detail=msg(
                        "{bytes_downloaded:,.0f}MB", bytes_downloaded=fetcher.bytes_downloaded / MB
                    )
                )
        finally:
            queue.task_done()


async def _outcome_of(item: _Item, fetcher: _Fetcher, cancel: Cancellation) -> _Outcome:
    if cancel.is_cancelled:
        return _Outcome(item.post_id, "cancelled", "", 0, "", "cancelled")
    try:
        return await fetcher.handle(item)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        # A worker must never die: the producer is blocked on a bounded queue, so one
        # dead consumer would hang the run.
        return _Outcome(item.post_id, "failed", "", 0, "", f"{type(exc).__name__}: {exc}")


async def download_async(
    posts: PostSet | pl.DataFrame,
    dest: str | os.PathLike[str],
    *,
    options: DownloadOptions | None = None,
    reporter: Reporter | None = None,
    cancel: Cancellation | None = None,
    vocab: TagVocab | None = None,
    extra: Mapping[str, Any] | None = None,
    paths: pl.DataFrame | None = None,
    replaceable: Iterable[int] | bool = (),
    tables: Any = None,
) -> DownloadReport:
    """Fetch every post's file into ``dest``, and return what happened to each.

    For example::

        report = download(posts, "saved/forest")
        print(report.describe())

    ``tables`` are the database's extra tables (``Workspace.tables``), for a site
    whose ``file_address`` hook reads one. A workspace's own downloads pass them.

    ``paths`` (``id``, ``path``), worked out elsewhere, name the files of those posts
    (:func:`~boorulab.download.plan.plan_downloads`).

    A file already at a post's name but of the wrong size is left as it is, and the
    post is reported failed, since the file may be another picture. ``replaceable``
    says when the file is BooruLab's own and may be replaced. It is True for a folder
    only BooruLab writes, such as a cache. Or it is the ids of the posts an earlier
    run saved into ``dest``, as its ledger says, whose files may since have been
    resized or damaged. With ``skip_existing`` off, any file is replaced.

    The CDN is tried first. Then, unless that is turned off, the posts the CDN no
    longer has are tried again from the direct file links in their ``source`` column.

    ``options`` is a :class:`DownloadOptions`, and the defaults are used without one.
    ``vocab`` is the database's tags, which a file name template needs for a tag
    attribute such as ``{artist}``. It is taken from a PostSet's workspace when not
    given. ``extra`` adds attributes that a template can use, for this call.
    """
    opts = options or DownloadOptions()
    rep = reporter or NullReporter()
    token = cancel or Cancellation()
    frame = posts.df if hasattr(posts, "df") else posts
    own: AbstractSet[int] | bool = (
        replaceable if isinstance(replaceable, bool) else frozenset(map(int, replaceable))
    )

    plan = plan_downloads(posts, dest, opts, vocab=vocab, extra=extra, paths=paths)
    if plan.is_empty():
        return DownloadReport.empty(str(dest))
    if opts.check_free_space:
        check_space(plan, dest)

    ensure_dirs(Path(dest))
    ids = plan["id"].to_list()
    site = _site_for(posts, vocab)
    started = time.perf_counter()
    async with contextlib.AsyncExitStack() as stack:
        ask = None
        if site.file_address is not None:
            # The site gives each file's address on request: asked through its API's
            # client, at the pace its API is asked.
            from ..api.client import ApiClient
            from ..credentials import find_credentials
            from .address import address_asker

            creds = find_credentials(site.name) if site.api_spec().keys else None
            client = await stack.enter_async_context(
                ApiClient(site, creds, cancel=token, max_retry_after=opts.max_retry_after)
            )
            if tables is None:
                tables = getattr(getattr(posts, "workspace", None), "tables", None)
            ask = address_asker(site, client, frame, opts.cdn.variant, tables)
        outcomes, nbytes, cancelled = await _drive(
            _items_from_plan(plan, opts.cdn.variant),
            plan.height,
            opts,
            rep,
            token,
            cdn=(opts.cdn.base_url or site.cdn.base_url, site.cdn.headers),
            replaceable=own,
            ask=ask,
            patient=opts.cdn.variant != site.cdn.thumbnail,
        )
    report = _report(outcomes, ids, str(dest), time.perf_counter() - started, nbytes, cancelled)

    # The source links are originals: a variant that is not -- a thumbnail -- must not
    # fall back to them, or a missing 15 KB preview becomes a 40 MB download.
    if (
        opts.try_alt_sources
        and _variant_rule(posts, vocab, opts.cdn).alt_sources
        and not cancelled
        and not report.missing.is_empty()
    ):
        cdn_host = urlsplit(opts.cdn.base_url or site.cdn.base_url).hostname or ""
        alt = await _alt_source_pass(
            frame,
            plan,
            report,
            opts,
            rep,
            token,
            str(dest),
            local_cdn=is_local_host(cdn_host),
            replaceable=own,
        )
        if alt is not None:
            report = report.merge(alt)
    return report


async def _alt_source_pass(
    frame: pl.DataFrame,
    plan: pl.DataFrame,
    report: DownloadReport,
    opts: DownloadOptions,
    reporter: Reporter,
    cancel: Cancellation,
    dest: str,
    *,
    local_cdn: bool = False,
    replaceable: AbstractSet[int] | bool = frozenset(),
) -> DownloadReport | None:
    """Retry the posts the CDN does not have, from the links in ``source``. Links to
    this computer or the local network are followed only when the site's own CDN is
    there too (``local_cdn``).

    ``source`` is already a list of strings in the parquet, so no splitting on
    newlines is needed. The lookup is an ``is_in`` over ids rather than a regex built by
    joining every failed md5 with a pipe, which would be quadratic and break on any
    regex metacharacter.
    """
    if "source" not in frame.columns:
        return None

    wanted = report.missing["id"].to_list()
    candidates = (
        frame.filter(pl.col("id").is_in(wanted))
        .select("id", "file_ext", "source")
        .join(plan.select("id", "path", "expected_md5"), on="id", how="inner")
    )
    if candidates.is_empty():
        return None

    items: list[_Item] = []
    for post_id, file_ext, sources, path, md5 in candidates.iter_rows():
        links = direct_source_links(sources, prefer_ext=file_ext or "", allow_local=local_cdn)
        if not links:
            continue
        # Save under the extension the winning link implies: an alternative host often
        # serves a jpg where the site held a png, and naming that file .png would
        # produce something no decoder opens.
        stem = Path(path)
        paths = tuple(
            stem.with_name(
                stem.stem + "." + safe_extension(link_extension(link) or file_ext)
            ).as_posix()
            for link in links
        )
        # The expected size describes the CDN's copy, so it cannot verify a different
        # host's re-encode. Dropping it accepts a good file rather than rejecting it.
        # The md5 is still checked: a copy that matches is the site's file; one that
        # does not is kept and reported as unverified, never as the site's original.
        items.append(
            _Item(
                post_id=int(post_id),
                urls=links,
                paths=paths,
                expected_size=None,
                expected_md5=md5,
                md5_must_match=False,
            )
        )

    if not items:
        return None

    reporter.emit(Note(STAGE, f"trying alternative sources for {len(items)} unavailable posts"))
    started = time.perf_counter()
    outcomes, nbytes, cancelled = await _drive(
        iter(items), len(items), opts, reporter, cancel, replaceable=replaceable
    )
    alt = _report(
        outcomes,
        [i.post_id for i in items],
        dest,
        time.perf_counter() - started,
        nbytes,
        cancelled,
    )
    if unverified := alt.unverified.height:
        reporter.emit(
            Note(
                STAGE,
                f"WARNING {unverified} of the files from alternative "
                "sources could not be verified against the site's md5; "
                "they are kept, and their reason in the report says so",
            )
        )
    return alt


#: The blocking form, for recipes and the command line.
download = blocking(download_async)


class _Package(types.ModuleType):
    """This package, which can be called as its ``download`` can.

    ``boorulab.download`` names the function until something imports this package, and
    the package from then on, since importing a package sets it on its parent. Which
    came first is not the caller's to know, so ``boorulab.download(posts, dest)``
    downloads either way.
    """

    def __call__(self, *args: Any, **kwargs: Any) -> DownloadReport:
        return download(*args, **kwargs)


sys.modules[__name__].__class__ = _Package


__all__ = [
    "DownloadReport",
    "download",
    "download_async",
    "plan_downloads",
    "post_urls",
    "url_expr",
    "direct_source_links",
    "link_extension",
    "parse_retry_after",
]
