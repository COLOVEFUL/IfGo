"""棋谱索引在临时文件夹中实测冷建、增量、并发和续看。"""

import asyncio
import hashlib
import json
import os
import threading
from types import SimpleNamespace

from ifgo import library
from ifgo.api import records as records_api
from ifgo.library import RecordIndex
from ifgo.review.jobs import ReviewJob


def test_paged_index_change_cursor_and_persistence(tmp_path, monkeypatch):
    for n in range(65):
        (tmp_path / f"{n}.sgf").write_text(f"(;SZ[9]PB[{n}];B[aa];W[bb])", encoding="utf-8")
    invalid = tmp_path / "broken.sgf"
    invalid.write_bytes(b"invalid")
    scanned = []
    original = library.parse_sgf

    def track(raw):
        scanned.append(raw)
        return original(raw)

    monkeypatch.setattr(library, "parse_sgf", track)

    async def run():
        idx = RecordIndex(tmp_path)
        idx.start()
        await idx.close()
        page = idx.page(0, 30, {})
        assert len(page["items"]) == 30
        assert page["total"] == 65
        assert page["invalid"] == 1
        assert len(scanned) == 66
        last = idx.page(60, 30, {})["items"][-1]
        assert idx.remember(last["file"], last["record_version"], 2)
        await idx.close()
        idx = RecordIndex(tmp_path)
        idx.start()
        await idx.close()
        assert len(scanned) == 66
        assert idx.rows[0]["file"] == last["file"]
        assert idx.rows[0]["cursor"] == 2
        path = tmp_path / last["file"]
        before = path.stat()
        path.write_bytes(path.read_bytes().replace(b"aa", b"cc"))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        invalid.write_bytes(b"(;SZ[13];B[aa])")
        (tmp_path / "new.sgf").write_bytes(b"(;SZ[19])")
        (tmp_path / idx.rows[1]["file"]).unlink()
        idx.start(force=True, verify=True)
        await idx.close()
        assert idx.invalid == 0
        assert len(idx.rows) == 66
        assert len(scanned) == 69
        assert not idx.remember(last["file"], last["record_version"], 1)
        row = next(row for row in idx.rows if row["file"] == last["file"])
        assert row["cursor"] is None
        assert row["record_version"] != last["record_version"]
        idx.path.write_bytes(b"{")
        rebuilt = RecordIndex(tmp_path)
        rebuilt.start()
        await rebuilt.close()
        assert len(rebuilt.rows) == 66
        assert not rebuilt.failed

    asyncio.run(run())


def test_partial_results_while_worker_is_busy(tmp_path, monkeypatch):
    for n in range(50):
        (tmp_path / f"{n}.sgf").write_bytes(b"(;SZ[9])")
    release = threading.Event()
    original = library._read_batch

    def slow(root, batch, existing, verify):
        if len(batch) < 30:
            release.wait(3)
        return original(root, batch, existing, verify)

    monkeypatch.setattr(library, "_read_batch", slow)

    async def run():
        idx = RecordIndex(tmp_path)
        idx.start()
        try:
            await asyncio.wait_for(idx.first.wait(), 2)
            page = idx.page(0, 30, {})
            assert page["scanning"]
            assert page["scanned"] == 30
            assert page["found"] == 50
            assert len(page["items"]) == 30
        finally:
            release.set()
        await idx.close()
        assert len(idx.rows) == 50

    asyncio.run(run())


def test_save_error_remains_visible_until_actual_success(tmp_path):
    async def run():
        (tmp_path / "a.sgf").write_bytes(b"(;SZ[9])")
        index = RecordIndex(tmp_path)
        index.path.mkdir()
        for verify in (False, True, False):
            index.start(force=True, verify=verify)
            await index.close()
            assert index.page(0, 30, {})["error"]
            assert len(index.rows) == 1
        index.path.rmdir()
        index.start(force=True)
        await index.close()
        assert index.path.is_file()
        assert not index.failed

    asyncio.run(run())


