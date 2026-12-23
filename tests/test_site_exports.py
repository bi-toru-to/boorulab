"""A site's export list: what its profile says of it, how an entry is read, and the plan
of what a workspace lacks (``boorulab db download --dry-run``)."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from boorulab.api.site_exports import (
    ExportListing,
    list_exports,
    plan_exports,
    read_listing,
    what_a_database_holds,
)
from boorulab.db.common import POSTS_BUILD_ROOM
from boorulab.db.resolve import find_export
from boorulab.errors import ApiError, ConfigError, NotEnoughSpaceError
from boorulab.sites import BUILD_FIELDS, DANBOORU, E621, ExportList, Site

from .fake_api import ApiServer, FakeApi, local_site

#: e621's list as it read on 2026-12-18.
LISTED = json.loads(
    (Path(__file__).parent / "data" / "e621_db_exports.json").read_text(encoding="utf-8")
)
#: The tables of that list that e621's profile reads, with no extension enabled.
READ = {"posts", "tags", "pools", "tag_aliases", "tag_implications", "artists", "wiki_pages"}


@pytest.fixture
def server():
    with ApiServer(FakeApi()) as api:
        yield api


@pytest.fixture(autouse=True)
def no_stored_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)


def entry(**changes) -> dict:
    """The list's posts entry, with some fields changed."""
    posts = next(e for e in LISTED if e["name"] == "posts")
    return {**posts, **changes}


def listing() -> ExportListing:
    return read_listing(E621, LISTED)


# ------------------------------------------------------------------- the profile


def test_the_export_list_is_no_part_of_what_a_build_reads():
    """A database built before e621 named its list is not marked as built from another
    profile."""
    assert "export_list" not in BUILD_FIELDS
    assert E621.export_list is not None
    assert E621.replace(export_list=None).fingerprint() == E621.fingerprint()


def test_the_export_list_survives_a_site_file():
    assert Site.from_json(E621.to_json()).export_list == E621.export_list
    assert E621.describe()["export_list"] == {
        "path": "/db_exports.json",
        "hosts": ["static1.e621.net"],
    }
    assert DANBOORU.describe()["export_list"] is None


def test_an_export_list_needs_exports_and_an_api():
    with pytest.raises(ValidationError, match="export_list"):
        E621.replace(api=None)
    with pytest.raises(ValidationError, match="export_list"):
        DANBOORU.replace(export_list={"path": "/db_exports.json"})


@pytest.mark.parametrize(
    "path", ["db_exports.json", "http://example.com/list.json", "//example.com/x", "ftp://x/y"]
)
def test_a_list_is_a_path_or_an_https_address(path):
    with pytest.raises(ValidationError, match="path"):
        ExportList(path=path)


def test_a_list_may_be_a_whole_address():
    assert ExportList(path="https://example.com/list.json").path == "https://example.com/list.json"
    assert ExportList(path="http://127.0.0.1:8000/list.json")  # the tests' stand-in


@pytest.mark.parametrize("host", ["https://static1.e621.net", "a/b", "user@host", ""])
def test_hosts_are_host_names(host):
    with pytest.raises(ValidationError, match="hosts"):
        ExportList(path="/x", hosts=(host,))


# ---------------------------------------------------------------- reading the list


def test_only_tables_the_profile_reads_are_taken():
    found = listing()
    assert set(found.exports) == READ
    assert found.refused == {}
    # Listed, and never fetched: one of them is 10 GB.
    assert found.unread == ("bulk_update_requests", "notes", "post_replacements", "post_versions")


def test_a_file_is_named_for_its_table_and_the_sites_own_date():
    posts = listing().exports["posts"]
    # 23:50 at -05:00 on the 17th is already the 18th in UTC: the date is the site's.
    assert posts.updated == "2026-12-17T23:50:49.512-05:00"
    assert posts.file_name == "posts-2026-12-17.csv.gz"
    assert posts.size == 2023916173
    assert posts.checksum == "43d15b5080b02b917ed4d3e8979d3fac8d28bcf8d507c5de1266d908e5fca893"
    assert posts.url == "https://static1.e621.net/data/db_export/posts.csv.gz"


def test_the_name_a_list_gives_a_file_is_never_used():
    found = read_listing(E621, [entry(file_name="../../outside.exe")])
    assert found.exports["posts"].file_name == "posts-2026-12-17.csv.gz"
    # A table name that is no table of the profile is not a file to fetch.
    assert read_listing(E621, [entry(name="../posts")]).exports == {}


