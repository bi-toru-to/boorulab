"""The downloader, against a real local HTTP server.

Every test here drives the ordinary ``download()`` entry point against
:mod:`tests.fake_cdn`, so what is exercised is the actual socket path -- resume
headers, status handling, retries and the atomic rename -- rather than a mock
recording that a coroutine was awaited.

Sample data is safe-for-work throughout: the bodies are synthetic bytes and the tag
and file names are ordinary nature words.
"""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

import polars as pl
import pytest

from boorulab.download import direct_source_links, download, link_extension, post_urls
from boorulab.download.report import DownloadReport
from boorulab.download.plan import plan_downloads
from boorulab.events import Cancellation, CollectingReporter, ItemFailed, Progress
from boorulab.options import CdnLayout, DownloadOptions

from .fake_cdn import CdnServer, FakeCdn


# ------------------------------------------------------------------ sample post sets


def _md5(seed: str) -> str:
    return hashlib.md5(seed.encode()).hexdigest()


def make_posts(specs: list[tuple[int, str, str, int]]) -> pl.DataFrame:
    """``(id, md5, ext, size)`` rows in the shape the downloader expects."""
    return pl.DataFrame(
        {
            "id": pl.Series([s[0] for s in specs], dtype=pl.UInt32),
            "md5": pl.Series([s[1] for s in specs], dtype=pl.String),
            "file_ext": pl.Series([s[2] for s in specs], dtype=pl.String),
            "file_size": pl.Series([s[3] for s in specs], dtype=pl.UInt32),
            "media_type": pl.Series(["image" for _ in specs], dtype=pl.String),
            "source": pl.Series([[] for _ in specs], dtype=pl.List(pl.String)),
        }
    )


def body(n: int, fill: bytes = b"leaf") -> bytes:
    return (fill * (n // len(fill) + 1))[:n]


def cdn_name(md5: str, ext: str) -> str:
    return f"{md5}.{ext}"


def opts_for(cdn: FakeCdn, **kwargs) -> DownloadOptions:
    kwargs.setdefault("concurrency", 4)
    kwargs.setdefault("backoff_base", 0.01)
    kwargs.setdefault("backoff_max", 0.05)
    # The posts' md5s here name the files rather than hash their bytes; the md5 tests
    # below give real ones and turn the check on.
    kwargs.setdefault("verify_md5", False)
    return DownloadOptions(cdn=CdnLayout(base_url=cdn.base_url), **kwargs)


# --------------------------------------------------------------------- URL building


def test_url_follows_the_md5_fanout():
    """<base>/ab/cd/abcd...ef.png -- e621's CDN shape."""
    frame = make_posts([(1, "0123456789abcdef0123456789abcdef", "png", 10)])
    url = post_urls(frame, CdnLayout(base_url="https://static1.example.net/data"))[0]
    assert url == ("https://static1.example.net/data/01/23/0123456789abcdef0123456789abcdef.png")


def test_sample_variant_matches_the_documented_layout():
    """Both forms in samples/static-cdn-format.txt: a webp still and a _480p mp4."""
    frame = pl.DataFrame(
        {
            "id": pl.Series([1, 2], dtype=pl.UInt32),
            "md5": ["64a24eba91e5c666cf1ed34833fa86ab", "cb0fe9b635209544759900f3c343eb4e"],
            "file_ext": ["png", "webm"],
            "media_type": ["image", "video"],
            "file_size": pl.Series([10, 20], dtype=pl.UInt32),
        }
    )
    layout = CdnLayout(base_url="https://static1.example.net/data", variant="sample")
    urls = post_urls(frame, layout).to_list()
    assert urls[0] == (
        "https://static1.example.net/data/sample/64/a2/64a24eba91e5c666cf1ed34833fa86ab.webp"
    )
    assert urls[1] == (
        "https://static1.example.net/data/sample/cb/0f/cb0fe9b635209544759900f3c343eb4e_480p.mp4"
    )


def test_sample_variant_drops_the_expected_size():
    """A sample is a different file, so the database's file_size cannot verify it.

    Without this the size check would reject every sample download as corrupt.
    """
    frame = make_posts([(1, _md5("a"), "png", 5000)])
    plan = plan_downloads(frame, "out", DownloadOptions(cdn=CdnLayout(variant="sample")))
    assert plan["expected_size"][0] is None
    assert plan_downloads(frame, "out")["expected_size"][0] == 5000


def test_every_sites_every_variant_plans_one_path_per_post():
    """A variant whose extension the site fixes (a thumbnail is always .jpg) is one
    value in the plan's making, and was once one row: six thumbnails failed to plan."""
    from boorulab.service.site_only import SiteOnly
    from boorulab.sites import listed_sites
    from boorulab.workspace import thumbnail_options

    frame = make_posts([(i, _md5(str(i)), "png", 5000) for i in range(1, 7)]).with_columns(
        media_type=pl.lit("image"),
        file_path=pl.lit("12/34"),  # where the file is kept, for a site that says
    )
    planned = 0
    for site in listed_sites():
        for variant in site.cdn.variants:
            options = thumbnail_options(site, DownloadOptions(), variant=variant)
            plan = plan_downloads(frame, "out", options, vocab=SiteOnly(site))
            assert plan.height == 6 and plan["path"].n_unique() == 6, (site.name, variant)
            planned += 1
    assert planned >= 8


def test_an_extension_from_the_site_never_leaves_the_folder(tmp_path):
    """A site's data names the extension; one that carries a path is saved as .bin."""
    from boorulab.errors import ConfigError
    from boorulab.paths import files_under

    frame = make_posts(
        [(1, _md5("a"), "png/../../../evil", 4), (2, _md5("b"), "JPG", 4), (3, _md5("c"), "", 4)]
    )
    paths = plan_downloads(frame, tmp_path)["path"].to_list()
    root = tmp_path.as_posix()
    assert paths == [f"{root}/1.bin", f"{root}/2.jpg", f"{root}/3.bin"]
    # The last check, whatever made the names: nothing escapes, and nothing is absolute.
    for rel, ext in (
        ("../up", "png"),
        ("a/../../up", "png"),
        ("/abs", "png"),
        ("C:/abs", "png"),
        ("a\\..\\..\\up", "png"),
        ("ok", "p/../x"),
    ):
        with pytest.raises(ConfigError, match="outside"):
            files_under(tmp_path, pl.Series([rel]), pl.Series([ext]))


def test_planning_creates_nothing(tmp_path):
    """Contract R1: building a plan is pure, so a UI can preview a run safely."""
    dest = tmp_path / "nested" / "deeper"
    frame = make_posts([(1, _md5("a"), "png", 4)])
    plan = plan_downloads(frame, dest, DownloadOptions(subdir_by="ext"))
    assert plan["path"][0].endswith("/png/1.png")
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


def test_filename_and_subdirectory_options(tmp_path):
    frame = make_posts([(7, _md5("a"), "png", 4)])
    by_md5 = plan_downloads(
        frame, tmp_path, DownloadOptions(filename_from="md5", subdir_by="media")
    )
    assert by_md5["path"][0].endswith(f"/image/{_md5('a')}.png")


# ------------------------------------------------------------------ the happy path


def test_downloads_files_with_the_right_bytes(tmp_path):
    cdn = FakeCdn()
    specs = []
    for i in range(5):
        md5 = _md5(f"forest-{i}")
        data = body(1000 + i * 37)
        cdn.add(cdn_name(md5, "png"), data)
        specs.append((100 + i, md5, "png", len(data)))
    posts = make_posts(specs)

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 5}
    assert report.accounts_for_all()
    assert report.bytes_downloaded == sum(s[3] for s in specs)
    for post_id, md5, ext, _size in specs:
        written = tmp_path / f"{post_id}.{ext}"
        assert written.read_bytes() == cdn.files[cdn_name(md5, ext)]
    # Nothing is left half-written.
    assert not list(tmp_path.glob("*.part"))


def test_report_accounts_for_every_post(tmp_path):
    """Every requested post has exactly one outcome -- see download.py's docstring."""
    cdn = FakeCdn()
    good, gone = _md5("river"), _md5("cliff")
    cdn.add(cdn_name(good, "png"), body(64))
    posts = make_posts([(1, good, "png", 64), (2, gone, "png", 99)])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, try_alt_sources=False))

    assert report.accounts_for_all()
    assert report.counts() == {"missing": 1, "ok": 1}
    assert report.ids("missing") == [2]