def test_only_valid_complete_results_count_in_catalog(tmp_path):
    async def run():
        file = tmp_path / "test.sgf"
        raw = b"(;SZ[9])"
        file.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        job = ReviewJob(file.name, digest, 0, 0, 1, "done", asyncio.Event())
        jobs = {file.name: job}
        index = RecordIndex(tmp_path)
        point = {
            "n": 0,
            "best": None,
            "ownership": [0] * 81,
            "winrate_black": 0.5,
            "score_lead_black": 0,
        }
        data = {
            "record_version": digest,
            "perspective": "black",
            "positions": [point],
            "model": "test",
            "backend": "eigen",
            "visits": 160,
            "pick_version": 2,
            "opening": None,
        }
        cache = file.with_suffix(".analysis.json")
        for overrides in [
            {},
            {"perspective": "white"},
            {"positions": None},
            {"positions": []},
            {"positions": [point | {"ownership": [0] * 80}]},
            {"opening": {"player": 2}},
            {"record_version": "other"},
        ]:
            cache.write_text(json.dumps(data | overrides), encoding="utf8")
            index.start(force=True, verify=True)
            await index.close()
            info = index.page(0, 30, jobs)["items"][0]
            assert info["analysis_status"] == ("none" if overrides else "done")
        job.status = "running"
        assert index.page(0, 30, jobs)["items"][0]["analysis_status"] == "running"
        job.version = "other"
        assert index.page(0, 30, jobs)["items"][0]["analysis_status"] == "none"
        job.status = "done"
        job.version = digest
        cache.unlink()
        index.start(force=True)
        await index.close()
        assert index.page(0, 30, jobs)["items"][0]["analysis_status"] == "none"

    asyncio.run(run())


def test_persist_migrated_views_without_index(tmp_path):
    async def run():
        sgf = tmp_path / "a.sgf"
        sgf.write_bytes(b"(;SZ[9];B[aa])")
        version = hashlib.sha256(sgf.read_bytes()).hexdigest()
        view = {"version": version, "cursor": 1, "time": 100}
        idx = RecordIndex(tmp_path)
        library._write_index(idx.path, {"views": {"a.sgf": view}})
        idx.start()
        await idx.close()
        assert library._read_index(idx.views_path)["views"]["a.sgf"] == view
        assert "views" not in library._read_index(idx.path)
        idx.path.unlink()
        new = RecordIndex(tmp_path)
        new.start()
        await new.close()
        assert new.rows[0]["cursor"] == 1
        sgf.write_bytes(b"(;SZ[9];B[bb])")
        new.start(force=True, verify=True)
        await new.close()
        assert new.rows[0]["cursor"] is None

    asyncio.run(run())


def test_views_retry_and_preserve_damaged_source(tmp_path):
    async def run():
        f = tmp_path / "saved.sgf"
        f.write_bytes(b"(;SZ[9];B[aa])")
        idx = RecordIndex(tmp_path)
        idx.views_path.write_bytes(b"damaged")
        idx.start()
        await idx.close()
        assert next(tmp_path.glob(".record-views-*.bad")).read_bytes() == b"damaged"
        idx.views_path.mkdir()
        assert idx.remember(f.name, idx.rows[0]["record_version"], 1)
        await idx.flush()
        assert idx.failed
        idx.views_path.rmdir()
        idx.start(force=True)
        await idx.close()
        assert not idx.failed
        assert library._read_index(idx.views_path)["views"][f.name]["cursor"] == 1

    asyncio.run(run())


def test_temporary_absence_during_other_cursor_update(tmp_path):
    async def run():
        path = tmp_path / "a.sgf"
        raw = b"(;SZ[9];B[aa];W[])"
        version = hashlib.sha256(raw).hexdigest()
        path.write_bytes(raw)
        (tmp_path / "b.sgf").write_bytes(raw)
        idx = RecordIndex(tmp_path)
        idx.start()
        await idx.close()
        assert idx.remember("a.sgf", version, 2)
        await idx.flush()
        path.unlink()
        idx.start(force=True)
        await idx.close()
        assert idx.remember("b.sgf", version, 1)
        await idx.close()
        path.write_bytes(raw)
        idx = RecordIndex(tmp_path)
        idx.start()
        await idx.close()
        assert {r["file"]: r["cursor"] for r in idx.rows} == {"a.sgf": 2, "b.sgf": 1}

    asyncio.run(run())