FILES_HOST = "static1.e621.net"


@pytest.mark.parametrize(
    "changes, why",
    [
        ({"url": "http://static1.e621.net/data/db_export/posts.csv.gz"}, "not https"),
        ({"url": "https://elsewhere.example/posts.csv.gz"}, "elsewhere.example"),
        ({"url": "https://static1.e621.net.example/posts.csv.gz"}, "static1.e621.net.example"),
        # A name and a password before a host the profile allows (the host is put in here so the
        # address does not read as someone's email to the check of what is published).
        ({"url": f"https://user:pw@{FILES_HOST}/posts.csv.gz"}, "login"),
        ({"url": ""}, "no address"),
        ({"url": None}, "no address"),
        ({"file_size": -1}, "size"),
        ({"file_size": "2 GB"}, "size"),
        ({"file_size": True}, "size"),
        ({"checksum": "43d15b"}, "checksum"),
        ({"checksum": "z" * 64}, "checksum"),
        ({"updated_at": "yesterday"}, "time"),
        ({"updated_at": 20261217}, "time"),
    ],
)
def test_an_entry_that_does_not_read_is_refused(changes, why):
    found = read_listing(E621, [entry(**changes)])
    assert found.exports == {}
    assert why in found.refused["posts"]


def test_an_entry_may_leave_out_what_the_site_does_not_say():
    bare = {"name": "posts", "url": "https://e621.net/data/posts.csv.gz"}  # the list's own host
    posts = read_listing(E621, [bare], today="2026-12-19").exports["posts"]
    assert (posts.size, posts.checksum, posts.updated) == (None, None, None)
    assert posts.file_name == "posts-2026-12-19.csv.gz"


def test_a_table_listed_twice_is_taken_once():
    found = read_listing(E621, [entry(), entry(file_size=1)])
    assert found.exports["posts"].size == 2023916173


@pytest.mark.parametrize("answer", [{"error": "no"}, "text", None, 3])
def test_an_answer_that_is_no_list_is_an_error(answer):
    with pytest.raises(ApiError, match="export list"):
        read_listing(E621, answer)


def test_a_list_inside_the_answer_is_found_by_its_path():
    site = E621.replace(export_list={"path": "/x.json", "items": "data.files", "hosts": ()})
    found = read_listing(
        site, {"data": {"files": [{"name": "tags", "url": "https://e621.net/tags.csv.gz"}]}}
    )
    assert set(found.exports) == {"tags"}


# ---------------------------------------------------------------- asking the site


def test_the_list_is_asked_once_and_without_the_key(server, tmp_path):
    """A list of public files has no use for a key, so none is sent, even when one is
    stored for the site."""
    from boorulab.credentials import save_credentials

    site = local_site(E621, server.base)
    save_credentials("e621", server.login, server.api_key, store="file")
    server.answer_next.append(LISTED)
    found = list_exports(site)
    assert set(found.exports) == READ
    assert found.address == server.base + "/db_exports.json"
    assert [r[1] for r in server.requests] == ["/db_exports.json"]
    headers = {k.lower(): v for k, v in server.requests[0][3].items()}
    assert "authorization" not in headers
    assert headers["user-agent"].startswith("boorulab/")
    assert server.login not in headers["user-agent"]


def test_a_site_with_no_list_says_which_sites_have_one():
    with pytest.raises(ConfigError, match="lists no export files.*e621.*api fetch --site danbooru"):
        list_exports(DANBOORU)


# ---------------------------------------------------------------------- the plan


def test_a_new_workspace_lacks_every_file(tmp_path):
    plan = plan_exports(tmp_path / "ws", E621, listing=listing())
    assert {f.remote.table for f in plan.files} == READ
    assert all(not f.present for f in plan.files)
    assert all(f.target.parent == (tmp_path / "ws").resolve() for f in plan.files)
    assert plan.download_bytes == sum(e["file_size"] for e in LISTED if e["name"] in READ)
    assert plan.date == "2026-12-17"
    assert plan.build_bytes == 0 and plan.needed == plan.download_bytes
    assert not plan.mixed_dates


def test_tables_narrow_the_plan(tmp_path):
    plan = plan_exports(tmp_path, E621, tables=["tags", "posts", "tags"], listing=listing())
    assert [f.remote.table for f in plan.files] == ["tags", "posts"]
    with pytest.raises(ConfigError, match="no export of post_versions"):
        plan_exports(tmp_path, E621, tables=["posts", "post_versions"], listing=listing())


