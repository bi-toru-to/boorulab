"""Tag aliases, databases from fewer exports, the BooruLab export, appending,
and the downloader's CDN headers. All on the SFW fixture database."""

from __future__ import annotations

import json
import types

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.db import build_database, db_status
from boorulab.db.append import append_export
from boorulab.db.from_export import build_from_export
from boorulab.errors import (
    ConfigError,
    MalformedExportError,
    PoolsNotBuiltError,
    UnknownTagError,
)
from boorulab.database_export import write_database_export
from boorulab.exchange import ExportWriter, read_manifest
from boorulab.sites import DANBOORU, E621, GELBOORU

from . import fixtures


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("exchange_ws")
    fixtures.write_all(root / "samples")
    fixtures.write_aliases_csv(root / "samples" / "tag_aliases-2026-01-01.csv")
    build_database(root)
    return root


@pytest.fixture(scope="module")
def ws(root):
    return Workspace(root).load_db()


# ----------------------------------------------------------------------- aliases


def test_the_alias_export_is_built(root):
    table = pl.read_parquet(root / "db" / "tag_aliases.parquet")
    assert table.height == len(fixtures.ALIAS_ROWS)
    status = db_status(root)
    assert status.exports["tag_aliases"]["name"].startswith("tag_aliases")
    assert status.built["tag_aliases.parquet"]["exists"]
    assert "puppy" in table["antecedent"].to_list()  # the multi-line reason parsed


def test_an_old_name_finds_the_new_tags_posts(ws):
    with pytest.warns(Warning, match="old name for 'cat'"):
        assert ws.count(Query(require="kitty")) == ws.count(Query(require="cat"))
    found = [d for d in ws.diagnose(Query(require="kitty, solo")) if d.kind == "tag_alias"]
    assert found and found[0].severity == "info" and found[0].detail["tag"] == "cat"
    with pytest.warns(Warning):
        assert ws.count(Query(exclude="puppy")) == ws.count(Query(exclude="dog"))
    # An old name the tags export still lists, with no posts, means its target too.
    with pytest.warns(Warning):
        assert ws.count(Query(require="unused_tag")) == ws.count(Query(require="landscape"))


def test_only_applying_aliases_to_known_tags_are_used(ws):
    with pytest.raises(UnknownTagError):
        ws.count(Query(require="scenery"))  # pending
    with pytest.raises(UnknownTagError):
        ws.count(Query(require="doggo"))  # deleted
    with pytest.raises(UnknownTagError):
        ws.count(Query(require="old_name"))  # its target is not in this database
    assert ws.vocab.alias_of("kitty") == "cat" and ws.vocab.alias_of("cat") is None


def test_a_prompt_with_an_old_name_is_rewritten(ws):
    from boorulab.prompts import check_prompt

    check = check_prompt("kitty, solo, (puppy:1.2)", ws.vocab)
    problems = {t.tag: t.problem for t in check.terms if t.kind == "tag"}
    assert problems == {"kitty": "alias", "solo": None, "puppy": "alias"}
    assert check.cleaned() == "cat, solo, (dog:1.2)"
    assert "2 old names" in check.summary()
    assert ws.vocab.suggest("kitty")[0] == {
        "name": "cat",
        "category": "species",
        "post_count": 400,
        "score": 1.0,
        "alias": True,
    }


def test_the_autocomplete_list_offers_old_names(ws, tmp_path):
    from boorulab.exports import write_autocomplete

    write_autocomplete(ws.vocab, tmp_path / "auto.csv", min_count=0)
    rows = {
        line.split(",")[0]: line
        for line in (tmp_path / "auto.csv").read_text(encoding="utf-8").splitlines()
    }
    assert rows["cat"].endswith(",kitty")
    assert rows["dog"].endswith(",puppy")  # not doggo: deleted
    assert rows["landscape"].endswith(",unused_tag")
    write_autocomplete(ws.vocab, tmp_path / "plain.csv", min_count=0, aliases=False)
    assert ",kitty" not in (tmp_path / "plain.csv").read_text(encoding="utf-8")


# ---------------------------------------------------- only the required exports