def test_existing_file_of_the_right_size_is_skipped(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("meadow")
    data = body(512)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png").write_bytes(data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"skipped": 1}
    assert cdn.requests[cdn_name(md5, "png")] == 0


def test_a_file_of_the_wrong_size_is_left_alone_and_reported(tmp_path):
    """file_size turns 'a file with that name exists' into a real check -- and a file
    that fails it isn't known to be this post's, so it is never replaced unasked."""
    from boorulab.download.report import ANOTHER_FILE

    cdn = FakeCdn()
    md5 = _md5("ridge")
    data = body(800)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png").write_bytes(b"short")
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"failed": 1}
    reason = report.df["reason"][0]
    assert reason.startswith(ANOTHER_FILE) and "skip_existing" in reason
    assert (tmp_path / "1.png").read_bytes() == b"short"
    assert cdn.requests[cdn_name(md5, "png")] == 0


@pytest.mark.parametrize(
    "how",
    [
        {"replaceable": [1]},  # the folder's ledger says an earlier run saved post 1 here
        {"replaceable": True},  # a folder only BooruLab writes: a cache
        {"skip_existing": False},  # the user asked for files to be replaced
    ],
    ids=["saved before", "own folder", "skip_existing off"],
)
def test_a_file_of_the_wrong_size_is_fetched_again_when_it_is_ours_or_asked(tmp_path, how):
    cdn = FakeCdn()
    md5 = _md5("ridge")
    data = body(800)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png").write_bytes(b"short")
    posts = make_posts([(1, md5, "png", len(data))])
    skip = how.get("skip_existing", True)
    replaceable = how.get("replaceable", ())

    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, skip_existing=skip), replaceable=replaceable
        )

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data


def test_the_posts_own_file_under_a_stale_size_is_kept_as_saved(tmp_path):
    """The database's size can be out of date where the file isn't: its md5 settles it."""
    import hashlib

    cdn = FakeCdn()
    data = body(800)
    md5 = hashlib.md5(data).hexdigest()  # noqa: S324 -- the site's md5, not a secret
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png").write_bytes(data)
    posts = make_posts([(1, md5, "png", len(data) + 5)])  # the recorded size is stale

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, verify_md5=True))

    assert report.counts() == {"skipped": 1}
    assert cdn.requests[cdn_name(md5, "png")] == 0


def test_with_check_existing_md5_a_file_of_another_size_is_left_alone(tmp_path):
    """check_existing_md5 promises a different file is never overwritten: that holds
    for one whose size differs too, which the size check alone would replace."""
    import hashlib

    cdn = FakeCdn()
    data = body(800)
    md5 = hashlib.md5(data).hexdigest()  # noqa: S324 -- the site's md5, not a secret
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png").write_bytes(b"another picture")
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, verify_md5=True, check_existing_md5=True)
        )

    assert report.counts() == {"failed": 1}
    assert (tmp_path / "1.png").read_bytes() == b"another picture"
    assert cdn.requests[cdn_name(md5, "png")] == 0


# ------------------------------------------------------------------------- failures


def test_404_is_terminal_and_not_retried(tmp_path):
    cdn = FakeCdn()
    posts = make_posts([(1, _md5("absent"), "png", 10)])

    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, max_retries=3, try_alt_sources=False)
        )

    assert report.counts() == {"missing": 1}
    assert cdn.requests[cdn_name(_md5("absent"), "png")] == 1


def test_503_is_retried_until_it_succeeds(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("stream")
    data = body(300)
    name = cdn.add(cdn_name(md5, "png"), data)
    cdn.fail_times[name] = 2
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, max_retries=4))

    assert report.counts() == {"ok": 1}
    assert cdn.requests[name] == 3
    assert (tmp_path / "1.png").read_bytes() == data


