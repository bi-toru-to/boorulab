"""Post lists: files of ids or md5s that a search names (``list:``, ``-list:``).

What matters: a list filters as its entries say; a linked file is read in place; and
editing a list changes the next search even though searches are cached -- the cache is
keyed on the file's last change.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

from boorulab import Query, Workspace, syntax
from boorulab.db import build_database
from boorulab.errors import ConfigError
from boorulab.lists import PostLists, read_list

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    root = tmp_path_factory.mktemp("lists_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


@pytest.fixture()
def lists(tmp_path, monkeypatch):
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    return PostLists()


def test_a_list_is_made_from_the_files_in_a_folder(tmp_path, lists):
    """Each file's md5, once: what a save writes beside the pictures, hidden files and
    unfinished transfers are not posts. Made again, it holds what the folder holds now;
    a linked list is someone else's file and is not rewritten."""
    import hashlib

    from boorulab.filehash import files_in

    folder = tmp_path / "saved"
    (folder / "sub").mkdir(parents=True)
    for rel, data in (
        ("1.png", b"one"),
        ("dup.png", b"one"),
        ("sub/2.jpg", b"two"),
        ("1.txt", b"x"),
        ("3.png.part", b"x"),
        ("3.png.p0", b"x"),
        (".hidden.png", b"x"),
        (".cache/t.webp", b"x"),
        ("_reports/run.json", b"x"),
    ):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(data)
    paths = files_in(folder)
    assert [p.relative_to(folder).as_posix() for p in paths] == ["1.png", "dup.png", "sub/2.jpg"]
    assert files_in(folder, recursive=False) == paths[:2]
    md5 = {data: hashlib.md5(data).hexdigest() for data in (b"one", b"two")}
    assert lists.from_files("on disk", paths) == {"files": 3, "unreadable": 0, "count": 2}
    assert read_list("on disk") == (md5[b"one"], md5[b"two"])
    (folder / "sub" / "2.jpg").unlink()
    lists.from_files("on disk", files_in(folder))
    assert read_list("on disk") == (md5[b"one"],)
    kept = tmp_path / "theirs.txt"
    kept.write_text("5\n", encoding="utf-8")
    lists.link("theirs", kept)
    with pytest.raises(ConfigError, match="kept elsewhere"):
        lists.from_files("theirs", paths)
    assert kept.read_text(encoding="utf-8") == "5\n"


def test_a_list_is_read_line_by_line(lists):
    lists.add("keep", [3, "1", 3])
    path = lists.folder / "keep.txt"
    path.write_text(path.read_text() + "# a comment\n\n7  # after an entry\n", encoding="utf-8")
    assert read_list("keep") == ("3", "1", "7")
    assert lists.names()[0]["count"] == 3


def test_lists_filter_a_search(ws, lists):
    ids = ws.page(Query(sort_by="id_asc"), 0, 3).posts.ids()
    lists.add("picked", ids[:2])
    every = ws.count(Query())
    assert ws.count(Query(in_lists=("picked",))) == 2
    assert ws.count(Query(not_in_lists=("picked",))) == every - 2
    assert syntax.parse("list:picked -list:other").query == {
        "in_lists": ("picked",),
        "not_in_lists": ("other",),
    }


def test_a_name_with_spaces_is_quoted_in_the_search_text(ws, lists):
    ids = ws.page(Query(sort_by="id_asc"), 0, 2).posts.ids()
    lists.add("my post list", ids)
    text = syntax.format(Query(in_lists=("my post list",), not_in_lists=("other",)))
    assert text == 'list:"my post list" -list:other'
    parsed = syntax.parse(text).query
    assert parsed == {"in_lists": ("my post list",), "not_in_lists": ("other",)}
    assert ws.count(Query(in_lists=("my post list",))) == 2


def test_editing_a_list_changes_the_next_search(ws, lists):
    ids = ws.page(Query(sort_by="id_asc"), 0, 3).posts.ids()
    lists.add("grow", ids[:1])
    query = Query(in_lists=("grow",))
    assert ws.count(query) == 1
    time.sleep(0.02)  # a later modification time, even on a coarse clock
    lists.add("grow", ids[1:3])
    assert ws.count(Query(in_lists=("grow",))) == 3


def test_a_linked_file_is_read_in_place(ws, lists, tmp_path):
    outside = tmp_path / "elsewhere.txt"
    first = ws.page(Query(sort_by="id_asc"), 0, 1).posts
    outside.write_text(first.md5s()[0] + "\n", encoding="utf-8")
    lists.link("linked", outside)
    assert ws.count(Query(in_lists=("linked",))) == 1
    assert lists.names()[0]["linked"] is True
    assert ws.count(Query(in_lists=(str(outside),))) == 1  # a path works too
    lists.delete("linked")
    assert outside.exists()


