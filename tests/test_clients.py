"""Operations for programs that use the server (ComfyUI's nodes): a search's posts from
its text, their files in a variant, their tags as text, one job's state -- on the
fixture database, and on a live source served by the fake site and CDN.
"""

from __future__ import annotations

import os
import time

import pytest

from boorulab.db import build_database
from boorulab.service import Service, ServiceError
from boorulab.sites import E621

from . import fixtures
from .fake_api import ApiServer, FakeApi, local_site, make_posts, original_bytes
from .fake_cdn import CdnServer, FakeCdn


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("clients")
    fixtures.write_all(root / "samples")
    build_database(root)
    return root


@pytest.fixture()
def svc(root, tmp_path):
    service = Service({"main": root}, config_dir=tmp_path / "config")
    yield service
    service.close()


@pytest.fixture(autouse=True)
def private_config(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)


def finished(svc, job):
    for _ in range(200):
        job = svc.call("job", {"id": job["id"]})
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_select_reads_the_text_counts_and_pages(svc):
    got = svc.call("select", {"text": "cat order:id_asc", "limit": 2})
    assert got["count"] >= len(got["posts"]) == 2 and got["total"] >= got["count"]
    ids = [p["id"] for p in got["posts"]]
    assert ids == sorted(ids) and all(p["md5"] for p in got["posts"])
    later = svc.call("select", {"text": "cat order:id_asc", "offset": 1, "limit": 1})
    assert later["posts"][0]["id"] == ids[1]
    # A term that cannot be read would widen the search: refused, with its field.
    with pytest.raises(ServiceError, match="unknown rating") as caught:
        svc.call("select", {"text": "cat rating:sensitive"})
    assert caught.value.payload["field_path"] == ["text"]


def test_tag_text_per_post_in_the_order_asked(svc):
    ids = [p["id"] for p in svc.call("select", {"text": "cat", "limit": 3})["posts"]]
    texts = svc.call("post_texts", {"ids": ids[::-1], "options": {"escape": "comfyui"}})["texts"]
    assert [t["id"] for t in texts] == ids[::-1]
    assert all("cat" in t["text"] for t in texts)
    left = svc.call("post_texts", {"ids": ids[:1], "options": {"remove_tags": ["cat"]}})
    assert "cat" not in left["texts"][0]["text"].split(", ")
    with pytest.raises(ServiceError, match="options"):
        svc.call("post_texts", {"ids": ids[:1], "options": {"no_such_option": 1}})


def test_files_come_from_the_cache_and_say_why_not(svc, root):
    posts = svc.call("select", {"text": "order:id_asc", "limit": 2})["posts"]
    first = posts[0]
    # Already in the cache: found there, nothing fetched.
    folder, _ = svc.file_folder(None, "thumbnail")
    cached = folder / first["md5"][:2] / f"{first['md5']}.webp"
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(b"thumb")
    job = svc.call("post_files", {"ids": [first["id"]], "variant": "thumbnail"})
    done = finished(svc, job)
    assert done["state"] == "done"
    [file] = done["result"]["files"]
    assert file["path"] and os.path.samefile(file["path"], cached) and file["reason"] is None
    assert svc.file_folder(None, "sample")[0] == root / ".cache" / "sample" / "e621"
    with pytest.raises(ServiceError, match="no job"):
        svc.call("job", {"id": 999})
    with pytest.raises(ServiceError, match="variant"):
        svc.call("post_files", {"ids": [first["id"]], "variant": "huge"})