def test_retries_are_bounded(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("storm")
    name = cdn.add(cdn_name(md5, "png"), body(100))
    cdn.fail_times[name] = 99
    posts = make_posts([(1, md5, "png", 100)])

    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, max_retries=2, try_alt_sources=False)
        )

    assert report.counts() == {"failed": 1}
    assert cdn.requests[name] == 3
    assert "503" in report.failed["reason"][0]


def test_short_body_is_treated_as_corruption(tmp_path):
    """A truncated response must not be renamed into place as if it were complete."""
    cdn = FakeCdn()
    md5 = _md5("gorge")
    data = body(900)
    name = cdn.add(cdn_name(md5, "png"), data)
    cdn.truncate[name] = 400
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, max_retries=1, try_alt_sources=False)
        )

    assert report.counts() == {"failed": 1}
    assert "size mismatch" in report.failed["reason"][0]
    assert not (tmp_path / "1.png").exists()
    assert not list(tmp_path.glob("*.part"))


# --------------------------------------------------------------------------- resume


def test_partial_file_resumes_with_a_range_request(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("canyon")
    data = body(2000)
    name = cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(data[:750])
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    assert cdn.ranges == [(name, "bytes=750-")]
    assert (tmp_path / "1.png").read_bytes() == data
    # Only the remaining bytes crossed the wire.
    assert report.bytes_downloaded == len(data) - 750


def test_complete_part_file_is_renamed_without_a_request(tmp_path):
    """Killed after the last chunk but before the rename -- costs no traffic to fix."""
    cdn = FakeCdn()
    md5 = _md5("delta")
    data = body(640)
    name = cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    assert cdn.requests[name] == 0
    assert (tmp_path / "1.png").read_bytes() == data


def test_server_ignoring_range_still_produces_a_correct_file(tmp_path):
    """A 200 answer to a Range request means start over, not append to the part."""
    cdn = FakeCdn(support_range=False)
    md5 = _md5("basin")
    data = body(1200)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(data[:500])
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data


def test_oversized_part_file_is_discarded(tmp_path):
    """A part longer than the file cannot be a prefix of it, so it is not resumed."""
    cdn = FakeCdn()
    md5 = _md5("summit")
    data = body(300)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(body(9000, b"junk"))
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    assert cdn.ranges == []


def test_resume_disabled_starts_over(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("plain")
    data = body(400)
    cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(data[:100])
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, resume=False))

    assert report.counts() == {"ok": 1}
    assert cdn.ranges == []
    assert (tmp_path / "1.png").read_bytes() == data


# --------------------------------------------------------------------- cancellation


def test_cancellation_stops_early_and_still_reports_every_post(tmp_path):
    cdn = FakeCdn(delay=0.05)
    specs = []
    for i in range(40):
        md5 = _md5(f"slow-{i}")
        cdn.add(cdn_name(md5, "png"), body(256))
        specs.append((i + 1, md5, "png", 256))
    posts = make_posts(specs)
    token = Cancellation()
    threading.Timer(0.15, token.cancel).start()

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, concurrency=2), cancel=token)

    assert report.cancelled
    assert report.accounts_for_all()
    assert report.counts().get("cancelled", 0) > 0
    # A transfer the user stopped is cancelled, not failed: reporting it as a failure
    # would send them investigating posts that are perfectly fine.
    assert report.failed.is_empty()
    # Whatever did finish is a whole, correct file rather than a truncated one.
    for path in report.ok["path"].to_list():
        assert Path(path).stat().st_size == 256


def test_a_stopped_download_does_not_count_what_it_skipped_as_progress(tmp_path):
    """Stopping marks the posts still queued as cancelled; counting those as progress
    sent a stopped job's bar to the end while nothing more was saved."""
    from boorulab.events import CollectingReporter, Progress, StageFinished

    cdn = FakeCdn(delay=0.05)
    specs = []
    for i in range(40):
        md5 = _md5(f"stop-{i}")
        cdn.add(cdn_name(md5, "png"), body(64))
        specs.append((i + 1, md5, "png", 64))
    token = Cancellation()
    threading.Timer(0.15, token.cancel).start()
    reporter = CollectingReporter()
    with CdnServer(cdn) as live:
        report = download(
            make_posts(specs),
            tmp_path,
            options=opts_for(live, concurrency=2),
            cancel=token,
            reporter=reporter,
        )
    stopped = report.counts().get("cancelled", 0)
    finished = reporter.of_type(StageFinished)[-1]
    assert stopped > 0
    assert finished.done == len(specs) - stopped
    assert max((e.done for e in reporter.of_type(Progress)), default=0) <= finished.done


def test_cancelling_before_the_run_downloads_nothing(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("halted")
    cdn.add(cdn_name(md5, "png"), body(100))
    posts = make_posts([(1, md5, "png", 100)])
    token = Cancellation()
    token.cancel()

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live), cancel=token)

    assert report.counts() == {"cancelled": 1}
    assert cdn.requests[cdn_name(md5, "png")] == 0


# ------------------------------------------------------------------- alt sources


def test_link_extension_reads_the_path_not_the_whole_string():
    assert link_extension("https://host/img/a_p3.png") == "png"
    assert link_extension("https://host/v/clip.mp4?tag=12") == "mp4"
    assert link_extension("https://host/a.jpeg") == "jpg"
    # A gallery page, not a file.
    assert link_extension("https://host/artworks/148745206") is None
    # The case a substring test misses entirely.
    assert link_extension("https://pbs.example.com/media/Fx?format=jpg&name=orig") == "jpg"
    # ".png" appearing in a path segment is not an extension.
    assert link_extension("https://host/about.png.html") is None


def test_direct_source_links_prefers_the_posts_own_extension():
    sources = [
        "https://host/gallery/1234",
        "https://host/mirror/leaf.jpg",
        "https://host/original/leaf.png",
    ]
    assert direct_source_links(sources, prefer_ext="png") == (
        "https://host/original/leaf.png",
        "https://host/mirror/leaf.jpg",
    )
    assert direct_source_links([]) == ()
    assert direct_source_links(None) == ()
    assert direct_source_links(["https://host/page"]) == ()