def test_a_missing_list_says_so(ws, lists):
    with pytest.raises(ConfigError, match="no post list 'nothing'"):
        ws.count(Query(in_lists=("nothing",)))


def test_bad_names_are_refused(lists):
    for name in ("../up", "a/b", "x.txt", ""):
        with pytest.raises(ConfigError):
            lists.add(name, [1])


def test_the_file_dialog_answers_a_path_or_none(monkeypatch):
    import subprocess

    from boorulab.service import pick

    answers = []

    def run(command, env=None):
        code, out = answers.pop(0)
        return subprocess.CompletedProcess(command, code, out.encode("utf-8"), b"")

    monkeypatch.setattr(pick, "_run", run)
    answers[:] = [(0, "C:/data/my ids.txt\n")]
    assert pick.pick_file() == os.path.normpath("C:/data/my ids.txt")
    answers[:] = [(0, "")]
    assert pick.pick_file() is None  # cancelled
    # No tkinter, no other tool: the page is told to type the path.
    monkeypatch.setattr(pick, "_dialogs", lambda title, kind: [[sys.executable, title, kind]])
    answers[:] = [(1, "")]
    with pytest.raises(ConfigError, match="type the file's whole path"):
        pick.pick_file()
    # One dialog at a time.
    pick._ONE.acquire()
    try:
        with pytest.raises(ConfigError, match="already open"):
            pick.pick_file()
    finally:
        pick._ONE.release()


def test_macos_asks_with_its_own_dialog_first(monkeypatch):
    """tkinter's opens in another Space while the browser fills the screen: out of sight,
    with its request waiting. It is still there for where AppleScript can't show one."""
    import subprocess

    from boorulab.service import pick

    ran, answers = [], []

    def run(command, env=None):
        ran.append(command[0])
        code, out = answers.pop(0)
        return subprocess.CompletedProcess(command, code, out.encode("utf-8"), b"")

    monkeypatch.setattr(pick, "_run", run)
    monkeypatch.setattr(pick.sys, "platform", "darwin")
    title = 'Folder" & (do shell script "id") & "'
    script = pick._dialogs(title, "folder")[0]
    assert script[-1] == title and not any(title in part for part in script[:-1])

    answers[:] = [(0, "/Users/me/森 pics/\n")]
    assert pick.pick_folder() == os.path.normpath("/Users/me/森 pics")
    answers[:] = [(0, "\n")]
    assert pick.pick_folder() is None  # cancelled: tkinter's isn't shown after it
    assert ran == ["osascript", "osascript"]
    answers[:] = [(1, ""), (0, "/Users/me/ids.txt")]
    assert pick.pick_file() == os.path.normpath("/Users/me/ids.txt")
    assert ran[2:] == ["osascript", sys.executable]


@pytest.mark.parametrize("kind", ["folder", "file"])
def test_macos_dialogs_script_answers_a_cancel_with_nothing(kind):
    """AppleScript ends a cancelled dialog in error -128. Let through, it would read as a
    dialog that could not open, and tkinter's would open after the person's Cancel."""
    from boorulab.service import pick

    lines = pick._applescript("Choose", kind)[2:-1:2]
    asks = lines.index(f"return POSIX path of (choose {kind} with prompt (item 1 of argv))")
    assert lines[asks - 1 :] == ["try", lines[asks], "on error number -128", 'return ""'] + [
        "end try",
        "end run",
    ]


@pytest.mark.skipif(sys.platform != "darwin", reason="AppleScript is macOS's own")
@pytest.mark.parametrize("kind", ["folder", "file"])
def test_macos_runs_the_dialogs_script(kind, tmp_path):
    """macOS's own word on the script: it can be read, and with something else done where it
    asks, the title comes in whole, Cancel's error ends it with nothing said, and any other
    is an error."""
    import subprocess

    from boorulab.service import pick

    title = 'Choose "one" & 森'
    command = pick._applescript(title, kind)
    compiled = ["osacompile", "-o", str(tmp_path / "dialog.scpt"), *command[1:-1]]
    assert subprocess.run(compiled, capture_output=True).returncode == 0  # noqa: S603

    def end(instead):
        line = f"return POSIX path of (choose {kind} with prompt (item 1 of argv))"
        assert line in command
        script = [instead if part == line else part for part in command]
        done = subprocess.run(script, capture_output=True, encoding="utf-8")  # noqa: S603
        return done.returncode, done.stdout.strip()

    assert end("return item 1 of argv") == (0, title)
    assert end("error number -128") == (0, "")
    assert end("error number -1712") == (1, "")