def test_a_live_source_selects_renders_and_fetches(tmp_path):
    from boorulab.sites import SITES, register_site

    with ApiServer(FakeApi()) as api:
        api.posts = make_posts(120)
        cdn = FakeCdn()
        for post in api.posts:
            cdn.add(f"{post['md5']}.webp", f"thumb-{post['id']}".encode())
        with CdnServer(cdn) as files:
            site = local_site(E621, api.base)
            register_site(
                site.replace(
                    name="clientbooru",
                    cdn=site.cdn.model_copy(update={"base_url": files.base_url}).model_dump(),
                ),
                replace=True,
            )
            svc = Service(config_dir=tmp_path / "config")
            try:
                got = svc.call("select", {"db": "live:clientbooru", "text": "forest", "limit": 7})
                assert len(got["posts"]) == 7 and got["count"] is None
                ids = [p["id"] for p in got["posts"]]
                assert ids == sorted(ids, reverse=True)  # newest first
                oldest = svc.call(
                    "select",
                    {"db": "live:clientbooru", "text": "forest", "limit": 3, "order": "oldest"},
                )
                assert [p["id"] for p in oldest["posts"]] == sorted(
                    p["id"] for p in oldest["posts"]
                )
                # limit:N in the search is the first N there too: it was left out, and
                # the page came back whole (found on the sites, 2026-12-16).
                few = {"db": "live:clientbooru", "text": "forest limit:2", "limit": 7}
                assert [p["id"] for p in svc.call("select", few)["posts"]] == ids[:2]
                assert svc.call("select", {**few, "offset": 2})["posts"] == []
                # A live search that finds nothing says a spelling is not checked there:
                # a model got an empty list for a tag the site has not, and guessed.
                from boorulab.service.agent import run_tool

                none = run_tool(
                    svc, "find_posts", {"db": "live:clientbooru", "search": "no_such_tag_zz"}
                )
                assert none["posts"] == []
                assert "does not check a tag's spelling" in none["notes"][-1]
                some = run_tool(
                    svc, "find_posts", {"db": "live:clientbooru", "search": "forest", "limit": 2}
                )
                assert len(some["posts"]) == 2 and "notes" not in some
                texts = svc.call("post_texts", {"db": "live:clientbooru", "ids": ids[:2]})
                assert all("forest" in t["text"] for t in texts["texts"])
                job = svc.call(
                    "post_files", {"db": "live:clientbooru", "ids": ids[:2], "variant": "thumbnail"}
                )
                files_ = finished(svc, job)["result"]["files"]
                assert open(files_[0]["path"], "rb").read() == f"thumb-{ids[0]}".encode()
                # A post with no sample (too small to need one): its original instead.
                small = next(p for p in api.posts if p["id"] == ids[2])
                cdn.gone.add(f"{small['md5']}.webp")
                # The size and md5 the site gives: both checked.
                original = original_bytes(small["id"], small["size"])
                cdn.add(f"{small['md5']}.{small['ext']}", original)
                job = svc.call(
                    "post_files",
                    {
                        "db": "live:clientbooru",
                        "ids": [ids[2]],
                        "variant": "sample",
                        "fallback": "original",
                    },
                )
                [file] = finished(svc, job)["result"]["files"]
                assert open(file["path"], "rb").read() == original
                assert file["ext"] == small["ext"]
                with pytest.raises(ServiceError, match="no longer at hand"):
                    svc.call("post_texts", {"db": "live:clientbooru", "ids": [1]})
            finally:
                svc.close()
                SITES.discard("clientbooru")


def test_the_app_shares_what_it_searches(svc):
    assert svc.call("shared_search")["revision"] == 0
    first = svc.call("share_search", {"text": "cat"})
    assert first["db"] == "main" and first["text"] == "cat" and first["revision"] == 1
    assert svc.call("share_search", {"text": "cat"})["revision"] == 1  # nothing changed
    assert svc.call("share_search", {"text": "cat -dog"})["revision"] == 2
    assert svc.call("shared_search")["text"] == "cat -dog"


def test_a_collection_saves_where_a_program_says(svc, root, tmp_path):
    """ComfyUI's node saves a collection into ComfyUI's input folder, not its own."""
    import polars as pl

    from boorulab import Query
    from boorulab.options import CdnLayout, DownloadOptions, Profile

    ws = svc.workspace()
    cdn = FakeCdn()
    frame = ws.collect(Query(require="cat")).df.filter(pl.col("file_size") < 1_000_000)
    for row in frame.select("md5", "file_ext", "file_size").iter_rows(named=True):
        cdn.add(f"{row['md5']}.{row['file_ext']}", b"x" * row["file_size"])
    with CdnServer(cdn) as server:
        profile = Profile(
            name="refs",
            output_dir=str(tmp_path / "its_own"),
            repeats=10,
            query={"require": "cat"},
            download=DownloadOptions(verify_md5=False, cdn=CdnLayout(base_url=server.base_url)),
        )
        (root / "profiles").mkdir(exist_ok=True)
        (root / "profiles" / "refs.json").write_text(profile.model_dump_json(), encoding="utf-8")
        with pytest.raises(ServiceError, match="whole path"):
            svc.call("profile_run", {"name": "refs", "output_dir": "relative"})
        there = tmp_path / "comfy_input" / "refs"
        done = finished(svc, svc.call("profile_run", {"name": "refs", "output_dir": str(there)}))
    assert done["state"] == "done" and done["folder"] == str(there)
    assert any(there.rglob("*.*")) and not (tmp_path / "its_own").exists()
    batches = [p.name for p in there.iterdir() if p.is_dir() and not p.name.startswith("_")]
    assert batches == ["10_refs"]  # a repeat folder, as Load Image-Text (from Folder) reads
