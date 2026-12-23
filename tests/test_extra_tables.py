"""Extra tables: tables the library has no use for itself -- tag implications, here --
declared by a site's profile or added by an extension, built from the site's exports
or fetched through its API, and read by an extension's code (the drop_implied extension
is one: a tag step leaving out the tags a post's other tags imply).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.db import build_database
from boorulab.errors import ConfigError, MalformedExportError
from boorulab.extensions import load_extensions
from boorulab.sites import EXTRA_TABLES, get_site

from . import fixtures

IMPLICATIONS_HEADER = fixtures.ALIASES_HEADER  # e621 writes both exports alike

#: (id, implies, implied, status): landscape is outdoors; cat -> solo only pending.
IMPLICATIONS = [
    (1, "landscape", "outdoors", "active"),
    (2, "cat", "solo", "pending"),
    (3, "missing_tag", "cat", "active"),
]


def write_implications(path: Path, rows: list = IMPLICATIONS) -> Path:
    lines = [IMPLICATIONS_HEADER]
    for row_id, implies, implied, status in rows:
        lines.append(f"{row_id},{implies},{implied},2020-01-01,{status},,,,,,,0,0,0,0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def root(tmp_path) -> Path:
    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    write_implications(root / "samples" / "tag_implications-2026-01-01.csv")
    build_database(root)
    return root


def test_a_declared_extra_export_is_built_and_read(root):
    ws = Workspace(root).load_db()
    table = ws.table("tag_implications")
    assert table.columns == ["antecedent", "consequent", "status"]
    assert table.rows()[0] == ("landscape", "outdoors", "active")
    assert ws.tables.names() == ["tag_implications"] and "tag_implications" in ws.tables
    assert ws.vocab.tables is ws.tables  # what a tag step is handed
    status = ws.db_status()
    assert status.exports["tag_implications"]["extra"]
    assert status.built["extra/tag_implications"]["rows"] == 3
    assert "(extra, for extensions)" in "\n".join(status.lines())
    # Kept while its export is unchanged; rebuilt when it changes, or when forced.
    assert "tag_implications" not in build_database(root)
    write_implications(root / "samples" / "tag_implications-2026-01-01.csv", IMPLICATIONS[:1])
    assert build_database(root)["tag_implications"].rows == 1
    assert build_database(root, force=("tag_implications",))["tag_implications"].rows == 1
    with pytest.raises(ConfigError, match="tag_implications"):
        build_database(root, force=("no_such_table",))


def test_a_missing_table_says_what_to_download(tmp_path):
    root = tmp_path / "ws"
    fixtures.write_all(root / "samples")
    build_database(root)
    ws = Workspace(root).load_db()
    assert ws.tables.names() == []
    with pytest.raises(ConfigError, match=r"tag_implications-YYYY-MM-DD\.csv\.gz"):
        ws.table("tag_implications")
    with pytest.raises(ConfigError, match=r"wiki_pages-YYYY-MM-DD\.csv\.gz"):
        ws.table("wiki_pages")  # e621 declares its artists and wiki pages too
    with pytest.raises(ConfigError, match="declares no forum_posts table"):
        ws.table("forum_posts")


def test_an_extension_adds_a_table_to_a_site_it_does_not_edit(tmp_path):
    folder = tmp_path / "extensions"
    folder.mkdir()
    (folder / "notes.py").write_text(
        textwrap.dedent("""
        from boorulab.sites import register_extra_table

        register_extra_table("e621", "test_notes", {"stem": "test_notes", "columns": {
            "post_id": {"sources": ["post_id"], "type": "int"},
            "body": {"sources": ["body", "text"]},
            "is_active": {"sources": ["is_active"], "type": "bool", "required": False},
            "names": {"sources": ["names"], "type": "list", "required": False},
            "urls": {"sources": ["urls"], "type": "words", "required": False}}})
        """),
        encoding="utf-8",
    )
    try:
        (ext,) = load_extensions(directory=folder, entry_points=False)
        assert ext.contributed == {"extra tables": ["test_notes"]}
        assert "test_notes" in get_site("e621").extra_tables()
        root = tmp_path / "ws"
        fixtures.write_all(root / "samples")
        (root / "samples" / "test_notes.csv").write_bytes(
            b'post_id,text,names,urls\n1,"a note\nover two lines","{a,""b, c"",d}",'
            b'"https://a.test/x\nhttps://b.test/y"\n2,x,{},\n'
        )
        report = build_database(root)["test_notes"]
        blank = "test_notes: columns missing from this export, left blank"
        assert report.notes[blank] == ["is_active"]
        notes = Workspace(root).load_db().table("test_notes")
        assert notes.schema["post_id"] == pl.Int64
        assert notes.rows() == [
            (
                1,
                "a note\nover two lines",
                None,
                ["a", "b, c", "d"],
                ["https://a.test/x", "https://b.test/y"],
            ),
            (2, "x", None, [], []),
        ]
        # A required column missing stops this table's build, naming it.
        (root / "samples" / "test_notes.csv").write_text("post_id,other\n1,x\n", encoding="utf-8")
        with pytest.raises(MalformedExportError, match="body"):
            build_database(root)
    finally:
        EXTRA_TABLES.discard("test_notes", "e621")


# ------------------------------------------------------------------ through an API


def test_an_extra_table_comes_from_an_export_an_api_or_both():
    from boorulab.sites import ExtraTable

    with pytest.raises(ValueError, match="export"):
        ExtraTable(columns={"a": {"sources": ["a"]}})
    with pytest.raises(ValueError, match="does not have"):
        ExtraTable(
            columns={"a": {"sources": ["a"]}},
            api={"path": "/x.json", "limit": 10, "by": "q", "columns": {"b": "b"}},
        )
    both = get_site("e621").extra_tables()["tag_implications"]
    assert both.stem == "tag_implications" and both.api.path == "/tag_implications.json"


def test_an_api_fetch_brings_the_extra_tables_and_a_build_keeps_them(tmp_path):
    from boorulab.api import fetch, sync
    from boorulab.db.append import append_export
    from boorulab.db.from_export import build_from_export
    from boorulab.exchange import read_manifest
    from boorulab.sites import E621

    from .fake_api import ApiServer, FakeApi, local_site
    from .test_api import FAST, creds_for

    with ApiServer(FakeApi()) as server:
        site = local_site(E621, server.base)
        creds = creds_for(server)
        report = fetch(
            site,
            tmp_path / "exp",
            query=Query(require="forest"),
            credentials=creds,
            client_options=FAST,
        )
        # Looked up by the posts' tags, every status: forest -> tree, tree -> sky (deleted).
        assert report.extra == {"tag_implications": 2}
        assert "2 tag_implications" in report.describe()
        assert any(p == "/tag_implications.json" for _, p, _, _ in server.requests)
        build_from_export(tmp_path / "ws", tmp_path / "exp")
        table = Workspace(tmp_path / "ws").load_db().table("tag_implications")
        assert sorted(table.rows()) == [("forest", "tree", "active"), ("tree", "sky", "deleted")]

        # A top-up looks up the new tags only, adds to what was there, and the
        # database takes the export's table whole.
        server.posts.append({**server.posts[0], "id": 10_000, "tags": ["forest", "river"]})
        sync(tmp_path / "exp", credentials=creds, site=site, client_options=FAST)
        assert read_manifest(tmp_path / "exp").rows("extra/tag_implications") == 3
        append_export(tmp_path / "ws", tmp_path / "exp")
        table = Workspace(tmp_path / "ws").load_db().table("tag_implications")
        assert ("river", "cloud", "pending") in table.rows() and table.height == 3

        # Asked not to, it costs no requests.
        server.requests.clear()
        report = fetch(
            site,
            tmp_path / "none",
            query=Query(require="forest"),
            credentials=creds,
            extra=False,
            client_options=FAST,
        )
        assert report.extra == {} and not any(
            p == "/tag_implications.json" for _, p, _, _ in server.requests
        )


@pytest.mark.parametrize(
    "name", ["../outside", "a/b", "a\\b", "Tags", "tags", "posts", "with-dash", "", "_hidden"]
)
def test_an_extra_tables_name_cannot_become_a_path_or_a_library_table(name):
    """The name becomes ``db/extra/<name>.parquet``: only lower-case words joined by _,
    and never one of the library's own tables -- from a site profile or an extension."""
    from pydantic import ValidationError

    from boorulab.sites.tables import ExtraTable, SiteTable

    site = get_site("e621")
    table = {"columns": {"id": {"sources": ["id"], "type": "int"}}, "stem": "extras"}
    data = site.export_spec().model_dump(mode="json")
    data["extra"] = {name: table}
    with pytest.raises(ValidationError):
        type(site.export_spec()).model_validate(data)
    with pytest.raises(ValueError):
        SiteTable(site="e621", name=name, table=ExtraTable.model_validate(table))


def test_an_extra_tables_export_stem_cannot_name_a_path():
    from pydantic import ValidationError

    from boorulab.sites.tables import ExtraTable

    for stem in ("../exports", "a/b", "a.b"):
        with pytest.raises(ValidationError):
            ExtraTable.model_validate({"columns": {"id": {"sources": ["id"]}}, "stem": stem})
