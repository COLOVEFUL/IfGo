"""盘点和清理只在独立工作树验证。"""

import asyncio
import json
import threading

import pytest

from ifgo import main, storage_usage
from ifgo.errors import OperationError
from ifgo.review.jobs import ReviewReq
from ifgo.review_cache import _line
from test_factory import call, engine, running


def artifacts(root):
    meta = {"file": "library/test.sgf", "record_version": "a" * 64, "perspective": "black"}
    folder = root / "library"
    folder.mkdir(parents=True)
    for name in ("test.sgf", "arbitrary.analysis.json", "test.analysis.json.tmp"):
        (folder / name).write_bytes(b"private")
    full = folder / "test.analysis.json"
    partial = folder / "test.analysis.partial.ndjson"
    full.write_text(json.dumps(meta | {"positions": []}))
    partial.write_bytes(_line(meta) + b"truncated")
    for name in ("study.sqlite3", ".record-views.json", ".trials.json", ".unfinished.json"):
        (root / name).write_bytes(b"private")
    return full, partial


def test_clean_only_confirmed_snapshot(tmp_path):
    root = tmp_path / "home"
    full, partial = artifacts(root)
    usage = storage_usage.inspect_space(root)
    assert usage.records.count == 1
    assert usage.analysis.count == 2
    assert usage.analysis.removable == 1
    assert usage.partial.removable == 1
    assert usage.study.size == 7
    req = storage_usage.CleanRequest(category="analysis", stamp=usage.analysis.stamp, confirm=False)
    with pytest.raises(OperationError):
        storage_usage.inspect_space(root, req)
    assert full.is_file()
    req.confirm = True
    full.write_bytes(full.read_bytes() + b" ")
    with pytest.raises(OperationError):
        storage_usage.inspect_space(root, req)
    before = {
        path: path.read_bytes() for path in root.rglob("*") if path.is_file() and path != full
    }
    req.stamp = storage_usage.inspect_space(root).analysis.stamp
    after = storage_usage.inspect_space(root, req)
    assert not full.exists()
    assert after.analysis.removable == 0
    assert after.partial.count == 1
    assert all(file.read_bytes() == raw for file, raw in before.items())
    assert partial.is_file()


def test_never_clean_hardlinks_or_reparse_dirs(tmp_path, monkeypatch):
    root = tmp_path / "home"
    full, partial = artifacts(root)
    link = tmp_path / "outside.txt"
    link.hardlink_to(full)
    assert storage_usage.inspect_space(root).analysis.removable == 0
    original = storage_usage.link
    inode = partial.parent.lstat().st_ino
    monkeypatch.setattr(storage_usage, "link", lambda info: info.st_ino == inode or original(info))
    assert storage_usage.inspect_space(root).partial.removable == 0
    assert partial.exists()
    assert full.read_bytes() == link.read_bytes()


def test_clean_action_blocks_overlapping_analysis(tmp_path, monkeypatch):
    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        started, release = threading.Event(), threading.Event()
        async with running(app):
            meta = {"file": "test.sgf", "record_version": "a" * 64, "perspective": "black"}
            file = tmp_path / "test.analysis.partial.ndjson"
            file.write_bytes(_line(meta))
            report = await call(app, "storage/usage", {})
            req = {"category": "partial", "stamp": report["partial"]["stamp"], "confirm": True}
            await call(app, "storage/clear", req | {"path": "other"}, 422)
            jobs = app.state.ifgo.reviews
            async with jobs.control("test.sgf"):
                await call(app, "storage/clear", req, 409)
            original = storage_usage.inspect_space

            def slow(root, request):
                started.set()
                assert release.wait(5)
                return original(root, request)

            monkeypatch.setattr(storage_usage, "inspect_space", slow)
            task = asyncio.create_task(call(app, "storage/clear", req))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                with pytest.raises(OperationError, match="busy"):
                    await jobs.submit(ReviewReq(file="test.sgf"))
                await call(app, "storage/clear", req, 409)
            finally:
                release.set()
            result = await task
            assert result["partial"]["count"] == 0
            assert not jobs.cleaning
            assert not file.exists()

    asyncio.run(run())


def test_unverified_analysis_files_are_preserved(tmp_path):
    protected = []
    for i, version in enumerate([True, {}, ["fake"], 1, " ", "v", None, "a" * 63, "z" * 64]):
        meta = {"record_version": version, "file": f"x{i}.sgf", "perspective": "black"}
        full = tmp_path / f"x{i}.analysis.json"
        partial = tmp_path / f"x{i}.analysis.partial.ndjson"
        full.write_text(json.dumps(meta | {"positions": []}))
        partial.write_bytes(_line(meta))
        protected.extend((full, partial))
    report = storage_usage.inspect_space(tmp_path)
    for key in ["analysis", "partial"]:
        assert getattr(report, key).removable == 0
        req = storage_usage.CleanRequest(
            category=key, stamp=getattr(report, key).stamp, confirm=True
        )
        storage_usage.inspect_space(tmp_path, req)
    assert all(file.is_file() for file in protected)