def test_alt_source_is_used_when_the_cdn_has_nothing(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("vanished")
    data = body(700)
    cdn.add(f"{md5}.jpg", data)

    with CdnServer(cdn) as live:
        # The post's own file is absent from /data, but one of its sources is a direct
        # link that does resolve. A gallery page sits in front of it, as it usually
        # does in the real export.
        posts = make_posts([(1, md5, "png", 999)]).with_columns(
            pl.Series("source", [["https://host/page/1", live.alt_url(f"{md5}.jpg")]])
        )
        report = download(posts, tmp_path, options=opts_for(live, verify_md5=True))

    assert report.counts() == {"ok": 1}
    # Saved under the extension the working link implies, not the site's.
    assert (tmp_path / "1.jpg").read_bytes() == data
    assert not (tmp_path / "1.png").exists()
    # Another host's bytes, not the site's: kept, and never passed off as the original.
    assert report.unverified["id"].to_list() == [1]
    assert "is not the site's" in report.unverified["reason"][0]


def test_an_alt_source_copy_with_the_sites_md5_is_verified(tmp_path):
    import hashlib

    data = body(700)
    md5 = hashlib.md5(data).hexdigest()
    cdn = FakeCdn()
    cdn.add(f"{md5}.jpg", data)

    with CdnServer(cdn) as live:
        posts = make_posts([(1, md5, "png", 999)]).with_columns(
            pl.Series("source", [[live.alt_url(f"{md5}.jpg")]])
        )
        report = download(posts, tmp_path, options=opts_for(live, verify_md5=True))

    assert report.counts() == {"ok": 1}
    assert report.unverified.is_empty()


def test_alt_source_pass_is_skipped_when_disabled(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("ignored")
    posts = make_posts([(1, md5, "png", 10)])
    posts = posts.with_columns(pl.Series("source", [["https://host/elsewhere/leaf.png"]]))

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, try_alt_sources=False))

    assert report.counts() == {"missing": 1}


# ------------------------------------------------------------------------ reporting


def test_failures_are_reported_as_events_not_printed(tmp_path):
    """Contract R5: the library emits typed events; only the CLI writes to a terminal."""
    cdn = FakeCdn()
    posts = make_posts([(1, _md5("nowhere"), "png", 10)])
    reporter = CollectingReporter()

    with CdnServer(cdn) as live:
        download(
            posts,
            tmp_path,
            options=opts_for(live, try_alt_sources=False),
            reporter=reporter,
        )

    failures = reporter.of_type(ItemFailed)
    assert [f.item for f in failures] == ["1"]
    assert "404" in failures[0].reason


def test_empty_selection_is_a_no_op(tmp_path):
    empty = make_posts([]).clear()
    report = download(empty, tmp_path)
    assert len(report) == 0
    assert report.accounts_for_all()
    assert report.counts() == {}


def test_report_merge_lets_the_later_pass_win():
    first = DownloadReport(
        df=pl.DataFrame(
            {
                "id": pl.Series([1, 2], dtype=pl.UInt32),
                "status": ["ok", "missing"],
                "path": ["a", ""],
                "bytes": pl.Series([10, 0], dtype=pl.UInt64),
                "url": ["u1", "u2"],
                "reason": ["", "404"],
            }
        ),
        requested=2,
    )
    second = DownloadReport(
        df=pl.DataFrame(
            {
                "id": pl.Series([2], dtype=pl.UInt32),
                "status": ["ok"],
                "path": ["b"],
                "bytes": pl.Series([20], dtype=pl.UInt64),
                "url": ["alt"],
                "reason": [""],
            }
        ),
        requested=1,
    )
    merged = first.merge(second)
    assert merged.counts() == {"ok": 2}
    assert merged.requested == 2
    assert merged.accounts_for_all()


def test_download_refuses_to_run_inside_an_event_loop():
    import asyncio

    async def attempt():
        with pytest.raises(RuntimeError, match="download_async"):
            download(make_posts([]).clear(), ".")

    asyncio.run(attempt())


# ---------------------------------------------------------------- rate limiting


def test_retry_after_seconds_is_parsed():
    from boorulab.download.files import parse_retry_after

    assert parse_retry_after("30") == 30.0
    assert parse_retry_after(" 2.5 ") == 2.5
    assert parse_retry_after(None) is None
    assert parse_retry_after("later") is None
    # A date in the past means "now", never a negative sleep.
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0


def test_retry_after_http_date_is_parsed():
    import datetime as dt
    from email.utils import format_datetime

    from boorulab.download.files import parse_retry_after

    when = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=45)
    seconds = parse_retry_after(format_datetime(when))
    assert seconds is not None and 40 <= seconds <= 50


def test_429_is_retried_and_then_succeeds(tmp_path):
    cdn = FakeCdn(rate_limit=3, retry_after="0")
    md5 = _md5("busy")
    data = body(400)
    name = cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, max_retries=5))

    assert report.counts() == {"ok": 1}
    assert cdn.requests[name] == 4
    assert (tmp_path / "1.png").read_bytes() == data


def test_retry_after_is_obeyed_rather_than_the_backoff(tmp_path):
    """The server's own instruction beats our guess at a delay."""
    cdn = FakeCdn(rate_limit=1, retry_after="1")
    md5 = _md5("waiting")
    data = body(64)
    cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        started = time.perf_counter()
        # A backoff of 1ms would finish immediately; obeying Retry-After takes ~1s.
        report = download(
            posts,
            tmp_path,
            options=opts_for(live, backoff_base=0.001, backoff_max=0.002),
        )
        elapsed = time.perf_counter() - started

    assert report.counts() == {"ok": 1}
    assert elapsed >= 0.9, f"did not wait out Retry-After (took {elapsed:.2f}s)"