def test_posts_and_tags_alone_make_a_working_database(tmp_path):
    files = fixtures.write_all(tmp_path / "samples")
    files["pools"].unlink()
    build_database(tmp_path)
    ws = Workspace(tmp_path).load_db()
    assert ws.count(Query(require="cat", ratings={"safe"})) == 4
    assert ws.associated_tags(Query(require="cat")).height >= 0
    with pytest.raises(PoolsNotBuiltError, match="pools"):
        len(ws.pools)
    with pytest.raises(UnknownTagError):
        ws.count(Query(require="kitty"))  # no alias table: the name means nothing
    lines = "\n".join(db_status(tmp_path).lines())
    assert "pools" in lines and "(optional)" in lines and "ready to query" in lines


# ------------------------------------------------------------------ db export


def test_an_export_of_a_query_rebuilds_the_same_posts(ws, tmp_path):
    query = Query(require="cat")
    report = write_database_export(
        ws, query, tmp_path / "exp", columns=["image_width", "created_at"]
    )
    manifest = read_manifest(tmp_path / "exp")
    assert report.posts == ws.count(query) == manifest.rows("posts")
    assert manifest.source["kind"] == "database"
    assert manifest.source["query"] == {"require": "cat"}
    columns = manifest.tables["posts"]["columns"]
    assert {"id", "md5", "rating", "tags", "file_ext", "score"} <= set(columns)
    assert "fav_count" not in columns
    # Pools holding any of the posts come whole; aliases pointing at the tags come too.
    assert report.pools == 2 and report.aliases == 1
    build_from_export(tmp_path / "ws2", tmp_path / "exp")
    other = Workspace(tmp_path / "ws2").load_db()
    assert other.count(Query()) == report.posts
    assert "fav_count" in other.blank_columns("posts")
    assert other.vocab.post_count_of("cat") == ws.vocab.post_count_of("cat")
    assert other.site_post_total() == ws.total_posts()
    with pytest.warns(Warning):
        assert other.count(Query(require="kitty")) == report.posts
    a = ws.collect(query).df.sort("id").select("id", "image_width", "created_at")
    b = other.scan().sort("id").select("id", "image_width", "created_at").collect()
    assert a.equals(b)


def test_csv_exports_round_trip_and_open_anywhere(ws, tmp_path):
    write_database_export(ws, Query(), tmp_path / "csv", format="csv")
    assert not (tmp_path / "csv" / "posts").exists()
    posts = pl.read_csv(tmp_path / "csv" / "posts.csv", infer_schema_length=0)
    assert "tags" in posts.columns and "cat solo outdoors" in posts["tags"].to_list()
    build_from_export(tmp_path / "ws", tmp_path / "csv")
    other = Workspace(tmp_path / "ws").load_db()
    assert other.count(Query(require="solo　")) == ws.count(Query(require="solo　"))
    left = ws.scan().sort("id").select("id", "created_at", "score").collect()
    right = other.scan().sort("id").select("id", "created_at", "score").collect()
    assert left.equals(right)


def test_an_export_keeps_to_its_own_directory(ws, tmp_path):
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ConfigError, match="not empty"):
        write_database_export(ws, Query(), tmp_path / "busy")
    write_database_export(ws, Query(require="dog"), tmp_path / "exp")
    with pytest.raises(ConfigError, match="replace this export"):
        write_database_export(ws, Query(), tmp_path / "exp")
    report = write_database_export(ws, Query(), tmp_path / "exp", replace=True)
    assert read_manifest(tmp_path / "exp").rows("posts") == report.posts


def test_a_folder_whose_manifest_is_not_boorulabs_is_refused(ws, tmp_path):
    """Only an export BooruLab wrote is read: a manifest that says it is something
    else's, or says nothing, is refused before any of its files is opened."""
    write_database_export(ws, Query(require="dog"), tmp_path / "other")
    path = tmp_path / "other" / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for tag in ({"another-program": "its-export"}, {}):
        path.write_text(json.dumps({**data, "boorulab": None, **tag}), encoding="utf-8")
        with pytest.raises(MalformedExportError, match="is not a BooruLab export manifest"):
            read_manifest(tmp_path / "other")
        with pytest.raises(MalformedExportError, match="is not a BooruLab export manifest"):
            build_from_export(tmp_path / "ws", tmp_path / "other")
    assert not (tmp_path / "ws" / "db").exists()


