"""Thumbnails -- the site's preview variant, the thumbnail cache, galleries.

The e621 URLs are checked byte for byte against the layout read off the real CDN
(``static1.e621.net/data/preview/3c/5f/3c5f...79a.webp``). Fetching runs against the
local fake CDN; galleries are read back as text. Sample data is safe-for-work: the
fixture's cats, dogs and landscapes.
"""

from __future__ import annotations

import json
import re

import polars as pl
import pytest
from pydantic import ValidationError

from boorulab import PostSet, Profile, Query, Workspace
from boorulab.__main__ import main
from boorulab.download import plan_downloads, post_urls
from boorulab.errors import ConfigError
from boorulab.gallery import gallery_rows, write_gallery, write_profile_galleries
from boorulab.options import CdnLayout, DownloadOptions
from boorulab.sites import BUILD_FIELDS, E621, Cdn, Site, UrlRule

from . import fixtures
from .fake_cdn import CdnServer, FakeCdn

#: The md5 of the thumbnail the plan was checked against on the real CDN.
REAL_MD5 = "3c5f2276b702a28f3930ef3639a7d79a"


def frame_of(rows: list[tuple[int, str, str, str]], *, sources=None) -> pl.DataFrame:
    """``(id, md5, file_ext, media_type)`` rows, shaped as the downloader reads them."""
    return pl.DataFrame(
        {
            "id": pl.Series([r[0] for r in rows], dtype=pl.UInt32),
            "md5": [r[1] for r in rows],
            "file_ext": [r[2] for r in rows],
            "media_type": [r[3] for r in rows],
            "file_size": pl.Series([10_000] * len(rows), dtype=pl.UInt32),
            "source": pl.Series(sources or [[] for _ in rows], dtype=pl.List(pl.String)),
        }
    )


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("thumbs_ws")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def no_thumbnails() -> Site:
    """e621's exports, but a CDN with originals only and no post pages."""
    return E621.replace(
        name="plainbooru",
        title="Plain Booru",
        post_page=None,
        cdn=Cdn(
            base_url="https://cdn.plain.example",
            variants={"original": UrlRule(url="{base_url}/{md5}.{file_ext}")},
        ),
    )


# ------------------------------------------------------------------ the site model


def test_e621_thumbnail_urls_match_the_real_cdn():
    frame = frame_of(
        [
            (1, REAL_MD5, "png", "image"),
            (2, REAL_MD5, "webm", "video"),
            (3, REAL_MD5, "gif", "animation"),
            (4, REAL_MD5, "swf", "flash"),
        ]
    )
    urls = PostSet(df=frame).thumbnail_urls().to_list()
    expected = f"https://static1.e621.net/data/preview/3c/5f/{REAL_MD5}.webp"
    assert urls == [expected, expected, expected, None]
    assert E621.cdn.thumbnail == "preview"


def test_flash_is_known_without_a_media_type_column():
    """A frame of just id, md5 and file_ext still gets no flash thumbnail: the site's
    own extension mapping says what a .swf is."""
    frame = frame_of([(1, REAL_MD5, "jpg", "image"), (2, REAL_MD5, "swf", "flash")])
    urls = post_urls(frame.drop("media_type"), CdnLayout(variant="preview")).to_list()
    assert urls[0].endswith(".webp") and urls[1] is None


def test_original_and_sample_urls_are_unchanged():
    frame = frame_of(
        [
            (1, REAL_MD5, "png", "image"),
            (2, REAL_MD5, "webm", "video"),
            (3, REAL_MD5, "swf", "flash"),
        ]
    )
    base = "https://static1.e621.net/data"
    assert post_urls(frame).to_list() == [
        f"{base}/3c/5f/{REAL_MD5}.png",
        f"{base}/3c/5f/{REAL_MD5}.webm",
        f"{base}/3c/5f/{REAL_MD5}.swf",
    ]
    assert post_urls(frame, CdnLayout(variant="sample")).to_list() == [
        f"{base}/sample/3c/5f/{REAL_MD5}.webp",
        f"{base}/sample/3c/5f/{REAL_MD5}_480p.mp4",
        f"{base}/sample/3c/5f/{REAL_MD5}.webp",
    ]