def test_a_retry_after_of_a_day_ends_the_save_at_once(tmp_path):
    """The run neither hangs for the day nor asks again before it is over."""
    cdn = FakeCdn(rate_limit=1, retry_after="86400")
    md5 = _md5("tomorrow")
    name = cdn.add(cdn_name(md5, "png"), body(32))
    posts = make_posts([(1, md5, "png", 32)])

    with CdnServer(cdn) as live:
        started = time.perf_counter()
        report = download(posts, tmp_path, options=opts_for(live, max_retry_after=0.2))
        elapsed = time.perf_counter() - started

    assert report.counts() == {"failed": 1} and cdn.requests[name] == 1
    assert report.failed["reason"][0].startswith(
        "429 Too Many Requests: the site asked for no more"
    )
    assert elapsed < 10, "a day-long Retry-After must not hang the run"


def test_concurrency_falls_when_the_server_pushes_back(tmp_path):
    """The client must actually reduce load, not just retry at the same rate.

    The server refuses whenever more than four requests are in flight, so a client
    that only retried would keep being refused. Finishing at all is the assertion.
    """
    cdn = FakeCdn(max_allowed_in_flight=4, retry_after="0", delay=0.01)
    specs = []
    for i in range(40):
        md5 = _md5(f"crowd-{i}")
        cdn.add(cdn_name(md5, "png"), body(128))
        specs.append((i + 1, md5, "png", 128))
    posts = make_posts(specs)

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, concurrency=32, max_retries=8))

    assert report.counts() == {"ok": 40}
    assert cdn.rejections > 0, "the test did not exercise any pushback"


def _crowd(cdn: FakeCdn, count: int, size: int = 256) -> pl.DataFrame:
    specs = []
    for i in range(count):
        md5 = _md5(f"meadow-{i}")
        cdn.add(cdn_name(md5, "png"), body(size))
        specs.append((i + 1, md5, "png", size))
    return make_posts(specs)


@pytest.mark.parametrize("retry_after", [None, "0"])
def test_a_site_that_refuses_for_longer_than_a_files_tries_is_waited_out(tmp_path, retry_after):
    """Danbooru's file server refused for over ten seconds: every file's tries ran out in
    seven, and 61 of 100 posts failed. A 429 is about the client, not the file, so it is
    no try of the file's, and everything rests together instead of asking on."""
    cdn = FakeCdn(refuse_for=0.8, retry_after=retry_after)
    posts = _crowd(cdn, 40)
    reporter = CollectingReporter()

    with CdnServer(cdn) as live:
        report = download(
            posts,
            tmp_path,
            options=opts_for(live, concurrency=16, max_retries=2, backoff_max=1.0),
            reporter=reporter,
        )

    assert report.counts() == {"ok": 40}
    # The first sixteen, then fewer each time (8, 4, 2...) at growing intervals: not three
    # tries for each of the 40.
    assert 16 <= cdn.rejections <= 45, cdn.rejections
    said = [e.detail for e in reporter.of_type(Progress)]
    assert "waiting: the site asked for fewer requests" in said


def test_split_files_wait_out_a_refusal_and_no_more_are_split(tmp_path):
    cdn = FakeCdn(refuse_for=0.5)
    posts = _crowd(cdn, 12, 256 * 1024)
    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live, concurrency=4, max_retries=1))

    assert report.counts() == {"ok": 12}
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f"{i}.png" for i in range(1, 13))
    # The four files begun before the refusal are fetched in parts, the rest whole.
    assert len({name for name, _ in cdn.ranges}) == 4


def test_a_site_that_never_stops_refusing_is_given_up_on(tmp_path):
    cdn = FakeCdn(refuse_for=3600)
    posts = _crowd(cdn, 60)
    with CdnServer(cdn) as live:
        report = download(
            posts,
            tmp_path,
            options=opts_for(live, concurrency=8, max_retries=2, max_retry_after=0.3),
        )

    assert report.counts() == {"failed": 60}
    assert set(report.failed["reason"].str.starts_with("429 Too Many Requests: the site kept")) == {
        True
    }
    # Those not asked for yet when it gave up never are.
    assert sum(cdn.requests.values()) < 60


def test_a_save_that_asks_for_no_retries_is_not_kept_waiting(tmp_path):
    cdn = FakeCdn(refuse_for=3600)
    posts = _crowd(cdn, 3)
    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, max_retries=0))
    assert report.counts() == {"failed": 3} and sum(cdn.requests.values()) == 3


@pytest.mark.parametrize("concurrency", [4, 32])
@pytest.mark.parametrize("retries", [4, 0])
@pytest.mark.parametrize("retry_after", ["60", None])
def test_a_stop_ends_a_rest_at_once(tmp_path, concurrency, retries, retry_after):
    """The stop comes half a second into the rest. With 32 transfers most are waiting for
    a place, not for the rest to end, and each has to be told: they once waited for good.
    So the save runs on a thread of its own, which a hang doesn't take the tests with."""
    cdn = FakeCdn(refuse_for=3600, retry_after=retry_after)
    posts = _crowd(cdn, 80)
    cancel = Cancellation()
    reports: list[DownloadReport] = []
    with CdnServer(cdn) as live:
        options = opts_for(
            live, concurrency=concurrency, max_retries=retries, backoff_base=20.0, backoff_max=60.0
        )
        save = threading.Thread(
            target=lambda: reports.append(
                download(posts, tmp_path, options=options, cancel=cancel)
            ),
            daemon=True,
        )
        save.start()
        time.sleep(0.5)
        cancel.cancel()
        save.join(timeout=10)
        assert not save.is_alive(), "the save is still waiting"
    if retries or retry_after:
        assert reports[0].cancelled and reports[0].counts()["cancelled"] >= 80 - concurrency
    assert reports[0].accounts_for_all()


def test_a_site_that_goes_on_serving_is_not_given_up_on(tmp_path):
    """It lets one request in at a time and refuses the other at once, so each file's
    answer comes after a refusal that was sent beside it. It is an answer all the same."""
    cdn = FakeCdn(max_allowed_in_flight=1, delay=0.03)
    posts = _crowd(cdn, 60)
    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, concurrency=8, max_retry_after=0.4)
        )
    assert report.counts() == {"ok": 60}
    assert cdn.rejections > 10, "the site refused too little to try this"