def test_all_tags_or_only_the_used_ones(ws, tmp_path):
    used = write_database_export(ws, Query(require="dog"), tmp_path / "used")
    every = write_database_export(ws, Query(require="dog"), tmp_path / "all", tags="all")
    assert used.tags < every.tags == len(ws.vocab)


def test_cli_db_export_and_build_from(root, tmp_path, capsys):
    from boorulab.__main__ import main

    assert (
        main(
            [
                "db",
                "export",
                str(tmp_path / "exp"),
                "--root",
                str(root),
                "--ratings",
                "safe",
                "--plain",
            ]
        )
        == 0
    )
    assert "posts" in capsys.readouterr().out
    assert (
        main(
            [
                "db",
                "build",
                "--root",
                str(tmp_path / "ws"),
                "--from",
                str(tmp_path / "exp"),
                "--plain",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["db", "status", "--root", str(tmp_path / "ws")]) == 0
    assert "built from a BooruLab export" in capsys.readouterr().out


# -------------------------------------------------------------------- appending


def _newer_export(directory, *, existing_id: int, new_ids: list[int]):
    writer = ExportWriter(directory, E621, source={"kind": "api"})
    rows = [
        {
            "id": i,
            "md5": f"{i:032x}",
            "rating": "s",
            "file_ext": "png",
            "score": 5,
            "tags": ["cat", "meadow_flowers"],
        }
        for i in [existing_id, *new_ids]
    ]
    writer.add_posts(pl.DataFrame(rows))
    writer.write_table(
        "tags",
        pl.DataFrame(
            {"name": ["cat", "meadow_flowers"], "category": [5, 0], "post_count": [401, 2]}
        ),
    )
    return writer.finish()


def test_new_posts_are_appended_without_renumbering(tmp_path):
    fixtures.write_all(tmp_path / "samples")
    build_database(tmp_path)
    ws = Workspace(tmp_path).load_db()
    before = ws.total_posts()
    cat_id = ws.vocab.id_of("cat")
    first = ws.scan().filter(pl.col("id") == 1).collect()["tags"].to_list()
    _newer_export(tmp_path / "new", existing_id=1, new_ids=[500, 501])
    report = append_export(tmp_path, tmp_path / "new")
    assert report.rows == 2 and report.notes["posts already present"] == 1
    assert report.notes["tags added"] == 1
    ws = Workspace(tmp_path).load_db()
    assert ws.total_posts() == before + 2
    assert ws.vocab.id_of("cat") == cat_id
    assert ws.vocab.id_of("meadow_flowers") == len(ws.vocab) - 1
    assert ws.count(Query(require="meadow_flowers")) == 2
    assert ws.scan().filter(pl.col("id") == 1).collect()["tags"].to_list() == first
    # Appending the same export again adds nothing.
    assert append_export(tmp_path, tmp_path / "new").rows == 0
    status = db_status(tmp_path)
    assert status.built["posts"]["rows"] == before + 2
    # A rebuild from the exports starts over without them.
    build_database(tmp_path, force=True)
    assert Workspace(tmp_path).load_db().total_posts() == before


def test_another_sites_posts_are_not_appended(tmp_path):
    fixtures.write_all(tmp_path / "samples")
    build_database(tmp_path)
    writer = ExportWriter(tmp_path / "dan", DANBOORU, source={"kind": "api"})
    writer.add_posts(
        pl.DataFrame(
            [
                {
                    "id": 9,
                    "md5": "a" * 32,
                    "rating": "g",
                    "file_ext": "png",
                    "score": 1,
                    "tags": ["cat"],
                }
            ]
        )
    )
    writer.write_table("tags", pl.DataFrame({"name": ["cat"]}))
    writer.finish()
    with pytest.raises(ConfigError, match="danbooru posts"):
        append_export(tmp_path, tmp_path / "dan")


def test_a_database_built_from_an_export_is_rebuilt_whole_from_csv(ws, tmp_path):
    write_database_export(ws, Query(require="cat"), tmp_path / "ws" / "exp")
    build_from_export(tmp_path / "ws", tmp_path / "ws" / "exp")
    fixtures.write_all(tmp_path / "ws" / "samples")
    build_database(tmp_path / "ws")
    rebuilt = Workspace(tmp_path / "ws").load_db()
    assert rebuilt.total_posts() == ws.total_posts()
    assert not db_status(tmp_path / "ws").source


# ------------------------------------------------------------------ downloading


def test_the_api_only_sites_build_the_measured_urls():
    from boorulab.download import post_urls
    from boorulab.options import CdnLayout

    md5 = "be239d01d0945fa16688a5c4cf5954b9"
    frame = pl.DataFrame({"id": [1], "md5": [md5], "file_ext": ["jpg"], "media_type": ["image"]})
    expect = [
        (DANBOORU, "original", f"https://cdn.donmai.us/original/be/23/{md5}.jpg"),
        (DANBOORU, "preview", f"https://cdn.donmai.us/360x360/be/23/{md5}.jpg"),
        (DANBOORU, "sample", f"https://cdn.donmai.us/sample/be/23/sample-{md5}.jpg"),
        (GELBOORU, "original", f"https://img4.gelbooru.com/images/be/23/{md5}.jpg"),
        (GELBOORU, "preview", f"https://img4.gelbooru.com/thumbnails/be/23/thumbnail_{md5}.jpg"),
        (GELBOORU, "sample", f"https://img4.gelbooru.com/samples/be/23/sample_{md5}.jpg"),
    ]
    for site, variant, url in expect:
        assert post_urls(frame, CdnLayout(variant=variant), site=site)[0] == url
    assert GELBOORU.cdn.embedding == "never" and DANBOORU.cdn.embedding == "referrer"


def test_cdn_headers_go_to_the_cdn_and_nowhere_else(tmp_path):
    from boorulab.download import download
    from boorulab.options import CdnLayout, DownloadOptions

    from .fake_cdn import CdnServer, FakeCdn

    site = E621.replace(
        cdn={**E621.cdn.model_dump(), "headers": {"Referer": "https://example.org/"}}
    )
    vocab = types.SimpleNamespace(site=site)
    cdn = FakeCdn()
    here, gone = "a" * 32, "b" * 32
    cdn.add(f"{here}.png", b"leaf" * 10)
    with CdnServer(cdn):
        cdn.add("elsewhere.png", b"leaf" * 5)
        frame = pl.DataFrame(
            {
                "id": pl.Series([1, 2], dtype=pl.UInt32),
                "md5": [here, gone],
                "file_ext": ["png", "png"],
                "media_type": ["image", "image"],
                "file_size": pl.Series([None, None], dtype=pl.UInt32),
                "source": [[], [cdn.alt_url("elsewhere.png")]],
            }
        )
        options = DownloadOptions(
            verify_md5=False,
            cdn=CdnLayout(base_url=cdn.base_url),
            backoff_base=0.01,
            backoff_max=0.05,
        )
        report = download(frame, tmp_path / "out", options=options, vocab=vocab)
    assert report.counts()["ok"] == 2
    seen = {path: headers.get("Referer") for path, headers in cdn.headers_seen}
    assert seen[f"/data/aa/aa/{here}.png"] == "https://example.org/"
    assert seen["/alt/elsewhere.png"] is None


def test_a_web_page_is_not_saved_as_a_file(tmp_path):
    from boorulab.download import download
    from boorulab.options import CdnLayout, DownloadOptions

    from .fake_cdn import CdnServer, FakeCdn

    cdn = FakeCdn()
    md5 = "c" * 32
    cdn.add(f"{md5}.png", b"unused")
    cdn.html.add(f"{md5}.png")
    frame = pl.DataFrame(
        {
            "id": pl.Series([1], dtype=pl.UInt32),
            "md5": [md5],
            "file_ext": ["png"],
            "media_type": ["image"],
            "file_size": pl.Series([None], dtype=pl.UInt32),
            "source": pl.Series([[]], dtype=pl.List(pl.String)),
        }
    )
    with CdnServer(cdn):
        report = download(
            frame,
            tmp_path / "out",
            options=DownloadOptions(
                cdn=CdnLayout(base_url=cdn.base_url),
                backoff_base=0.01,
                backoff_max=0.05,
                try_alt_sources=False,
            ),
        )
    assert report.counts()["failed"] == 1
    assert "web page" in report.failed["reason"][0]
    assert not list((tmp_path / "out").rglob("*.png"))
