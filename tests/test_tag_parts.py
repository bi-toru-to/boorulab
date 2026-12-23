"""Tag-file ops, the tag writer and the Workspace's query and saving methods, each tested
where it is defined, on the shared fixture database."""

from __future__ import annotations

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.errors import ConfigError, UsageError
from boorulab.options import TagFileOptions
from boorulab.tagfiles.choose_ops import Categories, Drop, Limit
from boorulab.tagfiles.line_ops import Join
from boorulab.tagfiles.pipeline import TagPipeline
from boorulab.tagfiles.text_ops import Prefix, UnderscoresToSpaces
from boorulab.tag_writer import _as_pipeline, _write_one, write_tag_files
from boorulab.workspace.querying import _required_ids
from boorulab.workspace.saving import _profile, thumbnail_options

from . import fixtures


@pytest.fixture(scope="module")
def ws(tmp_path_factory) -> Workspace:
    from boorulab.db import build_database

    root = tmp_path_factory.mktemp("tag_parts")
    fixtures.write_all(root / "samples")
    build_database(root)
    return Workspace(root).load_db()


def lines(ws, *ops) -> dict[int, str]:
    pipeline = TagPipeline(ops=(*ops, Join(sep=" ")))
    return dict(pipeline.lines(ws.collect(Query(require="cat")), ws.vocab).iter_rows())


def test_choosing_ops_keep_drop_and_limit_tags(ws):
    assert lines(ws, Categories(names=("species",)))[1] == "cat"
    assert "solo" not in lines(ws, Drop(names=("solo",)))[1].split()
    assert "outdoors" not in lines(ws, Drop(names=("out*",)))[1].split()
    assert len(lines(ws, Limit(n=1))[1].split()) == 1


def test_text_ops_rewrite_each_tag(ws):
    got = lines(ws, Categories(names=("species",)), Prefix(text="a ", category="species"))
    assert got[1] == "a cat"
    spaced = TagPipeline(ops=(Categories(names=("meta",)), UnderscoresToSpaces(), Join(sep=", ")))
    texts = dict(spaced.lines(ws.collect(Query(require="3d_(artwork)")), ws.vocab).iter_rows())
    assert "3d (artwork)" in next(iter(texts.values()))


def test_the_writer_takes_a_pipeline_options_or_nothing(ws, tmp_path):
    assert isinstance(_as_pipeline(None), TagPipeline)
    assert isinstance(_as_pipeline(TagFileOptions()), TagPipeline)
    with pytest.raises(ConfigError, match="pass dest="):
        _as_pipeline(str(tmp_path))
    report = write_tag_files(ws.collect(Query(require="cat")), dest=tmp_path, vocab=ws.vocab)
    written = report.df.filter(pl.col("status") == "written")
    assert written.height == len(report) > 0
    again = write_tag_files(ws.collect(Query(require="cat")), dest=tmp_path, vocab=ws.vocab)
    assert set(again.df["status"]) == {"unchanged"}


def test_a_sidecar_is_rewritten_only_when_it_changes(tmp_path):
    path = str(tmp_path / "1.txt")
    assert _write_one(path, b"cat solo") == "written"
    assert _write_one(path, b"cat solo") == "unchanged"
    assert _write_one(path, b"cat") == "written"
    assert (tmp_path / "1.txt").read_bytes() == b"cat"


def test_querying_reads_required_tags_and_pages(ws):
    ids = _required_ids(Query(require="cat, solo | dog"), ws.vocab)
    assert sorted(ids) == sorted(
        ws.vocab.resolve("cat") + ws.vocab.resolve("solo") + ws.vocab.resolve("dog")
    )
    assert _required_ids(Query(), ws.vocab) == []
    everything = ws.count(Query())
    first, rest = ws.page(Query(), 0, 2), ws.page(Query(), 2, everything)
    assert first.posts.df.height == 2
    assert not set(first.posts.ids()) & set(rest.posts.ids())


def test_saving_names_thumbnails_by_md5_and_reads_profiles(ws, tmp_path):
    options = thumbnail_options(ws.site)
    assert options.filename == "{md5}" and options.cdn.variant == ws.site.cdn.thumbnail
    with pytest.raises(ConfigError):
        thumbnail_options(ws.site, variant="no_such_variant")
    with pytest.raises(UsageError, match="a Profile or the path"):
        _profile(42)