def test_post_pages_link_to_the_site():
    frame = frame_of([(4242, REAL_MD5, "png", "image")])
    assert PostSet(df=frame).page_urls().to_list() == ["https://e621.net/posts/4242"]


def test_a_site_without_thumbnails_gives_nulls():
    site = no_thumbnails()
    owner = type("Owner", (), {"site": site, "vocab": None})()
    posts = PostSet(df=frame_of([(1, REAL_MD5, "png", "image")]), workspace=owner)
    assert posts.thumbnail_urls().to_list() == [None]
    assert posts.page_urls().to_list() == [None]
    assert posts.urls().to_list() == [f"https://cdn.plain.example/{REAL_MD5}.png"]


def test_an_unknown_variant_is_named():
    with pytest.raises(
        ConfigError, match="no 'thumb' files; its CDN variants are original, sample, preview"
    ):
        PostSet(df=frame_of([(1, REAL_MD5, "png", "image")])).urls("thumb")


def test_the_new_site_fields_round_trip_and_publish_a_schema():
    revived = Site.from_json(E621.to_json())
    assert revived == E621
    assert revived.cdn.variants["preview"].unavailable == ("flash",)
    assert revived.cdn.variants["preview"].alt_sources is False
    assert revived.cdn.embedding == "referrer"
    schema = json.dumps(Site.model_json_schema())
    for name in ("thumbnail", "post_page", "unavailable", "alt_sources", "embedding"):
        assert name in schema
    described = E621.describe()
    assert described["cdn"]["thumbnail"] == "preview"
    assert described["cdn"]["embedding"] == "referrer"
    assert described["post_page"] == "https://e621.net/posts/{id}"


def test_a_thumbnail_must_name_a_variant():
    with pytest.raises(ValidationError, match="thumbnail: no variant 'tiny'"):
        Cdn(
            base_url="https://cdn.example",
            thumbnail="tiny",
            variants={"original": UrlRule(url="{base_url}/{md5}")},
        )


def test_embedding_is_one_of_three_answers():
    with pytest.raises(ValidationError, match="embedding"):
        Cdn(
            base_url="https://cdn.example",
            embedding="sometimes",
            variants={"original": UrlRule(url="{base_url}/{md5}")},
        )
    assert (
        Cdn(
            base_url="https://cdn.example", variants={"original": UrlRule(url="{base_url}/{md5}")}
        ).embedding
        == "open"
    )


def test_a_post_page_must_be_a_web_link():
    with pytest.raises(ValidationError, match="post_page must be an http"):
        E621.replace(post_page="javascript:alert({id})")
    with pytest.raises(ValidationError, match="post_page"):
        E621.replace(post_page="https://e621.net/posts/{id")


def test_unavailable_names_media_types():
    with pytest.raises(ValidationError, match="unknown media type 'flashes'"):
        E621.replace(
            cdn=E621.cdn.model_copy(
                update={
                    "variants": {
                        **E621.cdn.variants,
                        "preview": UrlRule(url="{base_url}/{md5}.webp", unavailable=("flashes",)),
                    }
                }
            )
        )


def test_the_fingerprint_covers_only_what_the_build_reads():
    """A thumbnail variant changes no table, so it must not make a database stale."""
    assert no_thumbnails().fingerprint() == E621.fingerprint()
    renamed = E621.with_columns(tags=("tag_string", "tags"))
    assert renamed.fingerprint() != E621.fingerprint()
    assert set(BUILD_FIELDS) <= set(Site.model_fields)


