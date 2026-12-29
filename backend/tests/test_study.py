"""以隔离 ASGI 棋谱、独立目标和真实事务验证跨谱复练。"""

import asyncio
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ifgo import main
from ifgo.backup import backup, prepare_upgrade, restore, verify
from ifgo.engine_protocol import Analysis
from ifgo.errors import OperationError
from ifgo.study import store
from ifgo.study.models import AttemptRequest, Diagram, Evaluation, Ply, Snapshot, StudyStone
from test_factory import call, engine, running

FINGERPRINT = "c" * 64


def sample():
    d = Diagram(
        size=9,
        komi=6.5,
        color=2,
        initial_player=1,
        initial_stones=[],
        moves=[Ply(color=1, point=1)],
    )
    value = Evaluation(winrate_black=0.6, score_lead_black=1)
    return Snapshot(
        diagram=d,
        record_version="a" * 64,
        played=None,
        best=0,
        before=value,
        top=Evaluation(winrate_black=0.2, score_lead_black=-6),
        after=value,
        model="lite",
        backend="eigen",
        visits=160,
        fingerprint=FINGERPRINT,
    )


def fixture(root):
    sgf = root / "s.sgf"
    sgf.write_bytes(b"(;SZ[9]KM[6.5]PB[private];B[ba];W[];B[dd]C[private comment])")
    digest = hashlib.sha256(sgf.read_bytes()).hexdigest()
    metadata = {
        "record_version": digest,
        "visits": 160,
        "model": "lite",
        "backend": "eigen",
        "file": "s.sgf",
        "fingerprint": FINGERPRINT,
    }
    values = [
        {"n": n, "best": None, "ownership": [0] * 81, "winrate_black": 0.6, "score_lead_black": 1}
        for n in range(4)
    ]
    values[1]["best"] = {"point": 0, "winrate_black": 0.2, "score_lead_black": -6}
    sgf.with_suffix(".analysis.json").write_text(
        json.dumps(
            {
                **metadata,
                "positions": values,
                "perspective": "black",
                "pick_version": 2,
                "opening": None,
            }
        )
    )
    return {
        **metadata,
        "point": None,
        "n": 2,
        "basis": {"point": 0, "before": [0.6, 1], "best": [0.2, -6], "after": [0.6, 1]},
    }


def test_collect_replay_export_and_version(tmp_path):
    async def check():
        source = tmp_path / "one"
        source.mkdir()
        req = fixture(source)
        mgr = engine()
        app = main.create_app(records=source, engine=mgr)
        async with running(app):
            await call(app, "game/new", {"size": 13})
            before = (await call(app))["session"]["revision"]
            await call(app, "study/exercises", req | {"fingerprint": "f" * 64}, 409)
            card = await call(app, "study/exercises", req)
            assert await call(app, "study/exercises", req) == card
            key = card["edition"]
            (source / "s.sgf").unlink()
            response = await app.state.ifgo.study.run(store.view, key)
            assert len(response.diagram.moves) == 1
            assert response.grid[1] == 1
            assert "best" not in response.model_dump_json()
            attempt = {
                "edition": key,
                "action": "play",
                "point": 1,
                "request_id": "1" * 32,
                "revision": 0,
            }
            await call(app, "study/attempts", attempt, 400)
            attempt["point"] = 0
            result = await call(app, "study/attempts", attempt)
            assert result["history"][0]["grade"] == "preferred"
            assert result["card"]["stage"] == 1
            assert await call(app, "study/attempts", attempt) == result
            await call(app, "study/attempts", attempt | {"point": 4}, 409)
            attempt.update(point=2, revision=1, request_id="2" * 32)
            result = await call(app, "study/attempts", attempt)
            assert result["history"][0]["status"] == "unscored"
            assert result["card"]["revision"] == 1
            await call(
                app, "study/attempts", attempt | {"revision": 0, "request_id": "8" * 32}, 409
            )
            entries = (await call(app, "study/week"))["entries"]
            assert [e["grade"] for e in entries] == ["preferred", None]
            assert set(entries[0]) == {"edition", "at", "grade", "loss"}
            await check_versions(app, mgr, attempt, key)
            archive = await call(app, "study/export")
            assert "private" not in archive["body"]
            assert (await call(app))["session"]["revision"] == before
            assert not list(source.glob("*.sgf"))
        await verify_transfer(source, tmp_path, archive, key)

    asyncio.run(check())


async def check_versions(app, mgr, attempt, key):
    e = SimpleNamespace(
        ready=True,
        fingerprint=FINGERPRINT,
        is_gpu=False,
        model=Path("lite"),
        backend="eigen",
        analyze=AsyncMock(return_value=Analysis(1, 0.4, 2, [0] * 81)),
    )
    mgr.engine = e
    retry = await call(app, "study/retry", {"request_id": attempt["request_id"]})
    assert retry["card"]["revision"] == 2
    assert len(retry["history"]) == 2
    assert retry["history"][0]["grade"] == "bad"
    assert e.analyze.await_args.args[0] == [(1, 1), (2, 2)]
    e.fingerprint = "e" * 64
    e.analyze.return_value = Analysis(
        2,
        0.3,
        1,
        [0] * 81,
        best_moves=[{"order": 0, "point": 5, "winrate_black": 0.1, "score_lead_black": -1}],
    )
    manage = {"edition": key, "action": "reanalyze"}
    versions = (await call(app, "study/manage", manage))["cards"]
    other = next(c for c in versions if not c["active"])
    assert other["number"] == 2
    assert not other["attempts"]
    await call(app, "study/manage", {"edition": other["edition"], "action": "activate"})
    old = await app.state.ifgo.study.run(store.answer, key)
    assert old.answer.best == 0
    assert len(old.history) == 2