def test_a_cancelled_desktop_dialog_is_not_a_missing_one(monkeypatch):
    """zenity and kdialog end in an error when the person cancels."""
    import subprocess

    from boorulab.service import pick

    monkeypatch.setattr(pick, "_dialogs", lambda title, kind: [["zenity"], ["kdialog"]])
    monkeypatch.setattr(
        pick, "_run", lambda command, env=None: subprocess.CompletedProcess(command, 1, b"", b"")
    )
    assert pick.pick_folder() is None


def test_a_dialog_left_unanswered_is_not_taken_for_a_cancel(monkeypatch):
    import subprocess

    from boorulab.service import pick

    def run(command, env=None):
        raise subprocess.TimeoutExpired(command, pick.TIMEOUT)

    monkeypatch.setattr(pick, "_run", run)
    with pytest.raises(ConfigError, match="had no answer for 15 minutes"):
        pick.pick_folder()
    assert pick._ONE.acquire(blocking=False)  # and the next dialog may open
    pick._ONE.release()


def _unanswered_dialog(monkeypatch):
    """Open a stand-in for the system's folder dialog that nobody answers (it would
    give a path after a minute), in a thread; return the thread and its answer."""
    import threading
    import time

    from boorulab.service import pick

    late = "import sys, time; time.sleep(60); sys.stdout.write('C:/late')"
    monkeypatch.setattr(
        pick,
        "_dialogs",
        lambda title, kind: [[sys.executable, "-c", late], [sys.executable, "-c", "another"]],
    )
    tried = []
    run = pick._run
    monkeypatch.setattr(
        pick, "_run", lambda command, env=None: tried.append(1) or run(command, env)
    )
    answer: dict = {}
    thread = threading.Thread(target=lambda: answer.update(path=pick.pick_folder()))
    thread.start()
    deadline = time.monotonic() + 15
    while pick._Open.process is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert pick._Open.process is not None, "the stand-in dialog did not start"
    return thread, answer, tried


def test_a_dialog_out_of_sight_can_be_closed_from_the_page(monkeypatch):
    """A dialog that opened behind other windows kept its request waiting for the whole
    timeout. Closed from the page, it answers at once, as its Cancel would, and no other
    dialog program is tried instead."""
    import time

    from boorulab.service import pick

    thread, answer, tried = _unanswered_dialog(monkeypatch)
    started = time.monotonic()
    assert pick.close_dialog() is True
    thread.join(10)
    assert not thread.is_alive() and time.monotonic() - started < 5
    assert answer == {"path": None} and len(tried) == 1
    assert pick.close_dialog() is False  # nothing is open now
    assert pick._ONE.acquire(blocking=False)  # and the next dialog may open
    pick._ONE.release()


def test_stopping_the_app_closes_its_dialog(monkeypatch, tmp_path):
    """Otherwise the call's thread waits for an answer, and the stopping app with it."""
    from boorulab.service import Service

    svc = Service({}, config_dir=tmp_path / "config")
    assert svc.call("pick_close", {}) == {"closed": False}
    thread, answer, _ = _unanswered_dialog(monkeypatch)
    svc.close()
    thread.join(10)
    assert not thread.is_alive() and answer == {"path": None}


def test_the_service_manages_lists(lists, ws, tmp_path):
    from boorulab.service import Service

    svc = Service({"main": ws.paths.root}, config_dir=os.environ["BOORULAB_CONFIG_DIR"])
    try:
        assert svc.call("list_add", {"name": "fav", "entries": [1, 2]}) == {
            "name": "fav",
            "count": 2,
        }
        assert [x["name"] for x in svc.call("lists")] == ["fav"]
        assert svc.call("count", {"query": {"in_lists": ["fav"]}})["count"] == 2
        assert svc.call("list_delete", {"name": "fav"}) == {"deleted": True}
    finally:
        svc.close()


def test_lists_combine_as_tags_do(ws, lists):
    """list:a,b is either list, list:a list:b is both, -list: leaves out; a search saved
    before groups existed (a plain tuple of names) still means either."""
    ids = ws.page(Query(sort_by="id_asc"), 0, 4).posts.ids()
    lists.add("a", ids[:3])
    lists.add("b", ids[1:4])

    def count(text):
        parsed = syntax.parse(text)
        assert parsed.ok, parsed.problems
        return ws.count(Query(**parsed.query))

    assert (count("list:a,b"), count("list:a list:b"), count("list:a -list:b")) == (4, 2, 1)
    assert (
        syntax.format(Query(**syntax.parse("list:a,b list:a -list:b").query))
        == "list:a,b list:a -list:b"
    )
    assert ws.count(Query(in_lists=("a", "b"))) == 4
    assert (
        ws.explain(Query(in_lists=(("a", "b"), ("b",))))[-1]["description"]
        == "in_lists (a or b) and b"
    )
    refused = syntax.parse("~list:a ~list:b")
    assert not refused.ok and "list:a,b" in refused.problems[0].message
