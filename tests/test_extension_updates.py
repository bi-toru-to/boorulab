"""Whether newer versions of the installed extensions are out
(:mod:`boorulab.extension_updates`): each asked of the repository its manifest names, by
the tags its releases carry, one request a repository; nothing downloaded, nothing
installed. A local server stands in for GitHub; nothing here reaches the network."""

from __future__ import annotations

import http.server
import json
import re
import threading
import urllib.parse
from pathlib import Path

import pytest

from boorulab import extension_updates, updates
from boorulab.extension_updates import STATUSES, check, read_tag, repository_of
from boorulab.extensions import Extension, load_extensions

THINGS = "https://github.com/someone/things"


class GitHub:
    """GitHub's list of a repository's releases, served on 127.0.0.1."""

    def __init__(self) -> None:
        #: A repository's answer; "stalls" and "breaks" for one that never comes whole.
        self.releases: dict[str, list[dict] | dict | str] = {}
        self.closing = threading.Event()
        self.asked: list[str] = []
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def release(self, tag: str, **more) -> dict:
        return {
            "tag_name": tag,
            "html_url": f"{self.base}/page/{tag}",
            "assets": [
                {"name": "SHA256SUMS", "browser_download_url": f"{self.base}/file/{tag}/sums"}
            ],
            **more,
        }

    def _handler(self):
        github = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                github.asked.append(self.path)
                parts = url.path.strip("/").split("/")
                found = github.releases.get("/".join(parts[1:3]).lower())  # as GitHub
                if parts[0] != "repos" or parts[3:] != ["releases"] or found is None:
                    self.send_error(404)
                    return
                if found == "stalls":
                    self.send_response(200)
                    self.send_header("Content-Length", "100")
                    self.end_headers()
                    github.closing.wait(30)
                    return
                if found == "breaks":
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.write(b"not a chunk\r\n")
                    return
                query = urllib.parse.parse_qs(url.query)
                size, page = int(query["per_page"][0]), int(query["page"][0])
                if isinstance(found, list):
                    found = found[(page - 1) * size : page * size]
                body = json.dumps(found).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def __enter__(self) -> GitHub:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self.closing.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def github(monkeypatch):
    with GitHub() as served:
        monkeypatch.setattr(extension_updates, "API", served.base)
        yield served


def ext(ext_id: str, version: str = "1.0.0", repository: str = THINGS, **more) -> Extension:
    return Extension(id=ext_id, source="a test", version=version, repository=repository, **more)


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {row["id"]: row for row in rows}


def test_each_extension_is_checked_by_its_own_tags_with_one_request_a_repository(github):
    github.releases["someone/things"] = [
        github.release("alpha-v1.0.1"),
        github.release("alpha-v1.2.0"),  # the highest, wherever it is listed
        github.release("alpha-v1.10.0", draft=True),
        github.release("alpha-v2.0.0", prerelease=True),
        github.release("beta-v1.0.0"),
        github.release("nightly"),
        github.release("v9.9.9"),  # not anyone's here: the others are tagged by name
    ]
    rows = by_id(check([ext("alpha"), ext("beta"), ext("gamma"), ext("alpha_more", "0.1.0")]))

    assert len(github.asked) == 1 and "per_page=100" in github.asked[0]
    alpha = rows["alpha"]
    assert (alpha["status"], alpha["latest"], alpha["newer"]) == ("newer", "1.2.0", True)
    assert alpha["tag"] == "alpha-v1.2.0" and alpha["page"] == f"{github.base}/page/alpha-v1.2.0"
    assert alpha["files"] == {"SHA256SUMS": f"{github.base}/file/alpha-v1.2.0/sums"}
    assert (rows["beta"]["status"], rows["beta"]["newer"]) == ("current", False)
    for name in ("gamma", "alpha_more"):
        assert (rows[name]["status"], rows[name]["latest"]) == ("unreleased", None)
    assert all(row["status"] in STATUSES for row in rows.values())