def test_a_thumbnail_plan_names_files_by_md5_and_skips_flash(ws):
    frame = frame_of([(1, REAL_MD5, "png", "image"), (2, "0" * 31 + "a", "swf", "flash")])
    plan = plan_downloads(frame, "cache", ws.thumbnail_options())
    assert plan["path"][0] == f"cache/3c/{REAL_MD5}.webp"
    assert plan["url"][1] is None
    assert plan["expected_size"].to_list() == [None, None]


# ------------------------------------------------------------------- fetching


def test_fetch_thumbnails_fills_the_shared_cache(ws):
    posts = ws.collect(Query(ratings={"safe"}))
    frame = posts.df.select("id", "md5", "media_type")
    cdn = FakeCdn()
    for post_id, md5, media in frame.iter_rows():
        if media != "flash":
            cdn.add(f"{md5}.webp", f"thumb-{post_id}".encode())
    with CdnServer(cdn) as live:
        options = DownloadOptions(
            verify_md5=False, cdn=CdnLayout(base_url=live.base_url), backoff_base=0.01
        )
        report = ws.fetch_thumbnails(posts, options=options)
        assert report.accounts_for_all()
        flash = frame.filter(pl.col("media_type") == "flash")["id"].to_list()
        assert flash and report.ids("missing") == flash
        assert report.missing["reason"].to_list() == ["no preview file for this post"]
        assert all(p.startswith("/data/preview/") for p in cdn.paths)
        cached = ws.thumbnail_dir()
        assert cached == ws.paths.root / ".cache" / "thumbnails" / "e621"
        md5 = frame.filter(pl.col("id") == 1)["md5"][0]
        assert (cached / md5[:2] / f"{md5}.webp").read_bytes() == b"thumb-1"

        before = sum(cdn.requests.values())
        again = ws.fetch_thumbnails(posts, options=options)
        assert sum(cdn.requests.values()) == before  # all already there
        assert set(again.counts()) == {"skipped", "missing"}


def test_a_missing_thumbnail_never_falls_back_to_source_links(ws, tmp_path):
    """The source links lead to originals: a missing 15 KB preview must not become a
    download of the full file from another host. The variant's rule says so, so the
    plain downloader honours it too, whatever try_alt_sources says."""
    cdn = FakeCdn()
    cdn.add("original.png", b"a large original")
    with CdnServer(cdn) as live:
        frame = frame_of([(1, "f" * 32, "png", "image")], sources=[[live.alt_url("original.png")]])

        def options(variant: str) -> DownloadOptions:
            return DownloadOptions(
                verify_md5=False,
                cdn=CdnLayout(base_url=live.base_url, variant=variant),
                try_alt_sources=True,
                backoff_base=0.01,
            )

        thumbs = ws.fetch_thumbnails(frame, tmp_path / "a", options=options("original"))
        assert thumbs.counts() == {"missing": 1}
        preview = ws.download(frame, tmp_path / "b", options=options("preview"))
        assert preview.counts() == {"missing": 1}
        assert cdn.requests["original.png"] == 0

        # The same post in the original variant does fall back, as before.
        original = ws.download(frame, tmp_path / "c", options=options("original"))
        assert original.counts() == {"ok": 1}
        assert cdn.requests["original.png"] == 1


def test_a_site_without_thumbnails_cannot_fetch_them(ws):
    with pytest.raises(ConfigError, match="declares no thumbnail variant"):
        Workspace(ws.paths.root, site=no_thumbnails()).thumbnail_options()


# ------------------------------------------------------------------- galleries


def test_gallery_rows_keep_the_selection_order(ws):
    posts = ws.collect(Query(sort_by="score_desc"))
    rows = gallery_rows(posts)
    assert rows["id"].to_list() == posts.ids()
    assert rows.columns == [
        "id",
        "rating",
        "score",
        "media",
        "ext",
        "width",
        "height",
        "thumbnail",
        "page",
        "caption",
    ]
    assert set(rows["rating"].drop_nulls()) <= {"safe", "questionable", "explicit"}
    cat = rows.filter(pl.col("id") == 1).row(0, named=True)
    # The default tag file's line for "cat solo outdoors".
    assert sorted(cat["caption"].split(", ")) == ["cat", "outdoors", "solo"]
    assert gallery_rows(posts, captions=False)["caption"].null_count() == rows.height