async def verify_transfer(source, tmp_path, archive, key):
    folder = backup(source, tmp_path / "choice", tmp_path / "backups")
    result_dir = restore(folder, tmp_path / "restored", ("study",))
    restored = store.StudyStore(result_dir / "records")
    assert (await restored.run(store.dump)).body == archive["body"]
    target = main.create_app(records=tmp_path / "two", engine=engine())
    async with running(target):
        await call(target, "study/import", archive | {"body": "[]"}, 400)
        bad = json.loads(archive["body"])
        bad[1]["answer"]["diagram"]["moves"][0]["point"] = 100
        invalid = json.dumps(bad)
        await call(
            target,
            "study/import",
            archive | {"body": invalid, "checksum": hashlib.sha256(invalid.encode()).hexdigest()},
            400,
        )
        assert not (await call(target, "study/cards"))["cards"]
        loaded = await call(target, "study/import", archive)
        assert len(loaded["cards"]) == 2
        await call(target, "study/import", archive, 409)
        cards = await call(target, "study/manage", {"edition": key, "action": "archive"})
        assert all(c["archived"] for c in cards["cards"])
        await call(target, "study/manage", {"edition": key, "action": "delete"}, 409)
        cards = await call(
            target, "study/manage", {"edition": key, "action": "delete", "confirm": True}
        )
        assert not cards["cards"]


def test_two_pending_and_recovery(tmp_path):
    async def check():
        db = store.StudyStore(tmp_path)
        snap = sample()
        card = await db.run(store.create, snap, 10)
        assert card.due == 10 + store.DAY

        def action(i, revision=0):
            return AttemptRequest(
                edition=card.edition,
                revision=revision,
                request_id=str(i) * 32,
                action="play",
                point=0,
            )

        a, b = await asyncio.gather(*(db.run(store.begin_attempt, action(i), 20) for i in [1, 2]))
        assert await db.run(store.begin_attempt, action(1), 21) is None
        for pair in [b, a]:
            await db.run(store.finish, *pair, snap.top, 30)
        data = await db.run(store.answer, card.edition)
        assert sum(x.advanced for x in data.history) == 1
        assert data.card.due == 30 + 3 * store.DAY
        await db.run(store.begin_attempt, action(3, 1), 40)
        second = store.StudyStore(tmp_path)
        data = await second.run(store.answer, card.edition)
        assert data.history[0].status == "interrupted"
        assert data.card.revision == 1
        pending = await second.run(store.retry, "3" * 32)
        data = await second.run(store.finish, *pending, snap.top, 50)
        assert data.card.due == 50 + 7 * store.DAY
        assert data.card.stage == 2
        pending = await second.run(store.begin_attempt, action(4, 2), 60)
        assert (
            await second.run(store.finish, *pending, snap.top, 70)
        ).card.due == 70 + 14 * store.DAY

    asyncio.run(check())


def test_invalid_snapshot_and_storage_failure(tmp_path, monkeypatch):
    async def check():
        db = store.StudyStore(tmp_path)
        snap = sample()
        snap.diagram.initial_player = 2
        snap.diagram.initial_stones = [StudyStone(color=1, point=0)]
        snap.diagram.moves = [
            Ply(color=2, point=1),
            Ply(color=1, point=None),
            Ply(color=2, point=9),
        ]
        snap.diagram.color = 1
        snap.best = None
        snap.played = 2
        card = await db.run(store.create, snap, 100)
        assert (await db.run(store.view, card.edition)).grid[0] == 0

        def fail(*_a, **_kw):
            raise sqlite3.OperationalError

        monkeypatch.setattr(sqlite3, "connect", fail)
        with pytest.raises(OperationError, match=r"study\.storage"):
            await db.run(store.create, snap, 110)

    asyncio.run(check())


