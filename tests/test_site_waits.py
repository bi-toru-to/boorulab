"""No site is asked again before the time it named in ``Retry-After``: not by the request it
told, not by a retry, not by the next download or client in the process.

Run against the loopback stand-ins, which note when each request came, so what is checked
is what a site would see. The waits are fractions of a second.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import math
import os
import re
import socket
import threading
import time
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from boorulab import site_waits
from boorulab.api import live
from boorulab.api.client import ApiClient
from boorulab.collect import PostSet
from boorulab.credentials import Credentials
from boorulab.download import download
from boorulab.download.files import asked_wait, parse_retry_after
from boorulab.download.single import FetchError, WantedFile, fetch_file, part_of
from boorulab.errors import ApiError, Cancelled
from boorulab.events import Cancellation, CollectingReporter, Progress
from boorulab.options import CdnLayout, DownloadOptions
from boorulab.sites import E621

from .fake_api import ApiServer, FakeApi, local_site, web_site
from .fake_cdn import CdnServer, FakeCdn

HOUR = 3600.0
DAY = 24 * HOUR
FORMS = ("seconds", "date")
HOLDING = (429, 503)
#: A clock read in two places may differ by this much.
SLACK = 0.02


@pytest.fixture(autouse=True)
def no_stored_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def only_this_computer(monkeypatch):
    """A mistake in a test here fails it, rather than reach the site a sample post names."""
    look_up = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        if host not in ("127.0.0.1", "localhost", None):
            raise OSError(f"a test asked for {host}")
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)


@pytest.fixture
def api():
    with ApiServer(FakeApi()) as server:
        yield server


@pytest.fixture
def cdn():
    with CdnServer(FakeCdn()) as server:
        yield server


def header(form: str, seconds: float) -> tuple[str, float]:
    """A ``Retry-After`` of about ``seconds``, and the time it names. A date says whole
    seconds only, so it names the next one."""
    if form == "seconds":
        return f"{seconds}", time.time() + seconds
    at = math.ceil(time.time() + seconds)
    return format_datetime(dt.datetime.fromtimestamp(at, dt.timezone.utc), usegmt=True), at


@pytest.fixture
def pass_time(monkeypatch):
    """Let the memory's clock run ahead by so many seconds, rather than wait them out."""

    def ahead(seconds: float) -> None:
        clock = SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + seconds)
        monkeypatch.setattr(site_waits, "time", clock)

    return ahead


# --------------------------------------------------------------- the four ways to ask


def ask_api(server: FakeApi, *, cap: float, path: str = "/posts.json", **options):
    """One request of a client of its own, as each search and fetch has."""

    async def run():
        site = local_site(E621, server.base)
        async with ApiClient(
            site,
            Credentials(server.login, server.api_key),
            max_retry_after=cap,
            backoff_base=0.01,
            backoff_max=0.02,
            **options,
        ) as client:
            return await client.request(path, text=not path.startswith("/"))

    return asyncio.run(run())


BODY = bytes(range(256)) * 400


def export_of(cdn: FakeCdn, target: Path, name: str = "posts.csv.gz") -> WantedFile:
    cdn.add(name, BODY)
    return WantedFile(cdn.alt_url(name), target, len(BODY), hashlib.sha256(BODY).hexdigest())


def ask_export(wanted: WantedFile, *, cap: float, **options):
    import aiohttp

    async def run():
        async with aiohttp.ClientSession(auto_decompress=False) as session:
            return await fetch_file(
                session,
                wanted,
                max_retry_after=cap,
                backoff_base=0.01,
                backoff_max=0.02,
                **options,
            )

    return asyncio.run(run())