def test_incremental_ranking_matches_full_order(tmp_path, monkeypatch):
    def compare(index):
        def recent(file):
            item = index.entries[file]
            pos = index.views.get(file, {})
            t = pos["time"] if pos.get("version") == item["version"] else 0
            return max(t, item["sig"][0]), file

        names = sorted((k for k, e in index.entries.items() if e["item"]), key=recent, reverse=True)
        pages = [index.page(i, 13, {})["items"] for i in range(0, len(names), 13)]
        assert [r["file"] for page in pages for r in page] == names
        assert len(index._rank) == len(index._order) == len(names)
        assert index.invalid == len(index.entries) - len(names)

    async def run():
        idx = RecordIndex(tmp_path)
        for n in range(157):
            f = tmp_path / f"{n}.sgf"
            f.write_bytes(b"(;SZ[9];B[aa])" if n % 12 else b"bad")
            os.utime(f, (100000, 100000))
        idx.start()
        await idx.close()
        compare(idx)
        calls = []
        original = idx._update_rows

        def track(batch):
            calls.append(len(batch))
            original(batch)

        monkeypatch.setattr(idx, "_update_rows", track)
        idx.start(force=True, verify=True)
        await idx.close()
        assert calls == []
        for n in [5, 65, 33, 5]:
            key = f"{n}.sgf"
            assert idx.remember(key, idx.entries[key]["version"], 1)
            compare(idx)
        assert calls == [1] * 4
        for n in range(32):
            (tmp_path / f"{n}.sgf").unlink()
        (tmp_path / "65.sgf").rename(tmp_path / "65b.sgf")
        (tmp_path / "36.sgf").write_bytes(b"(;SZ[9])")
        (tmp_path / "33.sgf").write_bytes(b"bad")
        idx.start(force=True, verify=True)
        await idx.close()
        compare(idx)
        fresh = RecordIndex(tmp_path)
        fresh.start()
        await fresh.close()
        compare(fresh)
        assert fresh.rows == idx.rows

    asyncio.run(run())


def test_remember_during_initial_inventory(tmp_path, monkeypatch):
    async def run():
        for i in range(95):
            (tmp_path / f"{i}.sgf").write_bytes(b"(;SZ[9];B[aa])" if i < 90 else b"bad")
        seed = RecordIndex(tmp_path)
        seed.start()
        await seed.close()
        previous = library._inventory
        started, release = threading.Event(), threading.Event()

        def slow(root):
            started.set()
            assert release.wait(5)
            return previous(root)

        monkeypatch.setattr(library, "_inventory", slow)
        current = RecordIndex(tmp_path)
        current.start()
        try:
            assert await asyncio.to_thread(started.wait, 5)
            assert current.remember("0.sgf", seed.entries["0.sgf"]["version"], 1)
            await current.flush()
        finally:
            release.set()
        await current.close()
        for again in (False, True):
            if again:
                current.start(force=True, verify=True)
                await current.close()
            assert current.invalid == 5
            assert current.scanned == 95
            assert current.rows[0]["file"] == "0.sgf"
            assert current.rows[0]["cursor"] == 1
            names = [r["file"] for i in range(0, 90, 30) for r in current.page(i, 30, {})["items"]]
            assert len(names) == 90
            assert len(set(names)) == 90

    asyncio.run(run())


def test_combined_filter_all_pages():
    from ifgo.records.filters import matching  # noqa: PLC0415

    rows = [
        {
            "file": f"game-{n:03}.sgf",
            "black": "林棋手",
            "white": "Max",
            "date": f"2026-12-{n % 28 + 1:02}",
            "size": 19,
            "result": "B+R",
            "record_version": "v",
            "analyzed": True,
        }
        for n in range(82)
    ]
    rows[-1].update(white="FoxTarget", size=9, result="W+0.5")
    selected = matching(
        rows,
        {},
        player="fOXt",
        size=9,
        winner="W",
        since=rows[-1]["date"],
        until=rows[-1]["date"],
        analysis="done",
    )
    assert [row["file"] for row in selected] == ["game-081.sgf"]
    assert not matching(rows, {("game-081.sgf", "v"): "running"}, player="target", analysis="done")
    assert len(matching(rows, {}, player="林", winner="B")) == 81


def test_filter_reports_progress_at_snapshot(monkeypatch):
    async def run():
        first = asyncio.Event()
        first.set()
        index = SimpleNamespace(
            rows=[],
            first=first,
            start=lambda **_kw: None,
            page=lambda *_args: {"revision": len(index.rows), "scanning": not index.rows},
        )
        state = SimpleNamespace(reviews=SimpleNamespace(active={}))
        monkeypatch.setattr(records_api, "library_index", lambda: index)
        monkeypatch.setattr(records_api, "current_state", lambda: state)

        def match(rows, *args, **kwargs):
            index.rows[:] = [{"file": "match.sgf"}]
            return rows

        monkeypatch.setattr(records_api, "matching", match)
        partial = await records_api.records(meta=True, player="match")
        assert partial == {"revision": 0, "scanning": True, "total": 0, "items": []}
        complete = await records_api.records(meta=True, player="match")
        assert not complete["scanning"]
        assert complete["total"] == 1

    asyncio.run(run())