def test_a_file_already_here_is_not_downloaded_again(tmp_path):
    found = listing()
    tags = found.exports["tags"]
    (tmp_path / tags.file_name).write_bytes(b"x" * 10)
    sized = dataclasses.replace(
        found, exports={**found.exports, "tags": dataclasses.replace(tags, size=10)}
    )
    plan = plan_exports(tmp_path, E621, tables=["tags"], listing=sized)
    assert plan.files[0].present and plan.to_fetch == () and plan.download_bytes == 0
    assert "nothing to download" in "\n".join(plan.lines())
    # The same name with another size is not the file: the site wrote it again.
    plan = plan_exports(tmp_path, E621, tables=["tags"], listing=found)
    assert not plan.files[0].present


def test_a_file_downloaded_by_hand_under_the_sites_name_counts(tmp_path):
    """e621's export page serves posts.csv.gz, with no date: one of exactly the listed
    size is the listed file."""
    found = listing()
    tags = dataclasses.replace(found.exports["tags"], size=10)
    (tmp_path / "samples").mkdir()
    by_hand = tmp_path / "samples" / "tags.csv.gz"
    by_hand.write_bytes(b"x" * 10)
    plan = plan_exports(
        tmp_path, E621, tables=["tags"], listing=dataclasses.replace(found, exports={"tags": tags})
    )
    assert plan.files[0].present and plan.files[0].target == by_hand.resolve()


def test_a_new_file_goes_beside_the_tables_export(tmp_path):
    """The build reads the first folder that has an export of a table: a newer file
    put elsewhere would be passed over."""
    (tmp_path / "samples").mkdir()
    (tmp_path / "samples" / "posts-2026-10-16.csv.gz").write_bytes(b"old")
    plan = plan_exports(tmp_path, E621, tables=["posts", "tags"], listing=listing())
    targets = {f.remote.table: f.target for f in plan.files}
    assert targets["posts"] == (tmp_path / "samples" / "posts-2026-12-17.csv.gz").resolve()
    assert targets["tags"] == (tmp_path / "tags-2026-12-17.csv.gz").resolve()


def test_posts_already_here_ask_no_room_for_a_build(tmp_path):
    """A newer tags file is not refused for want of the room a posts build takes."""
    found = listing()
    posts = found.exports["posts"]
    (tmp_path / posts.file_name).write_bytes(b"x" * 10)
    sized = dataclasses.replace(
        found, exports={**found.exports, "posts": dataclasses.replace(posts, size=10)}
    )
    plan = plan_exports(tmp_path, E621, listing=sized, build=True)
    assert plan.build_bytes == 0 and plan.needed == plan.download_bytes > 0


def test_a_build_needs_room_of_its_own(tmp_path):
    plan = plan_exports(tmp_path, E621, listing=listing(), build=True)
    assert plan.build_bytes == int(2023916173 * POSTS_BUILD_ROOM)
    assert plan.needed == plan.download_bytes + plan.build_bytes
    short = dataclasses.replace(plan, free=plan.needed - 1)
    with pytest.raises(NotEnoughSpaceError) as caught:
        short.require_space()
    assert caught.value.needed == plan.needed and caught.value.free == plan.needed - 1
    dataclasses.replace(plan, free=plan.needed).require_space()
    assert "NOT ENOUGH SPACE" in "\n".join(short.lines())


def test_what_an_earlier_try_saved_asks_no_room_again(tmp_path):
    """A download carried on needs room for the rest of the file only: the part an
    earlier try saved has its room already, and gives it back if it is dropped."""
    fresh = plan_exports(tmp_path, E621, listing=listing(), build=True)
    posts = next(f for f in fresh.files if f.remote.table == "posts")
    assert fresh.saved_bytes == 0 and posts.saved == 0

    part = posts.target.with_name(posts.target.name + ".part")
    with open(part, "wb") as handle:
        handle.truncate(1_500_000_000)  # a sparse file: the size, with nothing written
    plan = plan_exports(tmp_path, E621, listing=listing(), build=True)
    assert plan.saved_bytes == 1_500_000_000 and plan.download_bytes == fresh.download_bytes
    assert plan.needed == fresh.needed - 1_500_000_000
    assert plan.as_dict()["saved_bytes"] == 1_500_000_000
    assert "saved by an earlier try" in "\n".join(plan.lines())
    # The room that was not enough for the whole file is enough for the rest of it.
    dataclasses.replace(plan, free=plan.needed).require_space()
    with pytest.raises(NotEnoughSpaceError):
        dataclasses.replace(fresh, free=plan.needed).require_space()