def owned_by(site: Site, frame: pl.DataFrame) -> PostSet:
    """Posts whose workspace is only a site: enough for a remote gallery."""
    return PostSet(df=frame, workspace=type("Owner", (), {"site": site, "vocab": None})())


def with_embedding(embedding: str) -> Site:
    return E621.replace(cdn=E621.cdn.model_copy(update={"embedding": embedding}))


def test_a_remote_gallery_sends_e621_only_its_origin(ws, tmp_path):
    """e621's CDN refuses an embedded image that carries no referrer, so each image
    sends the page's origin -- scheme, host and port, never the path."""
    posts = ws.collect(Query(sort_by="id_asc"))
    report = write_gallery(
        posts, tmp_path / "all posts.html", total=40, criteria=["every post"], thumbnails="remote"
    )
    page = report.path.read_text(encoding="utf-8")
    assert report.shown == posts.df.height and report.total == 40
    assert report.thumbnails == "remote" and report.download is None
    flash = posts.df.filter(pl.col("media_type") == "flash").height
    assert report.pictured == report.shown - flash
    assert page.count('loading="lazy"') == report.pictured
    assert page.count('referrerpolicy="origin"') == report.pictured
    assert "no-referrer" not in page and '<meta name="referrer"' not in page
    assert "script-src" not in page and "<script" not in page
    assert "https://static1.e621.net/data/preview/00/00/" in page
    assert 'href="https://e621.net/posts/1"' in page
    assert 'rel="noreferrer noopener"' in page  # links to post pages send nothing
    assert "e621 makes no thumbnail for flash posts" in page
    assert "only when the page is served over the web" in page
    assert f"The first {report.shown} of 40 posts" in page
    assert "<title>all posts</title>" in page


def test_an_open_cdn_is_sent_no_referrer(tmp_path):
    frame = frame_of([(1, REAL_MD5, "png", "image")])
    page = write_gallery(
        owned_by(with_embedding("open"), frame), tmp_path / "x.html", thumbnails="remote"
    ).path.read_text(encoding="utf-8")
    assert page.count('referrerpolicy="no-referrer"') == 1
    assert "without telling it which page asked" in page


def test_a_closed_cdn_refuses_remote_thumbnails(ws, tmp_path):
    frame = frame_of([(1, REAL_MD5, "png", "image")])
    with pytest.raises(ConfigError, match="cdn.embedding='never'"):
        write_gallery(
            owned_by(with_embedding("never"), frame), tmp_path / "x.html", thumbnails="remote"
        )
    with pytest.raises(ConfigError, match="'local' or 'remote'"):
        write_gallery(owned_by(E621, frame), tmp_path / "x.html", thumbnails="cdn")
    assert not (tmp_path / "x.html").exists()


def test_local_thumbnails_need_a_workspace(tmp_path):
    frame = frame_of([(1, REAL_MD5, "png", "image")])
    with pytest.raises(ConfigError, match="fetched through a workspace"):
        write_gallery(frame, tmp_path / "x.html")


def test_every_value_in_a_gallery_is_escaped(tmp_path):
    hostile = '0"><img src=x onerror=alert(1)>'
    frame = frame_of([(1, hostile, "png", "image"), (2, REAL_MD5, "swf", "flash")])
    report = write_gallery(
        owned_by(E621.replace(title="<b>Booru</b>"), frame),
        tmp_path / "x.html",
        title="<i>forest</i> & sky",
        criteria=["tags <include> forest"],
        thumbnails="remote",
    )
    page = report.path.read_text(encoding="utf-8")
    assert "<img src=x" not in page
    assert "&quot;&gt;&lt;img src=x onerror=alert(1)&gt;" in page
    assert "&lt;i&gt;forest&lt;/i&gt; &amp; sky" in page
    assert "tags &lt;include&gt; forest" in page
    assert "&lt;b&gt;Booru&lt;/b&gt; makes no thumbnail for flash posts" in page