def test_a_site_busy_sending_one_file_is_not_given_up_on(tmp_path):
    """Each file takes three times as long to send as a refusal is borne, and all other
    requests are refused meanwhile. The site is serving: its next file comes after."""
    cdn = FakeCdn(max_allowed_in_flight=1, send_for=0.9)
    posts = _crowd(cdn, 4)
    with CdnServer(cdn) as live:
        report = download(
            posts, tmp_path, options=opts_for(live, concurrency=4, max_retry_after=0.3)
        )
    assert report.counts() == {"ok": 4}
    assert cdn.rejections > 8, "the site refused too little to try this"


@pytest.mark.parametrize("changed", [{"adaptive_concurrency": False}, {"max_retries": 1}])
def test_only_a_refusal_waited_out_stops_the_splitting(tmp_path, changed):
    """With the slowing down turned off a 429 is one of a file's tries, as a 503 is."""
    cdn = FakeCdn(rate_limit=1)
    posts = _crowd(cdn, 6, 256 * 1024)
    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live, concurrency=1, **changed))
    assert report.counts() == {"ok": 6}
    split = len({name for name, _ in cdn.ranges})
    assert split == (6 if "adaptive_concurrency" in changed else 1)


def test_a_part_told_to_try_again_in_no_time_still_pauses(tmp_path):
    cdn = FakeCdn(retry_after="0")
    posts = _crowd(cdn, 1, 256 * 1024)
    cdn.fail_times[next(iter(cdn.files))] = 4
    with CdnServer(cdn) as live:
        started = time.perf_counter()
        report = download(
            posts, tmp_path, options=split_opts(live, backoff_base=0.4, backoff_max=0.4)
        )
        elapsed = time.perf_counter() - started
    assert report.counts() == {"ok": 1} and elapsed >= 0.2


def test_a_refusal_from_a_burst_counts_once():
    import asyncio

    from boorulab.download.files import _Throttle

    async def run():
        throttle = _Throttle(32, patience=60.0, first_rest=0.01)
        sent = time.monotonic()
        for _ in range(32):
            assert await throttle.refused(sent, None, "429")
        assert throttle.limit == 16 and throttle.backoffs == 1
        assert await throttle.refused(time.monotonic() + 1, None, "429")
        assert throttle.limit == 8 and throttle.backoffs == 2

    asyncio.run(run())


def test_adaptive_concurrency_can_be_switched_off(tmp_path):
    from boorulab.download.files import _Throttle

    throttle = _Throttle(16, floor=2, adaptive=False)

    async def check():
        await throttle.penalise(None)
        return throttle.limit

    import asyncio

    assert asyncio.run(check()) == 16


def test_throttle_halves_and_recovers_one_at_a_time():
    import asyncio

    from boorulab.download.files import _Throttle

    async def run():
        throttle = _Throttle(16, floor=2)
        await throttle.penalise(None)
        assert throttle.limit == 8
        await throttle.penalise(None)
        assert throttle.limit == 4
        # Recovery is additive: one slot per stretch of clean responses, so a burst
        # of successes cannot immediately restore the load that caused the problem.
        for _ in range(throttle.limit * 4):
            await throttle.reward()
        assert throttle.limit == 5
        # And it never falls below the floor.
        for _ in range(10):
            await throttle.penalise(None)
        assert throttle.limit == 2
        return True

    assert asyncio.run(run())


# ----------------------------------------------------------- parallel segments


def split_opts(cdn: FakeCdn, **kwargs) -> DownloadOptions:
    kwargs.setdefault("split_large_files", 4)
    kwargs.setdefault("min_split_size", 64 * 1024)
    return opts_for(cdn, **kwargs)


def test_a_large_file_is_fetched_in_parallel_ranges(tmp_path):
    """Several range requests within one file, the equivalent of aria2's -x: where a
    one-connection-per-file client is slowest."""
    cdn = FakeCdn()
    md5 = _md5("wide")
    data = body(400_000, b"pine")
    name = cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    # Four ranges, covering the file exactly once between them.
    assert cdn.requests[name] == 4
    starts = sorted(int(r.split("=")[1].split("-")[0]) for _, r in cdn.ranges)
    assert starts == [0, 100_000, 200_000, 300_000]
    # No fragments left behind.
    assert not list(tmp_path.glob("*.p[0-9]"))


def test_segments_cover_a_size_that_does_not_divide_evenly(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("odd")
    data = body(300_001, b"oak")
    cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data


def test_small_files_are_not_split(tmp_path):
    """Below min_split_size the request overhead would cost more than it saves."""
    cdn = FakeCdn()
    md5 = _md5("pebble")
    data = body(50_000)
    name = cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert cdn.requests[name] == 1
    assert cdn.ranges == []


def test_splitting_can_be_disabled(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("single")
    data = body(400_000)
    name = cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live, split_large_files=1))

    assert report.counts() == {"ok": 1}
    assert cdn.requests[name] == 1
    assert (tmp_path / "1.png").read_bytes() == data


def test_a_server_without_range_support_falls_back_to_one_connection(tmp_path):
    """A 200 in answer to a Range request means the split is impossible, not failed.

    Writing that body into a segment would corrupt the join, so the whole attempt is
    abandoned and the file is fetched on a single connection instead.
    """
    cdn = FakeCdn(support_range=False)
    md5 = _md5("norange")
    data = body(400_000, b"fern")
    cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    assert not list(tmp_path.glob("*.p[0-9]"))


def test_an_interrupted_split_resumes_each_segment(tmp_path):
    """A segment file's length is exactly how far that range got, so it can continue."""
    cdn = FakeCdn()
    md5 = _md5("halfway")
    data = body(400_000, b"birch")
    name = cdn.add(cdn_name(md5, "png"), data)
    posts = make_posts([(1, md5, "png", len(data))])

    # Segment 0 covers 0..99,999 and is half done; segment 2 is complete.
    (tmp_path / "1.png.p0").write_bytes(data[0:50_000])
    (tmp_path / "1.png.p2").write_bytes(data[200_000:300_000])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    # The finished segment cost no request at all; the half-done one resumed.
    assert cdn.requests[name] == 3
    starts = sorted(int(r.split("=")[1].split("-")[0]) for _, r in cdn.ranges)
    assert starts == [50_000, 100_000, 300_000]
    assert report.bytes_downloaded == len(data) - 150_000