def test_a_repository_of_one_extension_tags_its_releases_plainly(github):
    github.releases["someone/things"] = [github.release("v1.1.0"), github.release("v1.0.0")]
    github.releases["someone/older"] = [github.release("v0.9.0")]
    rows = by_id(
        check([ext("alpha"), ext("beta", "1.0.0", "https://github.com/Someone/Older.git/")])
    )
    assert (rows["alpha"]["status"], rows["alpha"]["latest"]) == ("newer", "1.1.0")
    # Installed from its repository ahead of a release: nothing is newer.
    assert (rows["beta"]["status"], rows["beta"]["latest"]) == ("current", "0.9.0")


def test_what_cannot_be_checked_says_why_and_asks_nothing(github):
    rows = by_id(
        check(
            [
                ext("silent", repository=""),
                ext("off", "", "", enabled=False),
                ext("elsewhere", repository="https://gitlab.com/someone/things"),
                ext("plain_http", repository="http://github.com/someone/things"),
                ext("a_folder", repository="https://github.com/someone/things/tree/main"),
                ext("upward", repository="https://github.com/someone/.."),
                ext("other_host", repository="https://github.com.example.org/someone/things"),
            ]
        )
    )
    assert github.asked == []
    assert rows["silent"]["status"] == "no_repository" and rows["off"]["status"] == "off"
    for name in ("elsewhere", "plain_http", "a_folder", "upward", "other_host"):
        assert rows[name]["status"] == "unsupported", name
    assert repository_of("https://github.com/bi-toru-to/boorulab-extensions") == (
        "bi-toru-to",
        "boorulab-extensions",
    )
    assert read_tag("checksums-v1.2.0") == ("checksums", "1.2.0")
    assert read_tag("v1.2.0") == (None, "1.2.0") and read_tag("1.2.0") is None


def test_a_version_that_is_not_three_numbers_is_shown_the_latest_not_compared(github):
    github.releases["someone/things"] = [github.release("alpha-v1.2.0")]
    (row,) = check([ext("alpha", "1.0")])
    assert (row["status"], row["latest"], row["newer"]) == ("unreadable", "1.2.0", False)


def test_a_repository_that_cannot_be_asked_leaves_the_others_checked(github):
    github.releases["someone/things"] = [github.release("alpha-v1.0.0")]
    rows = by_id(
        check(
            [
                ext("gone", repository="https://github.com/someone/gone"),
                ext("gone_too", repository="https://github.com/someone/gone"),
                ext("alpha"),
            ]
        )
    )
    assert rows["gone"]["status"] == rows["gone_too"]["status"] == "error"
    assert "no repository someone/gone" in rows["gone"]["error"]
    assert rows["alpha"]["status"] == "current"
    assert len(github.asked) == 2  # the missing one asked once, not once an extension


@pytest.mark.parametrize("how", ["stalls", "breaks"])
def test_an_answer_that_never_comes_whole_leaves_the_others_checked(github, monkeypatch, how):
    """The connection was made, then stopped: as much that repository's error as one
    refused, not the end of the check."""
    monkeypatch.setattr(updates, "_TIMEOUT", 0.5)
    github.releases["someone/cut"] = how
    github.releases["someone/things"] = [github.release("alpha-v1.2.0")]
    rows = by_id(check([ext("cut", repository="https://github.com/someone/cut"), ext("alpha")]))
    assert rows["cut"]["status"] == "error"
    assert "couldn't reach" in rows["cut"]["error"] and "someone/cut" in rows["cut"]["error"]
    assert rows["alpha"]["status"] == "newer"


def test_one_that_failed_to_load_is_not_said_to_name_no_repository(github, tmp_path):
    """Its manifest may name one: it was never read."""
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "alpha.py").write_text(
        f'BOORULAB_EXTENSION = {{"repository": "{THINGS}"}}\nimport no_such_module\n',
        encoding="utf-8",
    )
    (row,) = check(load_extensions(directory=folder, entry_points=False))
    assert row["status"] == "not_loaded" and github.asked == []


def test_every_status_has_its_words_in_the_app_and_the_command_line():
    from boorulab.cli_update import _SAYS

    assert set(_SAYS) == set(STATUSES) - {"newer"}
    script = Path(extension_updates.__file__).parent / "gui" / "static" / "js" / "dialogs.js"
    words = script.read_text(encoding="utf-8").split("function versionNews", 1)[1]
    words = words.split("\nfunction ", 1)[0]
    # An error is shown in its own words: the switch's default.
    assert set(re.findall(r'case "(\w+)": return', words)) == set(STATUSES) - {"error"}