def test_only_web_links_become_image_sources(tmp_path):
    hooked = E621.replace(url_expr=lambda **_: pl.lit("javascript:") + pl.col("md5"))
    frame = frame_of([(1, REAL_MD5, "png", "image")])
    page = write_gallery(
        owned_by(hooked, frame), tmp_path / "x.html", thumbnails="remote"
    ).path.read_text(encoding="utf-8")
    assert "javascript:" not in page
    assert "The thumbnail address is not a web link" in page


def test_a_site_without_thumbnails_gets_placeholders(tmp_path):
    frame = frame_of([(1, REAL_MD5, "png", "image")])
    # Local, the default: there is nothing to fetch, so nothing is asked of the site.
    report = write_gallery(owned_by(no_thumbnails(), frame), tmp_path / "x.html")
    page = report.path.read_text(encoding="utf-8")
    assert report.pictured == 0 and report.download is None
    assert "Plain Booru has no thumbnails" in page
    assert "<a " not in page  # no post page to link to


def test_an_empty_gallery_says_what_to_do(ws, tmp_path):
    posts = ws.collect(Query(min_score=10**6))
    page = write_gallery(posts, tmp_path / "none.html").path.read_text(encoding="utf-8")
    assert "No posts match" in page and "Loosen the criteria" in page


def test_a_gallery_stores_its_thumbnails_beside_it_by_default(ws, tmp_path):
    """Local copies, so the page works opened from disk: a page there sends no
    referrer, and e621's CDN refuses an embedded image without one."""
    import shutil

    shutil.rmtree(ws.thumbnail_dir(), ignore_errors=True)  # start from an empty cache
    posts = ws.collect(Query(ratings={"safe"}, sort_by="id_asc"))
    cdn = FakeCdn()
    for post_id, md5, media in posts.df.select("id", "md5", "media_type").iter_rows():
        if media != "flash" and post_id != 3:  # post 3's thumbnail is gone
            cdn.add(f"{md5}.webp", b"webp" * post_id)
    with CdnServer(cdn) as live:
        options = DownloadOptions(
            verify_md5=False,
            cdn=CdnLayout(base_url=live.base_url),
            max_retries=0,
            backoff_base=0.01,
        )
        report = write_gallery(posts, tmp_path / "safe set.html", options=options)
    page = report.path.read_text(encoding="utf-8")
    files = tmp_path / "safe set_files"
    stored = sorted(p.name for p in files.iterdir())
    assert report.thumbnails == "local"
    assert len(stored) == report.pictured == report.download.counts()["ok"]
    assert "static1.e621.net" not in page and "127.0.0.1" not in page
    assert "referrerpolicy" not in page
    assert 'src="safe%20set_files/' in page
    assert "The thumbnail could not be fetched" in page  # post 3
    assert "e621 makes no thumbnail for flash posts" in page
    assert "Opening it sends no requests" in page


# ------------------------------------------------------------------- previews


@pytest.mark.parametrize(
    "criteria",
    [
        {"sort_by": "score_desc"},
        {"require": "cat", "sort_by": "date_asc"},
        {"ratings": {"safe"}, "sort_by": "random", "seed": 7},
        {"min_score": 10**6},
    ],
)
def test_a_preview_is_the_head_of_the_whole_selection(ws, criteria):
    """Ids first and rows second picks the same posts, in the same order, with the
    same columns, as ordering whole rows did."""
    query = Query(**criteria)
    whole = ws.collect(query).df
    assert ws.preview(query, 3).equals(whole.head(3))