def test_a_segment_cut_off_partway_resumes_from_what_reached_the_disk(tmp_path):
    """A transfer that drops after sending part of its range has written those bytes,
    though the attempt ends in an error. The retry continues after them: asking for them
    again appended them twice to a segment resumed from an earlier run, and the joined
    file came out too long (the release review, after a run was killed: "size mismatch
    after joining: got 11,979,953, expected 11,885,425")."""
    cdn = FakeCdn()
    md5 = _md5("dropped")
    data = body(400_000, b"larch")
    name = cdn.add(cdn_name(md5, "png"), data)
    # A run stopped hard: three segments done, the second half done.
    for index in (0, 2, 3):
        (tmp_path / f"1.png.p{index}").write_bytes(data[index * 100_000 : (index + 1) * 100_000])
    (tmp_path / "1.png.p1").write_bytes(data[100_000:150_000])
    cdn.hang_up[name] = [30_000]  # the resumed range drops after 30,000 more bytes
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live, try_alt_sources=False))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    # Resumed at 150,000, cut off, then continued where the bytes on disk end.
    assert cdn.ranges == [(name, "bytes=150000-199999"), (name, "bytes=180000-199999")]
    # Every byte that reached the disk counts as downloaded, once.
    assert report.bytes_downloaded == 50_000
    assert not list(tmp_path.glob("*.p[0-9]"))


def test_a_transfer_cut_off_partway_resumes_on_one_connection_too(tmp_path):
    cdn = FakeCdn()
    md5 = _md5("dropped-once")
    data = body(40_000, b"yew")
    name = cdn.add(cdn_name(md5, "png"), data)
    cdn.hang_up[name] = [12_000]
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    assert cdn.ranges == [(name, "bytes=12000-")]


def test_split_and_unsplit_resume_states_stay_separate(tmp_path):
    """An existing .part means a single-connection resume, so no split is attempted.

    The two mechanisms use different files; letting both run for one download would
    mean two writers disagreeing about the same bytes.
    """
    cdn = FakeCdn()
    md5 = _md5("mixedstate")
    data = body(400_000, b"cedar")
    name = cdn.add(cdn_name(md5, "png"), data)
    (tmp_path / "1.png.part").write_bytes(data[:120_000])
    posts = make_posts([(1, md5, "png", len(data))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live))

    assert report.counts() == {"ok": 1}
    assert (tmp_path / "1.png").read_bytes() == data
    assert cdn.requests[name] == 1
    assert cdn.ranges == [(name, "bytes=120000-")]


def test_a_corrupt_join_is_rejected_rather_than_delivered(tmp_path):
    """If the pieces do not add up to the expected size, nothing is renamed into place."""
    cdn = FakeCdn()
    md5 = _md5("mismatch")
    data = body(400_000)
    cdn.add(cdn_name(md5, "png"), data)
    # The database says the file is longer than the server will ever serve.
    posts = make_posts([(1, md5, "png", 500_000)])

    with CdnServer(cdn) as live:
        report = download(
            posts,
            tmp_path,
            options=split_opts(live, max_retries=0, try_alt_sources=False),
        )

    assert report.counts() == {"failed": 1}
    assert not (tmp_path / "1.png").exists()


def test_alt_source_uses_a_format_parameter_link(tmp_path):
    """A shape a substring test cannot match, taken from real data.

    Post 6404607 is absent from the CDN and its only usable source is
    ``pbs.twimg.com/media/HITDHrsWAAANZL7?format=jpg&name=orig``, which
    ``'.jpg' in link`` fails, so a substring test would report no alternative source. Fetched through the query parameter it comes back byte for
    byte identical to what the CDN used to hold.
    """
    cdn = FakeCdn()
    md5 = _md5("formatparam")
    data = body(2048, b"sky")
    cdn.add("HITDHrsWAAANZL7", data)

    with CdnServer(cdn) as live:
        page = "https://example.test/status/2054981882345845162"
        direct = live.alt_url("HITDHrsWAAANZL7") + "?format=jpg&name=orig"
        posts = make_posts([(6404607, md5, "png", 224_726)]).with_columns(
            pl.Series("source", [[page, direct]])
        )
        report = download(posts, tmp_path, options=opts_for(live))

    assert report.counts() == {"ok": 1}
    # Saved under the extension the query parameter implies, not the site's .png.
    assert (tmp_path / "6404607.jpg").read_bytes() == data
    assert not (tmp_path / "6404607.png").exists()
    # The gallery page was never requested; only the direct link was.
    assert cdn.requests["HITDHrsWAAANZL7"] == 1


# ---------------------------------------------------------- md5, free space, speed