@pytest.mark.parametrize("bad", ["duplicate", "current", "stage", "date", "range", "silent"])
def test_import_checks_schedule(tmp_path, bad):
    async def run():
        db = store.StudyStore(tmp_path)
        snap = sample()
        c = await db.run(store.create, snap, 100)
        req = AttemptRequest(
            edition=c.edition, revision=0, request_id="1" * 32, action="play", point=0
        )
        pending = await db.run(store.begin_attempt, req, 101)
        await db.run(store.finish, *pending, snap.top, 102)
        export = await db.run(store.dump)
        rows = json.loads(export.body)
        entry = rows[0]
        if bad == "duplicate":
            entry["history"].append(entry["history"][0] | {"request_id": "2" * 32})
            entry["card"]["attempts"] += 1
        elif bad == "current":
            entry["history"][0]["revision"] = 1
        elif bad == "range":
            entry["card"]["revision"] = 2147483648
        elif bad == "silent":
            entry["history"][0].update(advanced=False, advanced_at=None)
            entry["card"].update(stage=0, revision=0, due=100 + store.DAY)
        elif bad == "stage":
            entry["card"]["stage"] = 3
        else:
            entry["card"]["due"] += 1
        export.body = json.dumps(rows)
        export.checksum = hashlib.sha256(export.body.encode()).hexdigest()
        root = tmp_path / "target"
        root.mkdir()
        fresh = store.StudyStore(root)
        with pytest.raises(OperationError, match="invalid"):
            await fresh.run(store.restore_export, export)
        assert not (await fresh.run(store.catalog, 0)).cards

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["board", "active", "source", "due", "missing_fk"])
def test_backup_checks_study_records(tmp_path, kind):
    folder = tmp_path / "source"
    folder.mkdir()
    db = store.StudyStore(folder)
    asyncio.run(db.run(store.create, sample(), 10))
    archive = backup(folder, tmp_path / "choice", tmp_path / "snapshots")

    def damage(path):
        with closing(sqlite3.connect(path)) as check, check:
            if kind == "board":
                check.execute(
                    "UPDATE editions SET snapshot=json_set(snapshot, '$.diagram.moves[0].point',81)"
                )
            elif kind == "missing_fk":
                check.executescript("""
                DROP TABLE attempts;
                CREATE TABLE attempts(id TEXT PRIMARY KEY,
                    edition TEXT NOT NULL,body TEXT NOT NULL);
                CREATE INDEX history ON attempts(edition);
                """)
            elif kind == "active":
                check.execute("UPDATE exercises SET active='bad'")
            elif kind == "source":
                check.execute("UPDATE exercises SET source='bad'")
            else:
                check.execute("UPDATE editions SET due=0")

    damage(db.path)
    with pytest.raises(ValueError, match="学习库"):
        backup(folder, tmp_path / "choice", tmp_path / "snapshots")
    altered = archive / "records/study.sqlite3"
    damage(altered)
    manifest = archive / "manifest.json"
    doc = json.loads(manifest.read_text("utf-8"))
    doc["files"]["records/study.sqlite3"] = {
        "bytes": altered.stat().st_size,
        "sha256": hashlib.sha256(altered.read_bytes()).hexdigest(),
    }
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="学习库"):
        verify(archive)
    with pytest.raises(ValueError, match="学习库"):
        restore(archive, tmp_path / "dest", ("study",))
    assert not (tmp_path / "dest").exists()


def test_invalid_initial_import_allows_backup_and_upgrade(tmp_path):
    records = tmp_path / "records"
    records.mkdir()
    (records / "game.sgf").write_bytes(b"(;SZ[9])")
    bad = {"body": "[]", "format": 1, "checksum": "a" * 64}

    async def run():
        app = main.create_app(records=records, engine=engine())
        async with running(app):
            await call(app, "study/import", bad, 400)

    asyncio.run(run())
    archive = backup(records, tmp_path / "choice", tmp_path / "backups")
    verify(archive)
    prepare_upgrade(records, tmp_path / "choice", tmp_path)
    assert (tmp_path / ".prepared-build").is_file()
    assert (records / "game.sgf").read_bytes() == b"(;SZ[9])"


def test_orphan_attempt_prevents_online_transfer_and_edits(tmp_path):
    async def run():
        db = store.StudyStore(tmp_path)
        snap = sample()
        card = await db.run(store.create, snap, 10)
        req = AttemptRequest(
            edition=card.edition, revision=0, request_id="1" * 32, action="reveal", point=None
        )
        pending = await db.run(store.begin_attempt, req, 12)
        await db.run(store.finish, *pending, None, 13)
        with closing(sqlite3.connect(db.path)) as conn, conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                """UPDATE attempts SET edition=?,
                body=json_set(body,'$.edition',?)""",
                ("b" * 32, "b" * 32),
            )
        damaged = db.path.read_bytes()
        for reader in (db, store.StudyStore(tmp_path)):
            for fn, args in ((store.catalog, (11,)), (store.dump, ()), (store.create, (snap, 15))):
                with pytest.raises(OperationError, match="invalid"):
                    await reader.run(fn, *args)
        assert db.path.read_bytes() == damaged

    asyncio.run(run())


def test_desk_due_summary(tmp_path, monkeypatch):
    async def check():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            assert (await call(app, "study/due"))["count"] == 0
            assert not (tmp_path / "study.sqlite3").exists()
            card = await call(app, "study/exercises", fixture(tmp_path))
            assert (await call(app, "study/due"))["upcoming"] == card["due"]
            monkeypatch.setattr(store, "now", lambda: card["due"])
            assert (await call(app, "study/due"))["count"] == 1
            await call(app, "study/manage", {"edition": card["edition"], "action": "archive"})
            assert (await call(app, "study/due"))["count"] == 0

    asyncio.run(check())
