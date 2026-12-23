"""Downloading a site's export files (``boorulab db download``), and bringing a database
up to date by what its site offers (``boorulab db update``), against a stand-in site: a
fake API that gives the list and a fake file host that serves the files."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
from pathlib import Path

import pytest

from boorulab.api import site_exports
from boorulab.api.site_exports import LOCK_NAME, _Lock, download_exports
from boorulab.api.update import download_database, update_database, update_way
from boorulab.db import build_database
from boorulab.db.common import BuildReport
from boorulab.db.resolve import db_status, file_key
from boorulab.download import single
from boorulab.download.single import FetchError, WantedFile, fetch_file
from boorulab.errors import ApiError, Cancelled, ConfigError, NotEnoughSpaceError, StateError
from boorulab.events import Cancellation, CollectingReporter, Progress
from boorulab.paths import DbPaths
from boorulab.sites import E621, SITES, register_site

from . import fixtures
from .fake_api import ApiServer, FakeApi, local_site
from .fake_cdn import CdnServer, FakeCdn

#: Large enough to come in many chunks, so a transfer can be stopped partway.
BODY = bytes(range(256)) * 4000  # 1,024,000 bytes


@pytest.fixture
def server():
    with ApiServer(FakeApi()) as api:
        yield api


@pytest.fixture
def cdn():
    with CdnServer(FakeCdn()) as files:
        yield files


@pytest.fixture(autouse=True)
def no_stored_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------- one file


def fetch(wanted: WantedFile, **options):
    """Run fetch_file with a session of its own, as download_exports does."""
    import aiohttp

    async def run():
        async with aiohttp.ClientSession(auto_decompress=False) as session:
            return await fetch_file(session, wanted, backoff_base=0.01, backoff_max=0.05, **options)

    return asyncio.run(run())


def wanted_file(cdn: FakeCdn, target: Path, body: bytes = BODY, **changes) -> WantedFile:
    cdn.add("posts.csv.gz", body)
    given = {
        "url": cdn.alt_url("posts.csv.gz"),
        "target": target,
        "size": len(body),
        "checksum": sha(body),
        **changes,
    }
    return WantedFile(**given)


def test_a_file_is_fetched_checked_and_named(cdn, tmp_path):
    target = tmp_path / "deep" / "posts-2026-12-17.csv.gz"
    seen: list[int] = []
    result = fetch(wanted_file(cdn, target), progress=seen.append)
    assert target.read_bytes() == BODY
    assert (result.written, result.resumed, result.restarted) == (len(BODY), 0, False)
    assert seen[0] == 0 and seen[-1] == len(BODY) and seen == sorted(seen)
    assert [p.name for p in target.parent.iterdir()] == [target.name]  # no part, no note
    assert cdn.requests["posts.csv.gz"] == 1 and cdn.ranges == []


def test_a_dropped_connection_is_carried_on_from_where_it_stopped(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = wanted_file(cdn, target)
    cdn.hang_up["posts.csv.gz"] = [300_000]
    fetch(wanted)
    assert target.read_bytes() == BODY
    assert len(cdn.ranges) == 1 and cdn.ranges[0][1].startswith("bytes=")
    assert int(cdn.ranges[0][1][6:-1]) > 0


def stop_partway(cdn, target: Path, at: int = 200_000, **changes) -> WantedFile:
    """Fetch until ``at`` bytes are on disk, then stop, as a user does."""
    cancel = Cancellation()
    wanted = wanted_file(cdn, target, **changes)

    def progress(done: int) -> None:
        if done >= at:
            cancel.cancel()

    with pytest.raises(Cancelled):
        fetch(wanted, cancel=cancel, progress=progress)
    return wanted


def test_a_stop_keeps_the_part_and_the_next_run_carries_on(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = stop_partway(cdn, target)
    part = target.with_name(target.name + ".part")
    kept = part.stat().st_size
    assert 0 < kept < len(BODY) and not target.exists()
    assert json.loads(part.with_name(part.name + ".json").read_text())["checksum"] == sha(BODY)

    result = fetch(wanted)
    assert target.read_bytes() == BODY
    assert result.resumed == kept and result.written == len(BODY) - kept
    assert cdn.ranges == [("posts.csv.gz", f"bytes={kept}-")]
    assert not part.exists()


def test_a_part_of_yesterdays_file_is_not_joined_to_todays(cdn, tmp_path):
    """A site replaces an export under the same name each day. The list then gives
    another checksum, and what was fetched of the old file is dropped."""
    target = tmp_path / "posts.csv.gz"
    stop_partway(cdn, target)
    today = bytes(reversed(BODY))
    result = fetch(wanted_file(cdn, target, today))
    assert target.read_bytes() == today
    assert result.restarted and result.resumed == 0 and result.written == len(today)
    assert cdn.ranges == []  # asked for from its first byte


def test_a_part_is_held_to_the_servers_own_tag_for_the_file(cdn, tmp_path):
    """Where the list gives no checksum, the server's tag still says a file changed:
    the resumed request is answered with the whole new file."""
    target = tmp_path / "posts.csv.gz"
    cdn.etags["posts.csv.gz"] = '"v1"'
    stop_partway(cdn, target, checksum=None)
    today = bytes(reversed(BODY))
    cdn.etags["posts.csv.gz"] = '"v2"'
    result = fetch(wanted_file(cdn, target, today, checksum=None))
    assert target.read_bytes() == today and result.resumed == 0
    asked = [h for path, h in cdn.headers_seen if "Range" in h]
    assert asked and asked[-1]["If-Range"] == '"v1"'


def test_a_part_nothing_can_vouch_for_is_not_carried_on(cdn, tmp_path):
    """No checksum from the list and no tag from the server: a part could be of
    yesterday's file and nothing would show it, so the file is fetched whole."""
    target = tmp_path / "posts.csv.gz"
    wanted = stop_partway(cdn, target, checksum=None)
    result = fetch(wanted)
    assert target.read_bytes() == BODY and result.resumed == 0 and cdn.ranges == []
    # A tag a server does not compare byte for byte vouches for nothing either.
    target.unlink()
    cdn.etags["posts.csv.gz"] = 'W/"v1"'
    stop_partway(cdn, target, checksum=None)
    assert fetch(wanted).resumed == 0 and cdn.ranges == []