def test_an_original_is_checked_against_the_sites_md5(tmp_path):
    """A file whose bytes are not what the site published is fetched again, then
    reported failed -- never kept. A sample has no published md5 to check."""
    cdn = FakeCdn()
    good, bad = body(900, b"fern"), body(900, b"moss")
    good_md5 = hashlib.md5(good).hexdigest()
    cdn.add(cdn_name(good_md5, "png"), good)
    wrong = _md5("not the bytes")
    bad_name = cdn.add(cdn_name(wrong, "png"), bad)
    posts = make_posts([(1, good_md5, "png", len(good)), (2, wrong, "png", len(bad))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=opts_for(live, verify_md5=True, max_retries=1))

    assert report.counts() == {"ok": 1, "failed": 1}
    assert "md5 mismatch" in report.failed["reason"][0]
    assert cdn.requests[bad_name] == 2, "fetched again before failing"
    assert (tmp_path / "1.png").read_bytes() == good and not (tmp_path / "2.png").exists()
    sample = plan_downloads(posts, "out", DownloadOptions(cdn=CdnLayout(variant="sample")))
    assert sample["expected_md5"].to_list() == [None, None]


def test_a_finished_part_file_and_a_split_one_are_checked_too(tmp_path):
    """The two other ways a file is finished: a .part a killed run completed, and the
    join of parallel ranges."""
    cdn = FakeCdn()
    small, large = body(640, b"oak"), body(400_000, b"pine")
    small_md5, large_md5 = hashlib.md5(small).hexdigest(), hashlib.md5(large).hexdigest()
    small_name = cdn.add(cdn_name(small_md5, "png"), small)
    cdn.add(cdn_name(large_md5, "png"), large)
    (tmp_path / "1.png.part").write_bytes(body(640, b"elm"))  # complete, but corrupt
    posts = make_posts([(1, small_md5, "png", len(small)), (2, large_md5, "png", len(large))])

    with CdnServer(cdn) as live:
        report = download(posts, tmp_path, options=split_opts(live, verify_md5=True))

    assert report.counts() == {"ok": 2}
    assert cdn.requests[small_name] == 1, "the corrupt part was fetched again"
    assert (tmp_path / "1.png").read_bytes() == small
    assert (tmp_path / "2.png").read_bytes() == large


def test_a_disk_too_small_says_its_figure_leaves_out_the_sizes_not_given(tmp_path, monkeypatch):
    import sys

    from boorulab.errors import NotEnoughSpaceError

    dl = sys.modules["boorulab.download"]
    monkeypatch.setattr(dl, "free_space", lambda path: 1_000_000_000)
    paths = [str(tmp_path / "1.png"), str(tmp_path / "2.png")]
    plan = pl.DataFrame(
        {"path": paths, "expected_size": [2_000_000_000, None]},
        schema_overrides={"expected_size": pl.UInt32},
    )
    with pytest.raises(NotEnoughSpaceError, match="with a known size need 2.0 GB"):
        dl.check_space(plan, tmp_path)
    with pytest.raises(NotEnoughSpaceError, match="files still to fetch need 2.0 GB"):
        dl.check_space(plan.head(1), tmp_path)


def test_a_save_the_disk_cannot_hold_is_refused_before_fetching(tmp_path, monkeypatch):
    """Only what is still to fetch counts: a file already in place is not needed again."""
    import sys

    dl = sys.modules["boorulab.download"]  # the package; its name is also a function
    from boorulab.errors import NotEnoughSpaceError

    cdn = FakeCdn()
    first, second = body(1000), body(3000)
    names = [cdn.add(cdn_name(_md5(s), "png"), d) for s, d in (("a", first), ("b", second))]
    posts = make_posts([(1, _md5("a"), "png", 1000), (2, _md5("b"), "png", 3000)])
    monkeypatch.setattr(dl, "free_space", lambda path: 3500)

    with CdnServer(cdn) as live:
        with pytest.raises(NotEnoughSpaceError, match="need 4,000 bytes") as caught:
            download(posts, tmp_path, options=opts_for(live))
        assert (caught.value.needed, caught.value.free) == (4000, 3500)
        assert all(cdn.requests[n] == 0 for n in names)
        (tmp_path / "1.png").write_bytes(first)
        assert download(posts, tmp_path, options=opts_for(live)).counts() == {"skipped": 1, "ok": 1}
        monkeypatch.setattr(dl, "free_space", lambda path: 0)
        unchecked = download(
            posts, tmp_path / "again", options=opts_for(live, check_free_space=False)
        )
    assert unchecked.counts() == {"ok": 2}


def test_a_speed_limit_holds_across_transfers(tmp_path):
    """Two files of 60 KB at 40 KB/s: the bucket starts with a second's worth, so the
    rest takes about two seconds more however many transfers share it."""
    cdn = FakeCdn()
    specs = []
    for i in range(2):
        data = body(60_000, f"tree{i}".encode())
        cdn.add(cdn_name(_md5(f"t{i}"), "png"), data)
        specs.append((i + 1, _md5(f"t{i}"), "png", len(data)))
    posts = make_posts(specs)

    with CdnServer(cdn) as live:
        started = time.perf_counter()
        report = download(
            posts, tmp_path, options=opts_for(live, max_speed=40_000, split_large_files=1)
        )
        elapsed = time.perf_counter() - started

    assert report.counts() == {"ok": 2}
    assert 1.8 <= elapsed < 6


def test_a_stalled_server_fails_the_post_not_the_run(tmp_path):
    """A server that stops answering is given up on after the timeout and the retries:
    that post fails, and the download ends rather than waiting for ever."""
    import time

    cdn = FakeCdn(delay=2)
    md5 = _md5("stalls")
    cdn.add(f"{md5}.png", body(100))

    with CdnServer(cdn) as live:
        posts = make_posts([(1, md5, "png", 100)])
        started = time.monotonic()
        report = download(posts, tmp_path, options=opts_for(live, timeout=0.2, max_retries=1))
        took = time.monotonic() - started  # before the stand-in server waits out its delay

    assert report.counts() == {"failed": 1}
    assert took < 1.5
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize(
    "link, safe",
    [
        ("https://files.example.org/a.png", "https://files.example.org/a.png"),
        ("http://files.example.org/a.png", "https://files.example.org/a.png"),  # upgraded
        ("http://127.0.0.1:8000/a.png", None),
        ("http://localhost/a.png", None),
        ("http://192.168.1.1/admin.png", None),
        ("http://10.0.0.5/a.png", None),
        ("http://[::1]/a.png", None),
        ("http://169.254.169.254/latest.png", None),  # a cloud machine's metadata service
        ("http://printer.local/a.png", None),
        ("file:///etc/passwd.png", None),
        ("ftp://files.example.org/a.png", None),
    ],
)
def test_a_source_link_is_never_sent_to_this_computer_or_the_local_network(link, safe):
    from boorulab.download.urls import safe_source_link

    assert safe_source_link(link) == safe


def test_local_sources_are_followed_only_beside_a_local_cdn():
    sources = ["http://127.0.0.1:9/x.png", "https://files.example.org/y.png"]
    assert direct_source_links(sources) == ("https://files.example.org/y.png",)
    assert direct_source_links(sources, allow_local=True)[0] == "http://127.0.0.1:9/x.png"
