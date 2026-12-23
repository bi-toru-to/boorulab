"""The thumbnail cache is kept to a size (:mod:`boorulab.thumbnail_cache`)."""

from __future__ import annotations

import os
import time

from boorulab import thumbnail_cache as cache


def _thumbs(folder, n, size=1000):
    paths = []
    now = time.time()
    for i in range(n):
        md5 = f"{i:032x}"
        path = folder / md5[:2] / f"{md5}.webp"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        os.utime(path, (now - 10_000 + i, now - 10_000 + i))  # hours old, older first
        paths.append(path)
    return paths


def test_the_least_recently_shown_go_first(tmp_path):
    paths = _thumbs(tmp_path, 10)
    (tmp_path / "ab").mkdir()
    (tmp_path / "ab" / "x.webp.part").write_bytes(b"x" * 5000)  # a fetch in progress
    cache.shown(paths[0])  # the oldest, shown just now

    removed = cache.prune(tmp_path, limit=6000)

    left = {p for p in paths if p.exists()}
    assert removed == 5 and len(left) == 5
    assert paths[0] in left and paths[9] in left and paths[1] not in left
    assert (tmp_path / "ab" / "x.webp.part").exists()


def test_within_the_limit_nothing_goes(tmp_path):
    paths = _thumbs(tmp_path, 3)
    assert cache.prune(tmp_path, limit=10_000) == 0
    assert all(p.exists() for p in paths)


def test_a_fetch_prunes_when_enough_was_written(tmp_path):
    _thumbs(tmp_path, 10)
    # The first write to a folder prunes it; then not until a twentieth of the limit.
    assert cache.written(tmp_path, 10, limit=6000) == 5
    _thumbs(tmp_path / "more", 0)
    assert cache.written(tmp_path, 100, limit=6000) == 0
    assert cache.written(tmp_path, 300, limit=6000) == 0  # under the limit again


def test_a_workspace_keeps_its_cache_within_the_limit(tmp_path, monkeypatch):
    from boorulab import Workspace
    from boorulab.db import build_database
    from boorulab.download.report import DownloadReport

    from . import fixtures

    fixtures.write_all(tmp_path / "samples")
    build_database(tmp_path)
    ws = Workspace(tmp_path).load_db()
    _thumbs(ws.thumbnail_dir(), 10)
    report = DownloadReport.empty()
    report.bytes_downloaded = 1000
    monkeypatch.setattr(type(ws), "download", lambda self, *a, **k: report)

    ws.fetch_thumbnails(ws.collect(__import__("boorulab").Query()), cache_limit=6000)

    assert len(cache.cached_files(ws.thumbnail_dir())) == 5