def meadow(cdn: FakeCdn, count: int, size: int = 256, start: int = 1) -> pl.DataFrame:
    """``count`` posts whose files the server has."""
    md5s = [hashlib.md5(f"meadow-{i}".encode()).hexdigest() for i in range(start, start + count)]
    for md5 in md5s:
        cdn.add(f"{md5}.png", b"leaf" * (size // 4))
        cdn.add(f"{md5}.webp", b"thumb")
    return pl.DataFrame(
        {
            "id": pl.Series(range(start, start + count), dtype=pl.UInt32),
            "md5": md5s,
            "file_ext": ["png"] * count,
            "file_size": pl.Series([size] * count, dtype=pl.UInt32),
            "media_type": ["image"] * count,
            "source": pl.Series([[]] * count, dtype=pl.List(pl.String)),
        }
    )


def save(cdn: FakeCdn, posts, dest: Path, *, cap: float, way: str = "save", **changes):
    """A save, one whose large files are split, or a fetch of thumbnails."""
    options = {
        "concurrency": 1,
        "backoff_base": 0.01,
        "backoff_max": 0.02,
        "verify_md5": False,
        "max_retry_after": cap,
        "split_large_files": 4 if way == "split" else 1,
        "min_split_size": 64 * 1024,
        **{k: v for k, v in changes.items() if k not in ("cancel", "reporter")},
    }
    variant = "preview" if way == "thumbnail" else "original"
    return download(
        posts,
        dest,
        options=DownloadOptions(cdn=CdnLayout(base_url=cdn.base_url, variant=variant), **options),
        cancel=changes.get("cancel"),
        reporter=changes.get("reporter"),
    )


SIZES = {"save": 256, "split": 256 * 1024, "thumbnail": 256}
WAYS = tuple(SIZES)


def reasons(report) -> list[str]:
    return report.failed["reason"].to_list()


# ------------------------------------------------------------------- longer than the cap


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("status", HOLDING)
def test_an_api_is_asked_once_until_its_time_is_over(api, pass_time, status, form):
    api.fail_next = [status]
    api.retry_after, _ = header(form, HOUR)
    started = time.time()
    for passed in (0, 1, HOUR - 30):  # each another client, as the app's next search is
        pass_time(passed)
        with pytest.raises(ApiError) as caught:
            ask_api(api, cap=0.1)
        assert len(api.requests) == 1
        assert (caught.value.status, caught.value.site) == (status, "e621")
        assert caught.value.endpoint == "/posts.json"
        assert re.fullmatch(
            rf"e621 asked for no more requests until .*\d\d:\d\d \({status}\): try again after that",
            str(caught.value),
        )
        assert api.login not in str(caught.value) and api.api_key not in str(caught.value)
    assert time.time() - started < 5, "it waited after all"
    pass_time(HOUR + 2)
    assert ask_api(api, cap=0.1) and len(api.requests) == 2


@pytest.mark.parametrize("tried", [0, 1, 2])
def test_an_api_is_left_alone_whichever_attempt_it_says_so_to(api, tried):
    api.fail_next = [500] * tried + [429]
    api.retry_after = None
    options = {"cap": 0.1, "max_retries": 2}
    # The 500s name no time; the 429 after them does.
    waits = iter([None] * tried + [str(HOUR)])

    class Busy(list):
        def pop(self, at=-1):
            api.retry_after = next(waits)
            return super().pop(at)

    api.fail_next = Busy(api.fail_next)
    with pytest.raises(ApiError, match="asked for no more requests until"):
        ask_api(api, **options)
    assert len(api.requests) == tried + 1


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("status", HOLDING)
def test_an_export_file_is_asked_for_once_and_carried_on_from_its_part(
    cdn, tmp_path, pass_time, status, form
):
    wanted = export_of(cdn, tmp_path / "posts.csv.gz")
    other = export_of(cdn, tmp_path / "tags.csv.gz", "tags.csv.gz")
    cancel = Cancellation()
    with pytest.raises(Cancelled):  # a part of it is here already
        ask_export(wanted, cap=0.1, cancel=cancel, progress=lambda done: done and cancel.cancel())
    part = part_of(wanted.target)
    had = part.stat().st_size
    assert 0 < had
    if had == len(BODY):  # it came in one piece: keep the first half
        part.write_bytes(BODY[: had // 2])
        had //= 2
    cdn.arrivals.clear()

    cdn.refuse_next = [status]
    cdn.retry_after, _ = header(form, HOUR)
    for file in (wanted, wanted, other):
        with pytest.raises(FetchError, match=rf"{status} .*no more requests until .*\d\d:\d\d"):
            ask_export(file, cap=0.1)
        assert len(cdn.arrivals) == 1 and part.stat().st_size == had
    pass_time(HOUR + 2)
    assert ask_export(wanted, cap=0.1).resumed == had
    assert wanted.target.read_bytes() == BODY and len(cdn.arrivals) == 2


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("form", FORMS)
def test_a_429_stops_a_save_and_the_ones_after_it(cdn, tmp_path, pass_time, form, way):
    posts = meadow(cdn, 12, SIZES[way])
    cdn.refuse_next = [429]
    cdn.retry_after, _ = header(form, HOUR)
    first = save(cdn, posts, tmp_path, cap=0.1, way=way)
    assert first.counts() == {"failed": 12} and len(cdn.arrivals) == 1
    for reason in reasons(first):
        assert re.fullmatch(
            r"429 Too Many Requests: the site asked for no more requests until .*\d\d:\d\d, so it "
            r"was asked for nothing more\. Save again after that to fetch the rest\.",
            reason,
        )
    # The next scroll of the app, and a save beside it.
    for again in (way, "save"):
        report = save(cdn, posts, tmp_path / again, cap=0.1, way=again, concurrency=8)
        assert report.counts() == {"failed": 12} and len(cdn.arrivals) == 1
    pass_time(HOUR + 2)
    assert save(cdn, posts, tmp_path, cap=0.1, way=way).counts() == {"ok": 12}


def test_files_waiting_for_their_turn_are_not_sent_and_those_coming_are_finished(cdn, tmp_path):
    """Four requests are out when the site has had enough: three files are on their way,
    and arrive. The thirty queued behind them are never asked for."""
    posts = meadow(cdn, 34)
    cdn.send_for = 0.4
    cdn.broken[f"{posts['md5'][3]}.png"] = 429
    cdn.retry_after = str(HOUR)
    report = save(cdn, posts, tmp_path, cap=0.2, concurrency=4)
    assert report.counts() == {"ok": 3, "failed": 31}
    assert len(cdn.arrivals) == 4


@pytest.mark.parametrize("way", WAYS)
def test_a_save_told_by_one_way_of_asking_holds_for_the_others(api, cdn, tmp_path, way):
    """The API's client, an export file and a save share one memory of a host."""
    posts = meadow(cdn, 2, SIZES[way])
    cdn.refuse_next = [429]
    cdn.retry_after = str(HOUR)
    save(cdn, posts, tmp_path, cap=0.1, way=way)
    with pytest.raises(FetchError, match="429"):
        ask_export(export_of(cdn, tmp_path / "posts.csv.gz"), cap=0.1)
    with pytest.raises(ApiError, match="429"):
        ask_api(api, cap=0.1, path=cdn.alt_url("posts.csv.gz"))
    assert len(cdn.arrivals) == 1 and not api.requests
    assert ask_api(api, cap=0.1)  # another host, of the same site even, is free


# ------------------------------------------------------------------------ within the cap


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("status", [*HOLDING, 500])
def test_an_api_is_not_asked_before_the_time_named(api, status, form):
    api.fail_next = [status]
    api.retry_after, over = header(form, 0.4)
    asking = threading.Thread(target=lambda: ask_api(api, cap=5))
    asking.start()
    for _ in range(1000):
        if api.requests:
            break
        time.sleep(0.005)
    time.sleep(0.1)
    if status in HOLDING:
        ask_api(api, cap=5)  # another client, which was told nothing
    asking.join(timeout=10)
    assert len(api.arrivals) == (3 if status in HOLDING else 2)
    assert min(api.arrivals[1:]) >= over - SLACK


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("status", [*HOLDING, 500])
def test_an_export_file_is_not_asked_for_before_the_time_named(cdn, tmp_path, status, form):
    wanted = export_of(cdn, tmp_path / "posts.csv.gz")
    cdn.refuse_next = [status]
    cdn.retry_after, over = header(form, 0.4)
    ask_export(wanted, cap=5)
    assert wanted.target.read_bytes() == BODY
    assert len(cdn.arrivals) == 2 and cdn.arrivals[1][0] >= over - SLACK


@pytest.mark.parametrize("adaptive", [True, False])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("status", HOLDING)
def test_a_save_asks_for_nothing_before_the_time_named(cdn, tmp_path, status, way, adaptive):
    posts = meadow(cdn, 8, SIZES[way])
    cdn.refuse_next = [status]
    cdn.retry_after, over = header("seconds", 0.4)
    cdn.delay = 0.05  # the refusal comes back before the three files asked for beside it
    report = save(
        cdn, posts, tmp_path, cap=5, way=way, concurrency=4, adaptive_concurrency=adaptive
    )
    assert report.counts() == {"ok": 8}
    assert min(at for at, _ in cdn.arrivals[4:]) >= over - SLACK


def test_a_save_waits_out_what_another_download_was_told(cdn, tmp_path):
    posts = meadow(cdn, 3)
    reporter = CollectingReporter()
    site_waits.hold(cdn.base_url, 0.4, 429)
    over = time.time() + 0.4
    report = save(cdn, posts, tmp_path, cap=5, reporter=reporter)
    assert report.counts() == {"ok": 3} and cdn.arrivals[0][0] >= over - SLACK
    said = [e.detail for e in reporter.of_type(Progress)]
    assert "waiting: the site asked for fewer requests" in said


@pytest.mark.parametrize("named", ["0", None])
def test_no_time_named_holds_nothing(api, cdn, tmp_path, named):
    api.fail_next, api.retry_after = [429, 503], named
    assert ask_api(api, cap=0.1) and len(api.requests) == 3
    cdn.refuse_next, cdn.retry_after = [503, 429], named
    assert save(cdn, meadow(cdn, 3), tmp_path, cap=0.5).counts() == {"ok": 3}
    assert not site_waits.left(cdn.base_url).seconds and not site_waits.left(api.base).seconds


# -------------------------------------------------- one request's answer, not the host's


def test_another_status_with_a_long_wait_ends_only_its_own_request(api, cdn, tmp_path):
    api.fail_next, api.retry_after = [500], str(HOUR)
    with pytest.raises(ApiError, match="asked for no more requests until") as caught:
        ask_api(api, cap=0.1)
    assert caught.value.status == 500 and len(api.requests) == 1
    assert ask_api(api, cap=0.1)

    posts = meadow(cdn, 6)
    cdn.broken = {f"{md5}.png": 500 for md5 in posts["md5"][:2]}
    cdn.retry_after = str(HOUR)
    report = save(cdn, posts, tmp_path, cap=0.1)
    assert report.counts() == {"failed": 2, "ok": 4}
    assert max(cdn.requests.values()) == 1
    assert all(
        r.startswith("500 Internal Server Error: the site asked for") for r in reasons(report)
    )


@pytest.mark.parametrize("concurrency", [1, 4])
@pytest.mark.parametrize("way", WAYS)
def test_one_broken_files_503_does_not_stop_the_save(cdn, tmp_path, way, concurrency):
    posts = meadow(cdn, 20, SIZES[way])
    ext = "webp" if way == "thumbnail" else "png"
    names = [f"{md5}.{ext}" for md5 in posts["md5"]]
    cdn.broken = {names[0]: 503, names[10]: 503}  # with files served in between
    cdn.retry_after = str(HOUR)
    report = save(cdn, posts, tmp_path, cap=0.1, way=way, concurrency=concurrency)
    assert report.counts() == {"failed": 2, "ok": 18}
    # Each is asked for once; one that is split, once for each part already sent.
    asked = cdn.requests[names[0]]
    assert asked <= 4 if way == "split" else asked == 1
    for reason in reasons(report):
        assert re.fullmatch(
            r"503 Service Unavailable: the site asked for this file not to be asked for again "
            r"until .*\d\d:\d\d\. Save again after that to fetch it\.",
            reason,
        )
    # Nor is it asked for again by the next download, while the others are.
    more = pl.concat([posts, meadow(cdn, 2, SIZES[way], start=50)])
    report = save(cdn, more, tmp_path, cap=0.1, way=way)
    assert report.counts() == {"skipped": 18, "failed": 2, "ok": 2}
    assert cdn.requests[names[0]] == asked


@pytest.mark.parametrize("concurrency", [1, 8])
def test_two_broken_files_together_do_not_stop_the_save(cdn, tmp_path, concurrency):
    """The first two answers of a save, or the only two of the next: both looked like the
    whole site's, and then every other file failed, and the app's thumbnails for an hour."""
    posts = meadow(cdn, 60)
    broken = [f"{md5}.png" for md5 in posts["md5"][:2]]
    cdn.broken, cdn.retry_after = dict.fromkeys(broken, 503), str(HOUR)
    report = save(cdn, posts, tmp_path, cap=0.1, concurrency=concurrency)
    assert report.counts() == {"failed": 2, "ok": 58}

    site_waits.clear()  # BooruLab started again, and only those two still to fetch
    report = save(cdn, posts, tmp_path, cap=0.1, concurrency=concurrency)
    assert report.counts() == {"skipped": 58, "failed": 2}
    assert not site_waits.left(cdn.base_url).seconds
    thumbs = save(cdn, posts, tmp_path / "thumbs", cap=0.1, way="thumbnail")
    assert thumbs.counts() == {"ok": 60}


@pytest.mark.parametrize("way", WAYS)
def test_a_whole_site_answering_503_is_asked_for_nothing_more(cdn, tmp_path, way):
    posts = meadow(cdn, 30, SIZES[way])
    cdn.down, cdn.retry_after = 503, str(HOUR)
    report = save(cdn, posts, tmp_path, cap=0.1, way=way, concurrency=4)
    assert report.counts() == {"failed": 30}
    # The four sent together, and two at a time until five in a row were refused.
    assert 5 <= len(cdn.arrivals) <= (24 if way == "split" else 12)
    assert "no more requests" in reasons(report)[-1]
    asked = len(cdn.arrivals)
    assert save(cdn, posts, tmp_path, cap=0.1, way=way).counts() == {"failed": 30}
    assert len(cdn.arrivals) == asked


# --------------------------------------------------------------------- several hosts


@pytest.mark.parametrize("status", HOLDING)
def test_one_hosts_refusal_does_not_stop_the_links_to_another(cdn, tmp_path, status):
    """The site has none of the files; their source links lead to two other hosts."""
    posts = meadow(cdn, 12)
    with CdnServer(FakeCdn()) as busy, CdnServer(FakeCdn()) as calm:
        links = []
        for i, md5 in enumerate(posts["md5"]):
            name = f"{md5}.png"
            cdn.gone.add(name)
            calm.add(name, b"leaf")
            links.append([(busy if i % 2 else calm).alt_url(name)])
        busy.down, busy.retry_after = status, str(HOUR)
        posts = posts.with_columns(source=pl.Series(links, dtype=pl.List(pl.String)))
        report = save(cdn, posts, tmp_path, cap=0.1, try_alt_sources=True)
        assert report.counts() == {"ok": 6, "failed": 6}
        assert len(calm.arrivals) == 6
        assert len(busy.arrivals) == (1 if status == 429 else 5)

        # A post with a link to each is saved from the host that may be asked.
        both = [[busy.alt_url(f"{m}.png"), calm.alt_url(f"{m}.png")] for m in posts["md5"]]
        posts = posts.with_columns(source=pl.Series(both, dtype=pl.List(pl.String)))
        asked = len(busy.arrivals)
        report = save(cdn, posts, tmp_path / "both", cap=0.1, try_alt_sources=True)
        assert report.counts() == {"ok": 12}
        assert len(busy.arrivals) == asked


@pytest.mark.parametrize("cap", [0.1, 5])
def test_a_redirect_to_a_host_that_wants_time_is_not_followed_before_then(api, cdn, tmp_path, cap):
    with CdnServer(FakeCdn()) as front:
        posts = meadow(cdn, 1)
        name = f"{posts['md5'][0]}.png"
        front.redirect[name] = cdn.alt_url(name)
        front.add(name, b"")
        for ask in ("api", "save", "export"):
            site_waits.clear()
            cdn.arrivals.clear()
            site_waits.hold(cdn.base_url, 0.4, 429)
            over = time.time() + 0.4
            failed = True
            if ask == "save":
                failed = bool(save(front, posts, tmp_path / str(cap), cap=cap).failed.height)
            else:
                try:
                    if ask == "api":
                        ask_api(api, cap=cap, path=front.alt_url(name))
                    else:
                        wanted = WantedFile(front.alt_url(name), tmp_path / f"{cap}.gz", 256)
                        ask_export(wanted, cap=cap)
                    failed = False
                except (ApiError, FetchError) as error:
                    assert "no more requests until" in str(error)
            assert failed == (cap < 1), ask
            assert len(cdn.arrivals) == (0 if failed else 1), ask
            assert all(at >= over - SLACK for at, _ in cdn.arrivals), ask


# ---------------------------------------------------- a save whose site gives addresses


def from_a_site_that_gives_addresses(api: FakeApi, cdn: FakeCdn, count: int) -> PostSet:
    async def address(client, ask):
        await client.request("/where")
        return cdn.alt_url(f"{ask.post['md5']}.png")

    api.answers["/web/where"] = {}
    site = web_site(api.base, file_address=address)
    owner = type("Owner", (), {"site": site, "vocab": site})()  # what names a post's site
    return PostSet(df=meadow(cdn, count), workspace=owner)


def test_a_saves_own_client_waits_no_longer_than_the_save(api, cdn, tmp_path):
    posts = from_a_site_that_gives_addresses(api, cdn, 6)
    api.fail_next, api.retry_after = [429], "2"
    started = time.time()
    options = DownloadOptions(concurrency=1, max_retry_after=0.1, verify_md5=False)
    report = download(posts, tmp_path, options=options)
    assert report.counts() == {"failed": 6} and time.time() - started < 1.5
    assert len(api.requests) == 1 and not cdn.arrivals
    assert "Web booru asked for no more requests until" in reasons(report)[0]


def test_no_addresses_are_asked_for_files_that_cannot_be_fetched(api, cdn, tmp_path):
    posts = from_a_site_that_gives_addresses(api, cdn, 12)
    cdn.refuse_next, cdn.retry_after = [429], str(HOUR)
    options = DownloadOptions(concurrency=1, max_retry_after=0.1, verify_md5=False)
    report = download(posts, tmp_path, options=options)
    assert report.counts() == {"failed": 12}
    assert len(cdn.arrivals) == 1 and len(api.requests) == 1


# --------------------------------------------------------- while someone is looking


def test_what_someone_is_looking_at_waits_half_a_minute_at_most(api, monkeypatch):
    """A live search, a check of an account and the list of a site's export files: each is
    answered at once with until when, and the next one sends nothing."""
    from boorulab.api.account import test_account as check_account
    from boorulab.service.sources import _listing

    site = local_site(E621, api.base)
    creds = Credentials(api.login, api.api_key)
    asks = (
        lambda: live.live_page(site, size=5, anonymous=True),
        lambda: live.tag_categories(site, ["forest"], anonymous=True),
        lambda: check_account(site, creds),
        lambda: _listing(site),
    )
    for ask in asks:
        site_waits.clear()
        api.requests.clear()
        api.fail_next, api.retry_after = [429], "31"
        for _ in range(2):
            with pytest.raises(ApiError, match="asked for no more requests until"):
                ask()
            assert len(api.requests) == 1

    site_waits.clear()
    monkeypatch.setattr(site_waits, "WHILE_WATCHED", 0.1)
    api.fail_next, api.retry_after = [429], "0.3"
    found = live.live_page(site, size=5, anonymous=True, client_options={"max_retry_after": 5})
    assert found.posts.height == 5  # the caller's own longest wait is what counts


@pytest.mark.parametrize("db", ["live:cdnbooru", "main"])
def test_a_pages_thumbnails_are_not_waited_for_longer_than_that(api, cdn, tmp_path, db):
    """From a live search and from a database: a request for one is given up on after a
    minute, and one fetch at a time runs."""
    from boorulab.db import build_database
    from boorulab.service import Service
    from boorulab.sites import SITES, register_site

    from . import fixtures

    site = local_site(E621, api.base)
    layout = site.cdn.model_copy(update={"base_url": cdn.base_url}).model_dump()
    register_site(site.replace(name="cdnbooru", cdn=layout), replace=True)
    databases = {}
    if db == "main":
        fixtures.write_all(tmp_path / "ws" / "samples")
        build_database(tmp_path / "ws", site="cdnbooru")
        databases = {"main": tmp_path / "ws"}
    svc = Service(databases, config_dir=tmp_path / "config")
    try:
        if db == "main":
            md5s = svc.workspace(db).scan().select("md5").collect()["md5"].to_list()[:3]
        else:
            page = svc.call("live_page", {"db": db, "query": {}, "size": 3})
            md5s = [p["md5"] for p in page["posts"]]
        for md5 in md5s:
            cdn.add(f"{md5}.webp", b"thumb")
        cdn.refuse_next, cdn.retry_after = [429] * 3, "31"
        started = time.time()
        svc.fetch_thumbnails(db, md5s)
        asked = len(cdn.arrivals)
        assert 1 <= asked <= 3 and time.time() - started < 5
        svc.fetch_thumbnails(db, md5s)
        assert len(cdn.arrivals) == asked
        site_waits.clear()  # the time is over: they come when they are next shown
        svc.fetch_thumbnails(db, md5s)
        folder = svc.thumbnail_folder(db)
        assert all((folder / md5[:2] / f"{md5}.webp").is_file() for md5 in md5s)
    finally:
        svc.close()
        SITES.discard("cdnbooru")


# ------------------------------------------------------------------------------- a stop


@pytest.mark.parametrize("way", ["api", "export", *WAYS])
@pytest.mark.parametrize("told", ["now", "before"])
def test_a_stop_ends_the_wait(api, cdn, tmp_path, way, told):
    """Whether this request was told to wait or an earlier one."""
    posts = meadow(cdn, 8, SIZES.get(way, 256))
    wanted = export_of(cdn, tmp_path / "posts.csv.gz")
    if told == "before":
        site_waits.hold(api.base, 60, 429)
        site_waits.hold(cdn.base_url, 60, 429)
    api.fail_next, api.retry_after = [429], "60"
    cdn.refuse_next, cdn.retry_after = [429], "60"
    cancel = Cancellation()
    ended = []

    def run():
        try:
            if way == "api":
                ask_api(api, cap=100, cancel=cancel)
            elif way == "export":
                ask_export(wanted, cap=100, cancel=cancel)
            else:
                report = save(cdn, posts, tmp_path, cap=100, way=way, cancel=cancel)
                ended.append(report.cancelled)
        except Cancelled:
            ended.append(True)

    asking = threading.Thread(target=run, daemon=True)
    asking.start()
    time.sleep(0.4)
    assert asking.is_alive()
    cancel.cancel()
    stopped = time.time()
    asking.join(timeout=10)
    assert ended == [True] and time.time() - stopped < 1.6
    sent = len(api.requests) + len(cdn.arrivals)
    assert sent == 0 if told == "before" else sent <= (4 if way == "split" else 1)


# ------------------------------------------------------------------ the header, the clock


@pytest.mark.parametrize("value", ["inf", "-inf", "Infinity", "nan", "1e999", "later", ""])
def test_a_wait_without_end_is_no_wait_named(value):
    assert parse_retry_after(value) is None


@pytest.mark.parametrize(
    "value",
    [
        "99999999999",
        "1e300",
        f"{time.time() + 60:.0f}",  # a point in time where a span is meant
        "Fri, 31 Dec 9999 23:59:59 GMT",
        "Fri, 31 Dec 9999 23:59:59 -0500",
    ],
)
def test_a_wait_for_ages_is_a_day_at_most(api, cdn, tmp_path, pass_time, value):
    """A server's mistake kept the site out of reach until BooruLab was started again."""
    assert parse_retry_after(value) == DAY
    tomorrow = f"until {dt.datetime.now() + dt.timedelta(days=1):%Y-%m-%d} "
    api.fail_next, api.retry_after = [429], value
    with pytest.raises(ApiError, match=tomorrow):
        ask_api(api, cap=300)
    cdn.refuse_next, cdn.retry_after = [429], value
    posts = meadow(cdn, 3)
    report = save(cdn, posts, tmp_path, cap=120)
    assert report.counts() == {"failed": 3} and len(cdn.arrivals) == 1
    assert tomorrow in reasons(report)[0]
    pass_time(DAY + 60)
    assert ask_api(api, cap=300) and save(cdn, posts, tmp_path, cap=120).counts() == {"ok": 3}


@pytest.mark.parametrize("clock_off", [-3 * HOUR, 0, 3 * HOUR])
def test_a_date_is_read_against_the_servers_own_clock(clock_off):
    """A computer whose clock was three hours slow left the site alone for three hours."""
    server_now = math.floor(time.time() - clock_off)

    def date(at: float) -> str:
        return format_datetime(dt.datetime.fromtimestamp(at, dt.timezone.utc), usegmt=True)

    named = {"Retry-After": date(server_now + 90)}
    assert asked_wait({**named, "Date": date(server_now)}) == 90
    assert asked_wait({"Retry-After": "90", "Date": "no date"}) == 90
    assert asked_wait({"Date": date(server_now)}) is None
    if not clock_off:  # an answer without a date, or with nonsense: the computer's own
        assert 88 <= asked_wait(named) <= 90
        assert 88 <= asked_wait({**named, "Date": "no date"}) <= 90


@pytest.mark.parametrize(
    ("now", "seconds", "said"),
    [
        ((2026, 6, 10, 15, 41, 0), 60, "15:42"),
        ((2026, 6, 10, 15, 41, 1), 60, "15:43"),  # up: 15:42 would be a second early
        ((2026, 6, 10, 15, 41, 59), 0.5, "15:42"),
        ((2026, 6, 10, 23, 59, 30), 10, "2026-06-11 00:00"),
        ((2026, 6, 10, 15, 41, 0), 86400, "2026-06-11 15:41"),
    ],
)
def test_the_clock_rounds_up_and_names_another_day(monkeypatch, now, seconds, said):
    at = dt.datetime(*now)

    class Day(dt.date):
        @classmethod
        def today(cls):
            return at.date()

    monkeypatch.setattr(site_waits.time, "time", at.timestamp)
    monkeypatch.setattr(site_waits._dt, "date", Day)
    assert site_waits.clock(seconds) == said


# ----------------------------------------------------------------------- the memory itself


def test_a_host_is_held_by_name_and_port_until_the_later_time():
    site_waits.hold("https://Files.Example/a/b?c=d", 50, 429)
    site_waits.hold("https://files.example:443/other", 10, 503)
    held = site_waits.left("https://files.example/")
    assert 49 < held.seconds <= 50 and held.status == 429 and held.whole_host
    for free in ("https://files.example:8443/", "http://files.example/", "https://example/"):
        assert site_waits.left(free) == site_waits.Held()
    assert site_waits.left("no address") == site_waits.Held()


def test_files_refused_one_after_another_hold_the_host_unless_one_is_served_between():
    url = "https://files.example/"

    def refuse(file: str, seconds: float = 50, sent: float | None = None) -> None:
        site_waits.hold_file(url, file, seconds, 503, time.monotonic() if sent is None else sent)

    refuse("1")
    refuse("1", 60)
    assert 59 < site_waits.left(url, "1").seconds <= 60
    assert not site_waits.left(url, "1").whole_host

    for i in range(20):  # the same file again says nothing new, nor do files asked for
        refuse("1")  # together, before the first of them was refused
        refuse(f"together {i}", sent=time.monotonic() - 5)
    assert not site_waits.left(url).seconds

    for file in ("2", "3", "4"):
        refuse(file)
    assert not site_waits.left(url).seconds
    site_waits.served(url)
    for file in ("5", "6", "7", "8"):
        refuse(file)
    assert not site_waits.left(url).seconds and site_waits.left(url, "1").seconds > 0
    refuse("9", 30)
    held = site_waits.left(url)
    assert 29 < held.seconds <= 30 and held.whole_host


def test_what_is_over_is_forgotten():
    for i in range(50):
        site_waits.hold(f"https://{i}.example/", 0.01, 429)
        site_waits.hold_file("https://files.example/", f"{i}", 0.01, 503, time.monotonic())
        site_waits.served("https://files.example/")
    time.sleep(0.05)
    site_waits.hold("https://last.example/", 5, 429)
    assert len(site_waits._HOSTS) == 1


def test_threads_share_the_memory():
    urls = [f"https://{i}.example/" for i in range(20)]

    def work():
        for _ in range(20):
            for url in urls:
                site_waits.hold(url, 5, 429)
                site_waits.hold_file(url, "1", 5, 503, time.monotonic())
                site_waits.served(url)
                assert site_waits.left(url).seconds > 0

    failed = []
    threads = [
        threading.Thread(target=lambda: _noting(work, failed), daemon=True) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not failed


def _noting(work, failed: list) -> None:
    try:
        work()
    except BaseException as error:  # noqa: BLE001 -- told by the test, not lost with the thread
        failed.append(error)