def test_an_answer_that_is_not_a_list_of_releases_is_an_error(github):
    github.releases["someone/things"] = {"message": "something else"}
    (row,) = check([ext("alpha")])
    assert row["status"] == "error" and "list of releases" in row["error"]


def test_only_pages_and_files_on_githubs_own_addresses_are_passed_on(github):
    github.releases["someone/things"] = [
        {
            "tag_name": "alpha-v1.2.0",
            "html_url": "https://example.org/get-it-here",
            "assets": [
                {"name": "a.whl", "browser_download_url": "https://example.org/a.whl"},
                {"name": "b.whl", "browser_download_url": f"{github.base}/b.whl"},
                {"name": "c.whl"},
                "not an asset",
            ],
        }
    ]
    (row,) = check([ext("alpha")])
    assert row["status"] == "newer" and row["page"] is None
    assert row["files"] == {"b.whl": f"{github.base}/b.whl"}


def test_a_long_list_of_releases_is_read_to_its_end_but_not_for_ever(github, monkeypatch):
    monkeypatch.setattr(extension_updates, "PER_PAGE", 2)
    monkeypatch.setattr(extension_updates, "MAX_PAGES", 3)
    others = [github.release(f"other-v1.0.{n}") for n in range(4)]
    github.releases["someone/things"] = [*others, github.release("alpha-v1.5.0")]
    (row,) = check([ext("alpha")])
    assert row["latest"] == "1.5.0" and len(github.asked) == 3

    github.asked.clear()
    github.releases["someone/things"] = [*others, *others, github.release("alpha-v1.5.0")]
    (row,) = check([ext("alpha")])
    assert row["status"] == "unreleased" and len(github.asked) == 3


def test_an_extension_says_where_it_is_published_in_its_manifest(tmp_path):
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "alpha.py").write_text(
        f'BOORULAB_EXTENSION = {{"version": "1.0.0", "repository": " {THINGS} "}}\n',
        encoding="utf-8",
    )
    (folder / "beta.py").write_text("", encoding="utf-8")
    alpha, beta = load_extensions(directory=folder, entry_points=False)
    assert alpha.repository == THINGS and alpha.as_dict()["repository"] == THINGS
    assert beta.repository == "" and beta.as_dict()["repository"] == ""


def test_the_app_and_the_command_line_ask_for_the_installed_ones(
    github, tmp_path, monkeypatch, capsys
):
    from boorulab import cli_app
    from boorulab.__main__ import main
    from boorulab.service import Service

    github.releases["someone/things"] = [github.release("alpha-v1.2.0")]
    installed = [ext("alpha", name="Alpha things"), ext("beta"), ext("silent", repository="")]

    service = Service({}, config_dir=tmp_path / "config")
    try:
        service.extensions = installed
        rows = by_id(service.call("extensions_check", {})["extensions"])
    finally:
        service.close()
    assert rows["alpha"]["name"] == "Alpha things" and rows["alpha"]["latest"] == "1.2.0"
    assert [rows[name]["status"] for name in ("alpha", "beta", "silent")] == [
        "newer",
        "unreleased",
        "no_repository",
    ]

    monkeypatch.setattr(cli_app, "_configured", installed)
    assert main(["update", "--extensions"]) == 0
    out = capsys.readouterr().out
    assert f"alpha 1.0.0: 1.2.0 is out -- {github.base}/page/alpha-v1.2.0" in out
    assert "beta 1.0.0: no release of it where it is published" in out
    assert "silent 1.0.0: doesn't say where it is published" in out
    assert "1 can be updated" in out

    asked = len(github.asked)
    assert main(["--no-extensions", "update", "--extensions"]) == 0
    assert "--no-extensions" in capsys.readouterr().out and len(github.asked) == asked
    monkeypatch.setattr(cli_app, "_configured", [])
    assert main(["update", "--extensions"]) == 0
    assert "No extensions are installed." in capsys.readouterr().out