def test_a_server_that_takes_no_range_sends_the_file_whole(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = stop_partway(cdn, target)
    cdn.support_range = False
    result = fetch(wanted)
    assert target.read_bytes() == BODY and result.resumed == 0


def test_a_file_of_another_checksum_is_not_kept(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    with pytest.raises(FetchError, match="sha256") as caught:
        fetch(wanted_file(cdn, target, checksum="0" * 64))
    assert caught.value.changed
    assert list(tmp_path.iterdir()) == []


def test_a_file_of_another_size_is_refused_before_it_is_fetched(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    seen: list[int] = []
    with pytest.raises(FetchError, match="bytes, not") as caught:
        fetch(wanted_file(cdn, target, size=len(BODY) + 5), progress=seen.append)
    assert caught.value.changed and seen == [] and not target.exists()


def test_a_redirect_is_followed_only_to_a_host_the_file_may_be_on(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = wanted_file(cdn, target)
    cdn.add("moved.csv.gz", BODY)
    cdn.redirect["posts.csv.gz"] = "/alt/moved.csv.gz"
    fetch(wanted)
    assert target.read_bytes() == BODY

    target.unlink()
    cdn.redirect["posts.csv.gz"] = f"http://localhost:{cdn.port}/alt/moved.csv.gz"
    with pytest.raises(FetchError, match="redirected to localhost"):
        fetch(wanted)
    # Named, it is still another host reached without https.
    with pytest.raises(FetchError, match="off https"):
        fetch(wanted_file(cdn, target, hosts=frozenset({"localhost"})))
    assert cdn.requests["moved.csv.gz"] == 1 and not target.exists()


def test_a_web_page_or_a_missing_file_is_not_the_file(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = wanted_file(cdn, target)
    cdn.html.add("posts.csv.gz")
    with pytest.raises(FetchError, match="web page") as caught:
        fetch(wanted)
    assert not caught.value.changed
    cdn.html.clear()
    cdn.gone.add("posts.csv.gz")
    with pytest.raises(FetchError, match="404"):
        fetch(wanted)
    assert not target.exists()


def test_a_busy_server_is_asked_again(cdn, tmp_path):
    target = tmp_path / "posts.csv.gz"
    wanted = wanted_file(cdn, target)
    cdn.fail_times["posts.csv.gz"] = 2
    fetch(wanted)
    assert target.read_bytes() == BODY and cdn.requests["posts.csv.gz"] == 3
    target.unlink()
    cdn.fail_times["posts.csv.gz"] = 9
    with pytest.raises(FetchError, match="503"):
        fetch(wanted, max_retries=1)


# ------------------------------------------------------------- the stand-in site


def exports() -> dict[str, bytes]:
    """The fixture exports, gzipped, by table."""
    out = {}
    for kind, path in (
        ("posts", fixtures.write_posts_csv),
        ("tags", fixtures.write_tags_csv),
        ("pools", fixtures.write_pools_csv),
    ):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            out[kind] = gzip.compress(path(Path(folder) / f"{kind}.csv").read_bytes(), mtime=0)
    return out


def listed(cdn: FakeCdn, files: dict[str, bytes], date: str = "2026-12-17") -> list[dict]:
    """Serve ``files`` and return the list a site would give of them."""
    entries = []
    for table, body in files.items():
        name = f"{table}.csv.gz"
        cdn.add(name, body)
        entries.append(
            {
                "name": table,
                "file_name": name,
                "file_size": len(body),
                "checksum": sha(body),
                "updated_at": f"{date}T23:50:00.000-05:00",
                "url": cdn.alt_url(name),
            }
        )
    # A table nothing reads, which must never be asked for.
    entries.append({**entries[0], "name": "post_versions", "url": cdn.alt_url("huge.csv.gz")})
    return entries


@pytest.fixture
def listbooru(server):
    """A registered site with an export list and an API, both at the stand-ins."""
    site = local_site(E621, server.base).replace(name="listbooru", title="Listbooru")
    register_site(site, replace=True)
    yield site
    SITES.discard("listbooru")


def test_the_export_files_are_downloaded_under_dated_names(server, cdn, listbooru, tmp_path):
    files = exports()
    server.answer_next.append(listed(cdn, files))
    reporter = CollectingReporter()
    root = tmp_path / "ws"
    done = download_exports(root, "listbooru", reporter=reporter)
    assert sorted(p.name for p in root.iterdir()) == [
        "pools-2026-12-17.csv.gz",
        "posts-2026-12-17.csv.gz",
        "tags-2026-12-17.csv.gz",
    ]
    assert (root / "posts-2026-12-17.csv.gz").read_bytes() == files["posts"]
    assert done.bytes == sum(map(len, files.values())) and len(done.fetched) == 3
    assert "huge.csv.gz" not in cdn.requests
    assert "downloaded 3 export files" in done.describe()
    # Progress is in bytes of the whole download, and reaches its end.
    progress = reporter.of_type(Progress)
    assert progress[-1].done == progress[-1].total == done.bytes
    # The files are asked for as the list was: named, and with no key.
    for _, headers in cdn.headers_seen:
        assert headers["User-Agent"].startswith("boorulab/")
        assert "Authorization" not in headers and headers["Accept-Encoding"] == "identity"

    # Asked again with nothing newer: the list, and no file.
    server.answer_next.append(listed(cdn, files))
    before = sum(cdn.requests.values())
    again = download_exports(root, "listbooru")
    assert again.fetched == () and sum(cdn.requests.values()) == before
    assert "nothing to download" in again.describe()


def test_a_file_already_in_a_folder_the_build_reads_is_not_fetched(
    server, cdn, listbooru, tmp_path
):
    files = exports()
    (tmp_path / "samples").mkdir()
    (tmp_path / "samples" / "posts-2026-12-17.csv.gz").write_bytes(files["posts"])
    (tmp_path / "samples" / "tags-2026-10-16.csv.gz").write_bytes(b"older")
    server.answer_next.append(listed(cdn, files))
    done = download_exports(tmp_path, "listbooru", tables=["posts", "tags"])
    # The posts are here; the tags go beside the tags export there already is.
    assert [p.relative_to(tmp_path).as_posix() for p in done.fetched] == [
        "samples/tags-2026-12-17.csv.gz"
    ]
    assert "posts.csv.gz" not in cdn.requests


def test_a_download_stopped_and_run_again_carries_on(server, cdn, listbooru, tmp_path):
    files = {"posts": BODY}
    server.answer_next.append(listed(cdn, files))
    cancel = Cancellation()

    class StopPartway(CollectingReporter):
        def emit(self, event) -> None:
            super().emit(event)
            if isinstance(event, Progress) and event.done >= 200_000:
                cancel.cancel()

    with pytest.raises(Cancelled):
        download_exports(tmp_path, "listbooru", reporter=StopPartway(), cancel=cancel)
    assert (tmp_path / "posts-2026-12-17.csv.gz.part").is_file()
    assert not (tmp_path / LOCK_NAME).exists()

    server.answer_next.append(listed(cdn, files))
    done = download_exports(tmp_path, "listbooru")
    assert done.carried_on == ("posts",) and done.started_over == ()
    assert (tmp_path / "posts-2026-12-17.csv.gz").read_bytes() == BODY
    assert "carried on" in done.describe()


def test_a_file_the_site_replaced_since_the_earlier_try_starts_over(
    server, cdn, listbooru, tmp_path
):
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    cancel = Cancellation()

    class StopPartway(CollectingReporter):
        def emit(self, event) -> None:
            if isinstance(event, Progress) and event.done >= 200_000:
                cancel.cancel()

    with pytest.raises(Cancelled):
        download_exports(tmp_path, "listbooru", reporter=StopPartway(), cancel=cancel)
    # The same day, the same name, another file.
    again = bytes(reversed(BODY))
    server.answer_next.append(listed(cdn, {"posts": again}))
    done = download_exports(tmp_path, "listbooru")
    assert done.started_over == ("posts",) and done.carried_on == ()
    assert (tmp_path / "posts-2026-12-17.csv.gz").read_bytes() == again
    assert "replaced the file" in done.describe()


def test_a_file_that_is_not_the_one_listed_is_said_so(server, cdn, listbooru, tmp_path):
    entries = listed(cdn, {"posts": BODY})
    entries[0]["checksum"] = "0" * 64
    server.answer_next.append(entries)
    with pytest.raises(ApiError, match="not the file its list describes.*run this again"):
        download_exports(tmp_path, "listbooru")
    assert [p.name for p in tmp_path.iterdir() if p.name != "config"] == []


def test_nothing_is_fetched_when_the_disk_cannot_hold_it(
    server, cdn, listbooru, tmp_path, monkeypatch
):
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    monkeypatch.setattr(site_exports, "free_space", lambda path: 1000)
    with pytest.raises(NotEnoughSpaceError) as caught:
        download_exports(tmp_path / "ws", "listbooru", build=True)
    assert caught.value.free == 1000 and caught.value.needed > len(BODY) * 5
    assert cdn.requests == {} and not (tmp_path / "ws").exists()


def test_a_refused_or_missing_table_stops_the_download(server, cdn, listbooru, tmp_path):
    entries = listed(cdn, {"posts": BODY, "tags": BODY})
    entries[1]["url"] = "https://elsewhere.example/tags.csv.gz"
    server.answer_next.append(entries)
    with pytest.raises(ApiError, match="tags file in a way that is refused.*elsewhere.example"):
        download_exports(tmp_path, "listbooru")
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    with pytest.raises(ApiError, match="no file for pools"):
        download_exports(tmp_path, "listbooru", tables=["posts", "pools"])
    assert cdn.requests == {}
    # Not asked for by name, a table the site does not list is only noted.
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    done = download_exports(tmp_path, "listbooru")
    assert "tags" in done.plan.missing and "not in Listbooru's list: tags, " in done.describe()


def test_one_download_at_a_time_in_a_workspace(server, cdn, listbooru, tmp_path):
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    with _Lock(tmp_path):
        with pytest.raises(StateError, match="already being downloaded"):
            download_exports(tmp_path, "listbooru")
    assert cdn.requests == {} and not (tmp_path / LOCK_NAME).exists()
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    assert len(download_exports(tmp_path, "listbooru").fetched) == 1


def test_older_export_files_are_counted_and_removed_only_when_asked(
    server, cdn, listbooru, tmp_path
):
    (tmp_path / "posts-2026-10-16.csv.gz").write_bytes(b"x" * 50)
    (tmp_path / "posts.csv.gz").write_bytes(b"y" * 70)  # downloaded by hand, another day
    (tmp_path / "tags-2026-10-16.csv.gz").write_bytes(b"z")  # a table not asked for
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    done = download_exports(tmp_path, "listbooru", tables=["posts"])
    assert {p.name for p in done.older} == {"posts-2026-10-16.csv.gz", "posts.csv.gz"}
    assert done.older_bytes == 120 and not done.removed
    assert "--remove-older deletes them" in done.describe()
    assert (tmp_path / "posts.csv.gz").exists()

    server.answer_next.append(listed(cdn, {"posts": BODY}))
    done = download_exports(tmp_path, "listbooru", tables=["posts"], remove_older=True)
    assert done.removed and "removed 2 older export files" in done.describe()
    assert sorted(p.name for p in tmp_path.glob("*.csv.gz")) == [
        "posts-2026-12-17.csv.gz",
        "tags-2026-10-16.csv.gz",
    ]


def test_an_older_file_that_cannot_be_deleted_is_left_and_the_update_goes_on(
    server, cdn, listbooru, tmp_path, monkeypatch
):
    """Windows refuses to delete a file a program has open, or one marked read-only."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru")
    held = root / "posts-2026-10-16.csv.gz"
    unlink = Path.unlink

    def refused(path, *args, **kwargs):
        if path == held:
            raise PermissionError(13, "in use")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refused)
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    report = update_database(root, posts=False, remove_older=True)
    assert db_status(root).as_of == "2026-12-17" and "posts" in report.rebuilt
    done = report.download
    assert done.left == (held,) and done.removed and held.exists()
    assert not (root / "tags-2026-10-16.csv.gz").exists()
    assert done.as_dict()["left"] == [str(held)]
    said = done.describe()
    assert "removed 2 older export files of these tables" in said
    assert "1 older export file could not be deleted" in said and said.count(str(held)) == 1
    # None could be: then none is said to be removed.
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    done = update_database(root, posts=False, remove_older=True).download
    assert not done.removed and "removed" not in done.describe()
    # And once it can be, the same command deletes it.
    monkeypatch.undo()
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    assert not update_database(root, posts=False, remove_older=True).download.left
    assert not held.exists()


def test_what_could_not_be_deleted_is_counted_once_and_said_right(
    server, cdn, listbooru, tmp_path, monkeypatch
):
    """A file of two names takes its room once, deleted or not."""
    (tmp_path / "exports").mkdir()
    held = tmp_path / "posts-2026-10-16.csv.gz"
    held.write_bytes(b"x" * 5000)
    os.link(held, tmp_path / "exports" / held.name)
    (tmp_path / "posts-2026-10-15.csv.gz").write_bytes(b"y" * 10)
    unlink = Path.unlink

    def refused(path, *args, **kwargs):
        if path.name == held.name:
            raise PermissionError(13, "read-only")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refused)
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    done = download_exports(tmp_path, "listbooru", tables=["posts"], remove_older=True)
    assert (done.older_bytes, done.left_bytes, len(done.left)) == (5010, 5000, 2)
    assert "removed 1 older export file of these tables, 10 bytes" in done.describe()
    assert "may have them open, or they may be read-only" in done.describe()


def test_a_download_stopped_at_its_very_end_deletes_nothing(
    server, cdn, listbooru, tmp_path, monkeypatch
):
    older = tmp_path / "posts-2026-10-16.csv.gz"
    older.write_bytes(b"x")
    cancel = Cancellation()
    fetched = single.fetch_file

    async def stopped_as_it_ends(*args, **kwargs):
        result = await fetched(*args, **kwargs)
        cancel.cancel()
        return result

    monkeypatch.setattr(single, "fetch_file", stopped_as_it_ends)
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    with pytest.raises(Cancelled):
        download_exports(tmp_path, "listbooru", tables=["posts"], remove_older=True, cancel=cancel)
    assert older.exists() and (tmp_path / "posts-2026-12-17.csv.gz").read_bytes() == BODY


def test_only_files_named_as_exports_are_ever_removed(server, cdn, listbooru, tmp_path):
    """A build takes any 'posts-….csv' for an export. Deleting is held to the names a
    site's files are downloaded under, as any other may be someone's own."""
    exported = ["posts-2026-10-16.csv.gz", "posts-2026-10-15.csv", "posts.csv.gz"]
    own = [
        "posts-my notes.csv",
        "posts.csv",
        "posts-2026-10-16-favourites.csv",
        "posts-2026-10-16 (1).csv.gz",
        "posts-old.csv.gz",
        "posts_notes.csv.gz",
        "posts-2026-10-16.csv.bak",
    ]
    for folder in (tmp_path, tmp_path / "exports"):
        folder.mkdir(exist_ok=True)
        for name in exported + own:
            (folder / name).write_bytes(b"x")
    server.answer_next.append(listed(cdn, {"posts": BODY}))
    kept = download_exports(tmp_path, "listbooru", tables=["posts"])
    assert {p.name for p in kept.older} == set(exported) and len(kept.older) == 6
    assert all(f"  {path}" in kept.describe() for path in kept.older)

    server.answer_next.append(listed(cdn, {"posts": BODY}))
    done = download_exports(tmp_path, "listbooru", tables=["posts"], remove_older=True)
    assert set(done.older) == set(kept.older) and done.removed
    assert {p.name for p in (tmp_path / "exports").iterdir()} == set(own)
    left = {p.name for p in tmp_path.iterdir() if p.is_file()}
    assert left == {*own, "posts-2026-12-17.csv.gz"}


# ------------------------------------------------------- download, build, top up


def test_a_database_is_downloaded_built_and_topped_up(server, cdn, listbooru, tmp_path):
    server.answer_next.append(listed(cdn, exports()))
    root = tmp_path / "ws"
    report = download_database(root, "listbooru", topup=True)
    status = db_status(root)
    assert status.ready and status.site == "listbooru" and not status.stale
    assert set(report.rebuilt) >= {"tags", "posts", "pools"}
    # The stand-in's API has posts newer than the exports' newest: all are added.
    assert report.added == len(server.posts) and not report.posts_error
    text = report.describe()
    assert (
        "downloaded 3 export files" in text
        and "tags and details of 30 newer posts, as they are now" in text
    )
    assert text.splitlines()[-1].startswith("A database holds each post's tags and details")
    assert BuildReport.load(DbPaths.of(root).meta).notes["appended"]


def test_topping_up_needs_a_build(tmp_path):
    with pytest.raises(ConfigError, match="topup needs build"):
        download_database(tmp_path, "e621", build=False, topup=True)


def test_a_top_up_that_fails_leaves_the_built_database(
    server, cdn, listbooru, tmp_path, monkeypatch
):
    import boorulab.api.account as account

    def refuse(*args, **kwargs):
        raise ApiError("the site is down", site="listbooru", status=503)

    monkeypatch.setattr(account, "topup", refuse)
    server.answer_next.append(listed(cdn, exports()))
    report = download_database(tmp_path, "listbooru", topup=True)
    assert db_status(tmp_path).ready
    assert report.posts_error == "the site is down" and report.added == 0
    assert "NOT added (the site is down)" in report.describe()


# --------------------------------------------------------------------- an update


def built_from_exports(root: Path, site: str) -> None:
    for kind, body in exports().items():
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{kind}-2026-10-16.csv.gz").write_bytes(body)
    build_database(root, site=site)


def test_what_an_update_does_follows_what_the_site_offers(server, listbooru, tmp_path):
    """By the site's profile and how the database was made, never by its name."""
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export
    from boorulab import Query

    both = tmp_path / "both"
    built_from_exports(both, "listbooru")
    assert update_way(both).steps == ("exports", "posts")
    assert update_way(both, posts=False).steps == ("exports",)
    assert update_way(both, exports=False).steps == ("posts",)

    api_only = listbooru.replace(name="apibooru", title="Apibooru", export_list=None)
    by_hand = api_only.replace(name="handbooru", title="Handbooru", api=None)
    register_site(api_only, replace=True)
    register_site(by_hand, replace=True)
    try:
        built_from_exports(tmp_path / "api", "apibooru")
        assert update_way(tmp_path / "api").steps == ("posts",)
        nothing = update_way(tmp_path / "api", posts=False)
        assert nothing.steps == () and "nothing to update" in nothing.why_not

        built_from_exports(tmp_path / "hand", "handbooru")
        neither = update_way(tmp_path / "hand")
        assert neither.steps == ()
        assert "lists no export files and has no API" in neither.why_not
        with pytest.raises(ConfigError, match="by hand"):
            update_database(tmp_path / "hand")

        api_fetch(listbooru, tmp_path / "exp", query=Query(require="sky"))
        build_from_export(tmp_path / "fetched", tmp_path / "exp")
        way = update_way(tmp_path / "fetched")
        assert way.steps == ("sync",) and way.source
        assert "only the API" in update_way(tmp_path / "fetched", posts=False).why_not
    finally:
        SITES.discard("apibooru")
        SITES.discard("handbooru")

    with pytest.raises(ConfigError, match="no database under"):
        update_way(tmp_path / "empty")


def test_a_database_built_from_an_export_that_is_gone_has_no_way(server, listbooru, tmp_path):
    import shutil

    from boorulab import Query
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export

    api_fetch(listbooru, tmp_path / "exp", query=Query(require="sky"))
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    manifest = next((tmp_path / "exp").glob("manifest*.json"))
    kept = manifest.read_text(encoding="utf-8")
    manifest.write_text(kept.replace('"kind": "api"', '"kind": "database"'), encoding="utf-8")
    way = update_way(tmp_path / "ws")
    assert way.steps == () and "another database's export" in way.why_not
    shutil.rmtree(tmp_path / "exp")
    assert "can no longer be read" in update_way(tmp_path / "ws").why_not


def test_a_fetched_database_that_was_moved_is_updated_from_its_own_export(
    server, listbooru, tmp_path
):
    """The build records the export's whole path, which a moved or copied workspace no
    longer has: the export of that name in the workspace's own ``exports`` is the one."""
    import shutil

    from boorulab import Query
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export
    from boorulab.db.resolve import db_status

    from .fake_api import make_posts

    old, new = tmp_path / "ws", tmp_path / "elsewhere" / "moved"
    api_fetch(listbooru, old / "exports" / "listbooru-api", query=Query(require="sky"))
    build_from_export(old, old / "exports" / "listbooru-api")
    new.parent.mkdir()
    shutil.move(old, new)
    own = new / "exports" / "listbooru-api"

    assert db_status(new).source == str(own)
    way = update_way(new)
    assert way.steps == ("sync",) and way.source == str(own)
    server.posts.extend(make_posts(6, start_id=2000))
    report = update_database(new)
    assert report.added == 2
    assert not old.exists()  # nothing was written where the workspace used to be

    # An export of another name, or none, is not taken for it.
    shutil.move(own, new / "exports" / "another")
    assert "can no longer be read" in update_way(new).why_not


def test_a_copy_of_a_fetched_database_is_updated_from_its_own_export(server, listbooru, tmp_path):
    """The first one still stands where the copy's build recorded it: the copy has the
    same export in its own ``exports``, and that is the one an update of the copy reads
    and writes."""
    import shutil

    from boorulab import Query
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export
    from boorulab.db.resolve import db_status
    from boorulab.exchange import read_manifest

    from .fake_api import make_posts

    first, copy = tmp_path / "first", tmp_path / "copy"
    api_fetch(listbooru, first / "exports" / "listbooru-api", query=Query(require="sky"))
    build_from_export(first, first / "exports" / "listbooru-api")
    shutil.copytree(first, copy)
    own = copy / "exports" / "listbooru-api"
    before = read_manifest(first / "exports" / "listbooru-api").rows()

    assert db_status(first).source == str(first / "exports" / "listbooru-api")
    assert db_status(copy).source == str(own)
    server.posts.extend(make_posts(6, start_id=2000))
    assert update_database(copy).added == 2
    assert read_manifest(own).rows() == before + 2
    assert read_manifest(first / "exports" / "listbooru-api").rows() == before  # untouched
    assert db_status(copy).source == str(own)

    # An export of another search under the same name is not the copy's: the recorded one stays.
    other = tmp_path / "other"
    api_fetch(listbooru, other / "exports" / "listbooru-api", query=Query(require="sea"))
    build_from_export(other, first / "exports" / "listbooru-api")
    assert db_status(other).source == str(first / "exports" / "listbooru-api")


def test_a_workspace_with_no_exports_is_told_the_command(server, listbooru, tmp_path):
    """Only where the site lists its exports; elsewhere the words stay 'by hand'."""
    from boorulab.errors import DbNotFoundError

    with pytest.raises(DbNotFoundError, match="db download --root .* --build' downloads Listb"):
        build_database(tmp_path / "ws", site="listbooru")
    by_hand = listbooru.replace(name="handbooru", export_list=None)
    register_site(by_hand, replace=True)
    try:
        with pytest.raises(DbNotFoundError) as caught:
            build_database(tmp_path / "ws", site="handbooru")
        assert "db download" not in str(caught.value) and "by hand" in str(caught.value)
    finally:
        SITES.discard("handbooru")
    # The status of an empty workspace reads as the default site, which lists them.
    assert any("db download --root" in line for line in db_status(tmp_path / "ws").lines())
    built_from_exports(tmp_path / "built", "listbooru")
    assert not any("db download" in line for line in db_status(tmp_path / "built").lines())


def test_an_update_gets_newer_exports_rebuilds_and_adds_the_posts_since(
    server, cdn, listbooru, tmp_path
):
    root = tmp_path / "ws"
    built_from_exports(root, "listbooru")
    newer = exports()
    newer["tags"] = gzip.compress(gzip.decompress(newer["tags"]) + b"", mtime=5)  # written again
    server.answer_next.append(listed(cdn, newer, date="2026-12-17"))
    report = update_database(root)
    assert len(report.download.fetched) == 3
    assert set(report.rebuilt) >= {"tags", "posts"}
    assert report.added == len(server.posts)
    assert not db_status(root).stale

    # Again, with nothing newer on the site: no file, no rebuild, no new posts.
    server.answer_next.append(listed(cdn, newer, date="2026-12-17"))
    before = sum(cdn.requests.values())
    again = update_database(root)
    assert again.download.fetched == () and sum(cdn.requests.values()) == before
    assert again.rebuilt == () and again.added == 0
    text = again.describe()
    assert "nothing to download" in text and "nothing to rebuild" in text
    assert "no posts newer" in text


def test_a_rebuild_of_the_posts_forgets_what_was_added_to_the_old_ones(
    server, cdn, listbooru, tmp_path
):
    """The posts a top-up added go with the table they were added to."""
    root = tmp_path / "ws"
    built_from_exports(root, "listbooru")
    update_database(root, exports=False)
    meta = DbPaths.of(root).meta
    assert BuildReport.load(meta).notes["appended"]
    build_database(root, site="listbooru", force=("posts",))
    assert "appended" not in BuildReport.load(meta).notes


def test_an_update_of_a_fetched_database_asks_the_api(server, listbooru, tmp_path):
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export
    from boorulab import Query
    from .fake_api import make_posts

    api_fetch(listbooru, tmp_path / "exp", query=Query(require="sky"))
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    server.posts.extend(make_posts(6, start_id=2000))
    report = update_database(tmp_path / "ws")
    assert report.way.steps == ("sync",) and report.download is None
    assert report.added == 2 == report.fetch.posts


def _ids(root: Path) -> list[int]:
    import polars as pl

    return sorted(pl.read_parquet(DbPaths.of(root).posts_glob, columns=["id"])["id"].to_list())


def test_an_update_stopped_at_the_request_limit_leaves_no_gap(server, listbooru, tmp_path):
    """An update walks upward from the newest post held. One that stops at the request
    limit has the posts just above that one, says the site has more, and the next
    carries on from where it stopped: nothing between is passed over."""
    from boorulab import Query
    from boorulab.api import fetch as api_fetch
    from boorulab.db.from_export import build_from_export

    from .fake_api import make_posts

    api_fetch(listbooru, tmp_path / "exp", query=Query(require="sky"))
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    before = _ids(tmp_path / "ws")
    server.posts.extend(make_posts(1800, start_id=5000))  # 600 of them have sky
    wanted = sorted(p["id"] for p in server.posts if "sky" in p["tags"])
    assert len(wanted) == len(before) + 600

    first = update_database(tmp_path / "ws", max_requests=1)
    assert first.more and first.added == 320
    assert "update again for the rest" in first.describe()
    assert _ids(tmp_path / "ws") == wanted[: len(before) + 320]

    second = update_database(tmp_path / "ws")
    assert not second.more and second.added == 280
    assert _ids(tmp_path / "ws") == wanted


def test_a_top_up_stopped_at_the_request_limit_leaves_no_gap(server, cdn, listbooru, tmp_path):
    """The same for a database built from a site's export files."""
    from .fake_api import make_posts

    server.answer_next.append(listed(cdn, exports()))
    root = tmp_path / "ws"
    download_database(root, "listbooru", topup=True)
    before = _ids(root)
    server.posts.extend(make_posts(700, start_id=5000))

    first = update_database(root, exports=False, max_requests=1)
    assert first.more and first.added == 320
    assert _ids(root) == [*before, *range(5000, 5320)]

    second = update_database(root, exports=False)
    assert not second.more and second.added == 380
    assert _ids(root) == [*before, *range(5000, 5700)]


def test_an_update_builds_what_an_earlier_one_fetched_and_did_not_build(
    server, listbooru, tmp_path
):
    """An update of a fetched database fetches into its export, then rebuilds. Stopped
    between the two, the export is ahead of the database, and the site has nothing
    newer to give the next update: it rebuilds all the same."""
    from boorulab import Query
    from boorulab.api import fetch as api_fetch
    from boorulab.api import sync
    from boorulab.db.from_export import build_from_export

    from .fake_api import make_posts

    api_fetch(listbooru, tmp_path / "exp", query=Query(require="sky"))
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    held = len(_ids(tmp_path / "ws"))
    server.posts.extend(make_posts(12, start_id=5000))
    assert sync(tmp_path / "exp").posts == 4  # fetched, and the rebuild never ran

    report = update_database(tmp_path / "ws")
    assert report.fetch.posts == 0 and report.added == 4
    assert len(_ids(tmp_path / "ws")) == held + 4
    # With the two level, a further update has nothing to do and rebuilds nothing.
    again = update_database(tmp_path / "ws")
    assert again.added == 0 and len(_ids(tmp_path / "ws")) == held + 4


def test_an_update_of_a_site_paged_its_own_way_promises_no_gapless_stop(tmp_path):
    """Read upward, a stop at the limit has passed nothing over. A site that lists posts
    in an order of its own is read in that order, and a stop there may have."""
    from boorulab.api.fetch import FetchReport
    from boorulab.api.update import UpdateReport, UpdateWay

    way = UpdateWay(root=tmp_path, site="own", title="Own", source="", steps=("posts",))

    def stopped(order: str) -> UpdateReport:
        fetch = FetchReport("own", str(tmp_path), "", stopped="max requests", pages=3, order=order)
        return UpdateReport(way=way, fetch=fetch, added=30)

    upward = stopped("oldest")
    assert upward.more and not upward.passed_over
    assert "nothing between was passed over" in upward.describe()
    own = stopped("newest")
    assert own.more and own.passed_over and own.as_dict()["passed_over"] is True
    text = own.describe()
    assert "may have been passed over" in text and "nothing between" not in text
    # Said of any site not read oldest first, one paged by a term alone included.
    assert "order of its own" not in text and "can't list its posts oldest first" in text
    done = UpdateReport(way=way, fetch=FetchReport("own", str(tmp_path), "", stopped="end"))
    assert not done.more and not done.passed_over


def _a_later_days(files: dict[str, bytes]) -> dict[str, bytes]:
    """The same tables in other bytes, as a later day's files are."""
    return {table: gzip.compress(gzip.decompress(body), mtime=5) for table, body in files.items()}


def test_an_update_builds_from_the_files_it_says_are_here(server, cdn, listbooru, tmp_path):
    """The newest files were put in ``exports/`` by hand, with older ones in the
    workspace's folder, which is the one the build reads: the update called them here,
    downloaded nothing, and said the database was of them while it was of the older."""
    from boorulab.db.resolve import db_status

    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru")
    newer = _a_later_days(exports())
    (root / "exports").mkdir(exist_ok=True)
    for table, body in newer.items():
        (root / "exports" / f"{table}-2026-12-17.csv.gz").write_bytes(body)
    server.answer_next.append(listed(cdn, newer, date="2026-12-17"))
    report = update_database(root, posts=False)
    assert "posts" in report.rebuilt and db_status(root).as_of == "2026-12-17"
    assert (root / "posts-2026-12-17.csv.gz").read_bytes() == newer["posts"]
    # Beside the older ones, where the build reads, the same files are here.
    server.answer_next.append(listed(cdn, newer, date="2026-12-17"))
    again = update_database(root, posts=False)
    assert not again.download.fetched and not again.rebuilt


def test_an_update_of_the_exports_alone_says_what_the_rebuild_left_out(
    server, cdn, listbooru, tmp_path
):
    """A rebuild from export files replaces the posts added through the API. With the
    posts since not asked for again, those the new files lack are gone, and it says so."""
    from .fake_api import make_posts

    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    server.posts = make_posts(30, start_id=5000)
    download_database(root, "listbooru", topup=True)
    held = _ids(root)
    assert len(held) == 41 and held[-1] == 5029

    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    alone = update_database(root, posts=False)
    left = _ids(root)
    assert len(left) == 11 and alone.dropped_above == left[-1]
    assert alone.as_dict()["dropped_above"] == left[-1]
    assert "are no longer in the database" in alone.describe()

    # A whole update asks for the posts since again, and has nothing to say of it.
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-18"))
    whole = update_database(root)
    assert _ids(root) == held and whole.dropped_above is None
    assert "no longer in the database" not in whole.describe()


def test_an_update_downloads_the_tables_the_workspace_has(server, cdn, listbooru, tmp_path):
    """Built without the pools, a database is not given them by an update."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru", tables=["posts", "tags"])
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    report = update_database(root, posts=False)
    assert sorted(p.name for p in report.download.fetched) == [
        "posts-2026-12-17.csv.gz",
        "tags-2026-12-17.csv.gz",
    ]
    assert not list(root.glob("pools*")) and "pools" not in report.download.describe()


def test_an_update_keeps_a_table_whose_export_file_was_deleted(server, cdn, listbooru, tmp_path):
    """The export files may be deleted once the database is built. Its pools are still
    a table of it, and an update that went by the files alone left them as they were."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru")
    assert db_status(root).built["pools.parquet"]["exists"]
    for path in root.glob("*.csv.gz"):
        path.unlink()
    assert site_exports.tables_held(root, "listbooru") == ["posts", "tags", "pools"]
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    report = update_database(root, posts=False)
    assert sorted(p.name for p in report.download.fetched) == [
        "pools-2026-12-17.csv.gz",
        "posts-2026-12-17.csv.gz",
        "tags-2026-12-17.csv.gz",
    ]
    assert set(report.rebuilt) == {"posts", "tags", "pools"}


def test_the_dry_run_of_an_update_plans_what_the_update_does(
    server, cdn, listbooru, tmp_path, capsys
):
    from boorulab.__main__ import main

    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru", tables=["posts", "tags"])
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    capsys.readouterr()
    assert main(["db", "update", "--root", str(root), "--exports-only", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "posts-2026-12-17.csv.gz" in out and "pools" not in out
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    args = ["db", "update", "--root", str(root), "--exports-only", "--dry-run", "--json"]
    assert main(args) == 0
    planned = json.loads(capsys.readouterr().out)["exports"]["files"]
    assert sorted(f["table"] for f in planned) == ["posts", "tags"]


def test_a_listed_file_the_build_would_pass_over_is_not_here(server, cdn, listbooru, tmp_path):
    """Beside a file with no date in its name, the build reads whichever was written
    last. The newest dated file is there, an undated one was saved after it: the build
    reads the undated, so the dated one is not what the database would be of."""
    root = tmp_path / "ws"
    newest = exports()
    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    download_database(root, "listbooru")
    undated = root / "posts.csv.gz"
    # Of another size than the listed file: of the same size it would be taken for it.
    undated.write_bytes(gzip.compress(gzip.decompress(newest["posts"]), 1, mtime=9))
    assert undated.stat().st_size != len(newest["posts"])
    written = (root / "posts-2026-12-17.csv.gz").stat().st_mtime
    os.utime(root / "posts-2026-12-17.csv.gz", (written - 200, written - 200))
    os.utime(undated, (written - 100, written - 100))
    assert db_status(root).stale == ["posts"]

    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    report = update_database(root, posts=False)
    assert [p.name for p in report.download.fetched] == ["posts-2026-12-17.csv.gz"]
    assert db_status(root).as_of == "2026-12-17" and not db_status(root).stale
    # Downloaded again, it is the one written last, and the next update has nothing to do.
    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    again = update_database(root, posts=False)
    assert not again.download.fetched and not again.rebuilt


def test_a_listed_file_passed_over_for_an_older_dated_one_is_not_here(
    server, cdn, listbooru, tmp_path
):
    """With a file of no date in the folder the build goes by when each was written,
    dated ones included. An older dated export copied back in is then the one it reads,
    and the newest, though there, is not what the database would be of."""
    root = tmp_path / "ws"
    newest = exports()
    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    download_database(root, "listbooru")
    now = (root / "posts-2026-12-17.csv.gz").stat().st_mtime
    body = gzip.decompress(newest["posts"])
    for name, level, age in (
        ("posts-2026-12-17.csv.gz", None, 300),
        ("posts.csv.gz", 1, 200),  # of another size than the listed file
        ("posts-2026-10-16.csv.gz", 2, 100),  # the older one, written last
    ):
        if level is not None:
            (root / name).write_bytes(gzip.compress(body, level, mtime=level))
        os.utime(root / name, (now - age, now - age))
    assert site_exports.find_export(root, "posts").path.name == "posts-2026-10-16.csv.gz"

    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    report = update_database(root, posts=False)
    assert [p.name for p in report.download.fetched] == ["posts-2026-12-17.csv.gz"]
    assert db_status(root).as_of == "2026-12-17" and not db_status(root).stale
    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    again = update_database(root, posts=False)
    assert not again.download.fetched and not again.rebuilt


def _linked_folder(link: Path, real: Path, *, make: bool = True) -> None:
    """Make ``link`` a folder that is ``real`` elsewhere: a junction on Windows, which
    needs no rights, and a symbolic link anywhere else."""
    if make:
        real.mkdir(parents=True)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(real), str(link))
    else:
        os.symlink(real, link, target_is_directory=True)


def test_an_undated_file_is_seen_in_a_linked_exports_folder(server, cdn, listbooru, tmp_path):
    """The folder the exports are in may be a link to another drive. The undated file
    was looked for by the folder's real path and compared with the linked one, so it
    was never seen, and a listed file the build passes over for it was called here."""
    root = tmp_path / "ws"
    root.mkdir()
    _linked_folder(root / "exports", tmp_path / "elsewhere")
    newest = exports()
    for table, body in newest.items():
        (root / "exports" / f"{table}-2026-12-17.csv.gz").write_bytes(body)
    undated = root / "exports" / "posts.csv.gz"
    # Of another size than the listed file, and written after it.
    undated.write_bytes(gzip.compress(gzip.decompress(newest["posts"]), 1, mtime=9))
    now = undated.stat().st_mtime
    os.utime(root / "exports" / "posts-2026-12-17.csv.gz", (now - 200, now - 200))
    os.utime(undated, (now - 100, now - 100))
    assert site_exports.find_export(root, "posts").path == undated

    server.answer_next.append(listed(cdn, newest, date="2026-12-17"))
    report = download_database(root, "listbooru")
    assert [p.name for p in report.download.fetched] == ["posts-2026-12-17.csv.gz"]
    assert report.download.fetched[0].parent == root / "exports"
    assert db_status(root).as_of == "2026-12-17"


def _link_to_a_file(link: Path, original: Path) -> None:
    """Make ``link`` a symbolic link to ``original``, or skip where the system refuses
    one (Windows without the right to make them)."""
    try:
        os.symlink(original, link)
    except OSError:
        pytest.skip("this system does not let the test make a symbolic link")


def test_removing_older_exports_removes_a_link_and_not_what_it_points_to(
    server, cdn, listbooru, tmp_path
):
    """An export file in the workspace may be a link to a file kept elsewhere. Removing
    the older files followed it: the original was deleted, the link left pointing at
    nothing, and that update and the next ended in FileNotFoundError."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru")
    original = tmp_path / "kept" / "posts-2026-10-16.csv.gz"
    original.parent.mkdir()
    link = root / "posts-2026-10-16.csv.gz"
    link.replace(original)
    _link_to_a_file(link, original)
    body = original.read_bytes()

    later = _a_later_days(exports())
    server.answer_next.append(listed(cdn, later, date="2026-12-17"))
    report = update_database(root, posts=False, remove_older=True)
    assert original.read_bytes() == body, "the file kept elsewhere is not BooruLab's to delete"
    assert not link.is_symlink() and not link.exists()
    assert link in report.download.older and report.download.removed
    assert db_status(root).as_of == "2026-12-17"
    assert sorted(p.name for p in root.glob("*.csv.gz")) == [
        "pools-2026-12-17.csv.gz",
        "posts-2026-12-17.csv.gz",
        "tags-2026-12-17.csv.gz",
    ]
    server.answer_next.append(listed(cdn, later, date="2026-12-17"))
    assert not update_database(root, posts=False, remove_older=True).download.fetched


def test_a_link_to_nothing_is_no_export_file(server, cdn, listbooru, tmp_path):
    """A link whose file is gone is passed over, by the build and by an update."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date="2026-10-16"))
    download_database(root, "listbooru")
    _link_to_a_file(root / "posts-2026-11-30.csv.gz", tmp_path / "gone.csv.gz")
    assert site_exports.find_export(root, "posts").path.name == "posts-2026-10-16.csv.gz"
    assert db_status(root).ready and not db_status(root).stale
    server.answer_next.append(listed(cdn, _a_later_days(exports()), date="2026-12-17"))
    report = update_database(root, posts=False, remove_older=True)
    assert db_status(root).as_of == "2026-12-17" and report.download.removed


# ------------------------------------------------- every layout of the export folders
#
# An update has to hold in whatever way a workspace keeps its export files: in which
# folder, dated or not, real or linked. Each layout below came from a fault found in one
# of them; they are run together so that the next change is tried on all of them.

_OLD, _NEW = "2026-10-16", "2026-12-17"


def _written(path: Path, body: bytes | None, ago: float) -> None:
    """Write ``body`` to ``path`` (None leaves it as it is), last written ``ago`` seconds
    ago: where a name has no date, the build goes by when each file was written."""
    import time

    if body is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    os.utime(path, (time.time() - ago, time.time() - ago))


def _other_bytes(body: bytes, level: int) -> bytes:
    """The same table in a file of another size, as another day's file is."""
    out = gzip.compress(gzip.decompress(body), level, mtime=level)
    assert len(out) != len(body)
    return out


def _moved(root: Path, folder: Path) -> None:
    for path in root.glob("*.csv.gz"):
        path.replace(folder / path.name)


def _second_name(path: Path, original: Path) -> None:
    """Give the file ``original`` a second name of its own (a hard link)."""
    os.link(original, path)


def _entries(root: Path) -> dict[tuple[Path, str], tuple[object, int]]:
    """Every export file in the workspace's folders, once however many of them lead to
    its folder: which file it is, and the bytes it takes there (a link takes none)."""
    return {
        (path.parent.resolve(), path.name): (
            file_key(path),
            0 if path.is_symlink() else path.stat().st_size,
        )
        for table in exports()
        for path in site_exports.export_files(root, table)
    }


def _layout_plain(root: Path, tmp: Path, new: dict[str, bytes]) -> dict[Path, bytes]:
    return {}


def _layout_in_exports(root, tmp, new):
    (root / "exports").mkdir()
    _moved(root, root / "exports")
    return {}


def _layout_exports_linked_elsewhere(root, tmp, new):
    _linked_folder(root / "exports", tmp / "elsewhere")
    _moved(root, root / "exports")
    return {}


def _layout_exports_linked_to_samples(root, tmp, new):
    """Two of the folders the build reads are one place."""
    (root / "samples").mkdir()
    _moved(root, root / "samples")
    _linked_folder(root / "exports", root / "samples", make=False)
    return {}


def _layout_newest_by_hand_in_exports(root, tmp, new):
    """Older files where the build reads, the newest put in a folder it passes over."""
    for table, body in new.items():
        _written(root / "exports" / f"{table}-{_NEW}.csv.gz", body, 50)
    return {}


def _layout_undated_saved_later(root, tmp, new):
    _written(root / f"posts-{_NEW}.csv.gz", new["posts"], 300)
    _written(root / "posts.csv.gz", _other_bytes(new["posts"], 1), 100)
    return {}


def _layout_older_dated_written_last(root, tmp, new):
    _written(root / f"posts-{_NEW}.csv.gz", new["posts"], 300)
    _written(root / "posts.csv.gz", _other_bytes(new["posts"], 1), 200)
    _written(root / f"posts-{_OLD}.csv.gz", None, 100)
    return {}


def _layout_undated_by_hand_is_the_newest(root, tmp, new):
    """The newest file saved by hand under the site's own name: it is the listed one."""
    _written(root / "posts.csv.gz", new["posts"], 50)
    return {}


def _layout_older_file_is_a_link_outside(root, tmp, new):
    original = tmp / "kept" / f"posts-{_OLD}.csv.gz"
    original.parent.mkdir()
    (root / original.name).replace(original)
    _link_to_a_file(root / original.name, original)
    return {original: original.read_bytes()}


def _layout_newest_name_is_a_link_in_the_folder(root, tmp, new):
    """The newest dated name is a link to the file itself, kept under the undated name."""
    _written(root / "posts.csv.gz", new["posts"], 50)
    _link_to_a_file(root / f"posts-{_NEW}.csv.gz", root / "posts.csv.gz")
    return {}


def _layout_newest_is_a_link_outside(root, tmp, new):
    original = tmp / "kept" / f"posts-{_NEW}.csv.gz"
    _written(original, new["posts"], 50)
    _link_to_a_file(root / original.name, original)
    return {original: new["posts"]}


def _layout_older_file_under_two_names(root, tmp, new):
    """One older file with two more names of its own (hard links), in two folders."""
    (root / "samples").mkdir()
    os.link(root / f"posts-{_OLD}.csv.gz", root / "posts-2026-10-15.csv.gz")
    os.link(root / f"posts-{_OLD}.csv.gz", root / "samples" / "posts-2026-10-15.csv.gz")
    return {}


def _layout_older_link_in_a_folder_of_two_names(root, tmp, new):
    """Two of the folders are one place, and an older file in it is a link outside."""
    outside = _layout_older_file_is_a_link_outside(root, tmp, new)
    _layout_exports_linked_to_samples(root, tmp, new)
    return outside


def _older_name_of_the_newest_by_hand(root, new, link) -> dict[Path, bytes]:
    """The newest file saved by hand under the undated name, which an older day's name
    leads to as well: read under that name, it would be taken for the older day's."""
    old = root / f"posts-{_OLD}.csv.gz"
    old.unlink()
    _written(root / "posts.csv.gz", new["posts"], 50)
    link(old, root / "posts.csv.gz")
    return {}


def _layout_older_name_is_a_link_to_the_newest_by_hand(root, tmp, new):
    return _older_name_of_the_newest_by_hand(root, new, _link_to_a_file)


def _layout_older_name_is_the_newest_by_hand(root, tmp, new):
    return _older_name_of_the_newest_by_hand(root, new, _second_name)


def _older_name_of_the_listed_file(root, new, link) -> dict[Path, bytes]:
    """The listed file is there under its own name and an older day's, beside an older
    undated one: the build goes by when each was written, the same for both names."""
    old = root / f"posts-{_OLD}.csv.gz"
    old.replace(root / "posts.csv.gz")
    _written(root / f"posts-{_NEW}.csv.gz", new["posts"], 50)
    link(old, root / f"posts-{_NEW}.csv.gz")
    return {}


def _layout_older_name_is_a_link_to_the_listed_file(root, tmp, new):
    return _older_name_of_the_listed_file(root, new, _link_to_a_file)


def _layout_older_name_is_the_listed_file(root, tmp, new):
    return _older_name_of_the_listed_file(root, new, _second_name)


def _layout_a_link_to_nothing(root, tmp, new):
    _link_to_a_file(root / "posts-2026-11-30.csv.gz", tmp / "gone.csv.gz")
    return {}


_LAYOUTS = {
    name.removeprefix("_layout_"): made
    for name, made in sorted(globals().items())
    if name.startswith("_layout_")
}


#: The layouts where the newest posts file is under the site's own, undated name.
_UNDATED = {"undated_by_hand_is_the_newest", "newest_name_is_a_link_in_the_folder"}


@pytest.mark.parametrize("remove_older", [False, True], ids=["kept", "older removed"])
@pytest.mark.parametrize("layout", _LAYOUTS)
def test_an_update_holds_in_every_layout_of_the_export_folders(
    server, cdn, listbooru, tmp_path, layout, remove_older
):
    """Whatever the layout: the update leaves the database of the files the site lists
    and says so, every table still has the export it was built from, nothing kept
    outside the workspace is deleted or changed, every older file goes where that was
    asked for and is counted once, and the next update has nothing to do."""
    root = tmp_path / "ws"
    server.answer_next.append(listed(cdn, exports(), date=_OLD))
    download_database(root, "listbooru")
    for path in root.glob("*.csv.gz"):
        _written(path, None, 1000)
    new = _a_later_days(exports())
    outside = _LAYOUTS[layout](root, tmp_path, new)
    before = _entries(root)

    server.answer_next.append(listed(cdn, new, date=_NEW))
    report = update_database(root, posts=False, remove_older=remove_older)
    status = db_status(root)
    assert status.ready and not status.stale and not status.missing
    # A file kept under the site's undated name tells the database no day.
    assert status.as_of in ({_NEW, ""} if layout in _UNDATED else {_NEW})
    assert _NEW in report.describe()
    for table, body in new.items():
        held = site_exports.find_export(root, table)
        assert held is not None and held.path.read_bytes() == body, table
    for path, body in outside.items():
        assert path.read_bytes() == body, f"{path.name}, kept outside the workspace"
    older = report.download.older
    assert len({(p.parent.resolve(), p.name) for p in older}) == len(older), "one counted twice"
    if remove_older:
        after = _entries(root)
        assert len({key for key, _ in after.values()}) == len(new), sorted(after)
        gone = [before[entry] for entry in before if entry not in after]
        assert len(older) == len(gone)
        assert report.download.older_bytes == sum(dict(sorted(gone, key=lambda g: g[1])).values())

    server.answer_next.append(listed(cdn, new, date=_NEW))
    again = update_database(root, posts=False, remove_older=remove_older)
    assert not again.download.fetched and not again.rebuilt
    assert db_status(root).as_of == status.as_of and not db_status(root).stale
    for path, body in outside.items():
        assert path.read_bytes() == body


def test_a_refused_entry_of_a_table_not_needed_is_left_out(server, cdn, listbooru, tmp_path):
    """The posts and the tags make a database. Another table's entry given in a way that
    is refused stopped the whole download; it is left out and said, unless asked for."""
    entries = listed(cdn, exports())
    next(e for e in entries if e["name"] == "pools")["url"] = (
        "http://elsewhere.example/pools.csv.gz"
    )
    server.answer_next.append(entries)
    root = tmp_path / "ws"
    report = download_database(root, "listbooru")
    assert sorted(p.name for p in root.glob("*.csv.gz")) == [
        "posts-2026-12-17.csv.gz",
        "tags-2026-12-17.csv.gz",
    ]
    assert "pools left out" in report.download.describe()
    assert "not https" in report.download.describe()
    assert len(_ids(root)) == 11
    server.answer_next.append(entries)
    with pytest.raises(ApiError, match="pools file in a way that is refused"):
        download_exports(tmp_path / "named", "listbooru", tables=["posts", "pools"])


# ------------------------------------------------------------------ the commands


def test_cli_download_build_and_topup(server, cdn, listbooru, tmp_path, capsys):
    from boorulab.__main__ import main

    server.answer_next.append(listed(cdn, exports()))
    root = tmp_path / "ws"
    args = ["db", "download", "--root", str(root), "--site", "listbooru", "--plain"]
    assert main([*args, "--build", "--topup"]) == 0
    out = capsys.readouterr().out
    assert "downloaded 3 export files" in out and "newer posts" in out
    assert "no images or videos" in out
    assert db_status(root).ready

    assert main([*args, "--topup"]) == 2
    assert "give --build with it" in capsys.readouterr().err


def test_cli_update_says_what_it_would_do_and_does_it(server, cdn, listbooru, tmp_path, capsys):
    from boorulab.__main__ import main

    root = tmp_path / "ws"
    built_from_exports(root, "listbooru")
    server.answer_next.append(listed(cdn, exports()))
    assert main(["db", "update", "--root", str(root), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "1. download Listbooru's current export files for this database's tables" in out
    assert "2. add the tags and details of posts newer" in out
    assert "to download" in out and cdn.requests == {}

    server.answer_next.append(listed(cdn, exports()))
    assert main(["db", "update", "--root", str(root), "--plain", "--json"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out[out.index("{") :])
    assert report["steps"] == ["exports", "posts"] and report["added"] == len(server.posts)

    assert main(["db", "update", "--root", str(tmp_path / "none")]) == 2
    assert "no database under" in capsys.readouterr().err