def test_a_pool_preview_keeps_the_pool_columns(ws):
    from boorulab import PoolQuery

    pool = ws.collect_pools(PoolQuery()).ids()[0]
    query = Query(pools=(pool,), sort_by="pool_order")
    head = ws.preview(query, 2)
    assert {"pool_id", "pool_position"} <= set(head.columns)
    assert head.equals(ws.collect(query).df.head(2))


# ------------------------------------------------------------------- profiles


def pets(tmp_path) -> Profile:
    return Profile(
        name="pets",
        output_dir=str(tmp_path / "out"),
        query=Query(ratings={"safe"}),
        batches={"cats": Query(require="cat", sort_by="score_desc"), "index": Query(require="dog")},
    )


def test_batch_previews_are_what_a_run_would_take(ws, tmp_path):
    profile = pets(tmp_path)
    previews = ws.preview_batches(profile, n=2)
    for name, posts in previews.items():
        whole = ws.collect(profile.compile_queries([name])[name])
        assert posts.ids() == whole.ids()[:2]
    assert len(previews["cats"]) == 2


def test_profile_galleries_have_an_index(ws, tmp_path):
    profile = pets(tmp_path)
    result = write_profile_galleries(ws, profile, tmp_path / "plan", limit=2, thumbnails="remote")
    plan = ws.plan(profile)
    names = sorted(p.name for p in (tmp_path / "plan").iterdir())
    # A batch called "index" must not overwrite the index page.
    assert names == ["cats.html", "index.html", "index_.html"]
    index = result.index.read_text(encoding="utf-8")
    assert 'href="cats.html"' in index and 'href="index_.html"' in index
    assert f"{plan.posts:,} posts" in index
    cats = (tmp_path / "plan" / "cats.html").read_text(encoding="utf-8")
    total = next(b.posts for b in plan.batches if b.name == "cats")
    assert f"The first 2 of {total} posts" in cats
    assert "sort by score_desc" in cats
    assert f"Downloads into {profile.batch_dest('cats')}" in index
    # The strips send the same referrer as the pages they summarise.
    assert index.count('referrerpolicy="origin"') == index.count("<img ")


def test_profile_galleries_refuse_a_closed_cdn_before_planning(tmp_path):
    closed = type("Owner", (), {"site": with_embedding("never")})()
    with pytest.raises(ConfigError, match="cdn.embedding='never'"):
        write_profile_galleries(closed, pets(tmp_path), tmp_path / "plan", thumbnails="remote")
    assert not (tmp_path / "plan").exists()


def test_the_cli_writes_galleries(ws, tmp_path, capsys):
    from boorulab.__main__ import build_parser

    defaults = build_parser().parse_args(["query", "--gallery", "x.html"])
    assert defaults.thumbnails == "local"  # works opened from disk

    # Remote, so the test asks nothing of the real CDN.
    root = str(ws.paths.root)
    out = tmp_path / "forest.html"
    assert (
        main(
            [
                "query",
                "--root",
                root,
                "--require",
                "cat",
                "--gallery",
                str(out),
                "--gallery-limit",
                "3",
                "--thumbnails",
                "remote",
                "--json",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    reported = json.loads(captured.out.strip().splitlines()[-1])
    assert reported["shown"] == 3 and reported["total"] >= 3
    assert reported["thumbnails"] == "remote"
    assert "served over http(s), not opened from disk" in captured.err
    assert re.search(r"The first 3 of \d+ posts", out.read_text(encoding="utf-8"))

    profile_path = tmp_path / "pets.json"
    pets(tmp_path).save(profile_path)
    assert (
        main(
            [
                "run",
                str(profile_path),
                "--root",
                root,
                "--dry-run",
                "--gallery",
                str(tmp_path / "plan"),
                "--thumbnails",
                "remote",
            ]
        )
        == 0
    )
    assert "galleries: open" in capsys.readouterr().out
    assert (tmp_path / "plan" / "index.html").exists()

    assert (
        main(["run", str(profile_path), "--root", root, "--gallery", str(tmp_path / "plan")]) == 2
    )
    assert "use it with --dry-run" in capsys.readouterr().err