def test_the_plan_says_what_is_missing_refused_and_of_another_day(tmp_path):
    entries = [
        entry(),
        {
            **next(e for e in LISTED if e["name"] == "tags"),
            "updated_at": "2026-12-16T23:51:06-05:00",
        },
        {**next(e for e in LISTED if e["name"] == "pools"), "url": "https://elsewhere.example/p"},
    ]
    plan = plan_exports(
        tmp_path,
        E621,
        tables=["posts", "tags", "pools", "tag_aliases"],
        listing=read_listing(E621, entries),
    )
    assert plan.mixed_dates and plan.missing == ("tag_aliases",)
    assert "elsewhere.example" in plan.refused["pools"]
    text = "\n".join(plan.lines())
    assert "different days" in text and "not in the list" in text and "refused" in text


def test_the_plan_says_what_a_database_holds(tmp_path):
    plan = plan_exports(tmp_path, E621, listing=listing())
    lines = plan.lines()
    assert lines[-1] == what_a_database_holds("2026-12-17")
    assert "as they were on 2026-12-17" in lines[-1] and "no images or videos" in lines[-1]
    text = "\n".join(lines)
    assert "of export files" in text  # a size is never bare beside a site's name
    assert "https://static1.e621.net/data/db_export/posts.csv.gz" in text
    assert "read by nothing here: " in text and "post_versions" in text
    assert plan.as_dict()["holds"] == lines[-1]
    json.dumps(plan.as_dict())  # plain data


def test_the_site_is_the_one_the_database_was_built_from(tmp_path):
    """With no site named: a workspace with no database is the default site's."""
    plan = plan_exports(tmp_path, listing=listing())
    assert plan.site == "e621"


# ------------------------------------------------- the build's choice among exports


def test_the_newest_export_by_the_date_in_its_name(tmp_path):
    for name in ("posts-2026-10-16.csv.gz", "posts-2026-12-17.csv.gz", "posts-2026-11-03.csv.gz"):
        (tmp_path / name).write_bytes(b"x")
    os.utime(tmp_path / "posts-2026-10-16.csv.gz", (2_000_000_000, 2_000_000_000))
    assert find_export(tmp_path, "posts").path.name == "posts-2026-12-17.csv.gz"


def test_an_undated_export_is_placed_by_when_it_was_written(tmp_path):
    """e621's export page names its files without a date. A newer one downloaded by
    hand is not passed over for an older dated one, nor the other way about."""
    dated, undated = tmp_path / "posts-2026-10-16.csv.gz", tmp_path / "posts.csv.gz"
    dated.write_bytes(b"x")
    undated.write_bytes(b"x")
    os.utime(dated, (1_790_000_000, 1_790_000_000))
    os.utime(undated, (1_795_000_000, 1_795_000_000))
    assert find_export(tmp_path, "posts").path == undated
    os.utime(dated, (1_799_000_000, 1_799_000_000))
    assert find_export(tmp_path, "posts").path == dated


# ------------------------------------------------------------------ the command


@pytest.fixture
def listbooru(server):
    """A registered site with e621's export list, reached at the fake server."""
    from boorulab.sites import SITES, register_site

    site = local_site(E621, server.base).replace(name="listbooru", title="Listbooru")
    register_site(site, replace=True)
    yield site
    SITES.discard("listbooru")


def test_cli_dry_run_prints_the_plan_and_downloads_nothing(server, listbooru, tmp_path, capsys):
    from boorulab.__main__ import main

    server.answer_next.append(LISTED)
    root = tmp_path / "ws"
    assert main(["db", "download", "--root", str(root), "--site", "listbooru", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "posts-2026-12-17.csv.gz" in out and "to download" in out
    assert "no images or videos" in out
    assert len(server.requests) == 1  # the list, and no file
    assert not root.exists()

    server.answer_next.append(LISTED)
    args = ["db", "download", "--root", str(root), "--site", "listbooru", "--dry-run"]
    assert main([*args, "--json", "--tables", "posts,tags", "--build"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert [f["table"] for f in plan["files"]] == ["posts", "tags"]
    assert plan["build_bytes"] == int(2023916173 * POSTS_BUILD_ROOM)


def test_cli_says_when_a_site_lists_no_exports(tmp_path, capsys):
    from boorulab.__main__ import main

    assert main(["db", "download", "--root", str(tmp_path), "--site", "danbooru", "--dry-run"]) == 2
    assert "lists no export files" in capsys.readouterr().err
