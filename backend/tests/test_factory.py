"""真实 ASGI 生命周期，使用不同的棋谱库、引擎和单调时钟。"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from ifgo import contracts as wire
from ifgo import library, main, runtime, settings
from ifgo.katago import Analysis, EngineError, EngineManager
from ifgo.recovery import RecoveryStore
from ifgo.review.jobs import ReviewJob


def test_import_does_not_create_directories(tmp_path):
    package = tmp_path / "backend/src/ifgo"
    shutil.copytree(
        Path(main.__file__).parent, package, ignore=shutil.ignore_patterns("__pycache__")
    )
    env = dict(os.environ, PYTHONPATH=str(package.parent), PYTHONDONTWRITEBYTECODE="1")
    env.pop("IFGO_RECORDS", None)
    subprocess.run(
        [sys.executable, "-c", "from ifgo.main import create_app; create_app()"],
        cwd=tmp_path,
        env=env,
        check=True,
    )
    assert not (tmp_path / "records").exists()
    assert not (tmp_path / "backend/engines").exists()


def engine():
    return SimpleNamespace(
        ensure_started=AsyncMock(),
        analyze=AsyncMock(),
        status=lambda: EngineManager().status() | {"available": True},
        begin_shutdown=Mock(),
        shutdown=AsyncMock(),
        engine=None,
    )


@asynccontextmanager
async def running(app):
    incoming = asyncio.Queue()
    outgoing = asyncio.Queue()
    task = asyncio.create_task(app({"type": "lifespan", "state": {}}, incoming.get, outgoing.put))
    await incoming.put({"type": "lifespan.startup"})
    start = await outgoing.get()
    assert start["type"] == "lifespan.startup.complete", start
    try:
        yield
    finally:
        await incoming.put({"type": "lifespan.shutdown"})
        await task
        assert (await outgoing.get())["type"] == "lifespan.shutdown.complete"


async def call(app, path="state", body=None, status=200, *, headers=()):
    scope = {
        "type": "http",
        "scheme": "http",
        "method": "POST" if body is not None else "GET",
        "path": "/api/" + path,
        "client": ("127.0.0.1", 55555),
        "headers": [
            (b"content-type", b"application/json"),
            (b"host", b"127.0.0.1:9999"),
            (b"origin", b"http://127.0.0.1:9999"),
            *headers,
        ],
        "query_string": b"",
    }
    send = AsyncMock()
    await app(
        scope,
        AsyncMock(return_value={"type": "http.request", "body": json.dumps(body).encode()}),
        send,
    )
    start, response = (c.args[0] for c in send.await_args_list)
    assert start["status"] == status, response
    return json.loads(response["body"])


def test_ifgo_identity_rejects_legacy_pages(tmp_path, monkeypatch):
    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            assert await call(app, "build") == {"app": "IfGo", "build": "source", "protocol": 4}
            assert app.openapi()["info"]["title"] == "如弈 · IfGo"
            old = (b"x-playgo-build", b"source/3")
            current = (b"x-ifgo-build", b"source/4")
            for headers in ([old], [old, current], [current, current], [(current[0], old[1])]):
                error = await call(app, "game/new", {}, 409, headers=headers)
                assert error["detail"]["code"] == "app.version_mismatch"
            assert (await call(app))["game"] is None
            await call(app, "game/new", {"size": 9}, headers=[current])
            monkeypatch.setattr(settings, "BUILD_ID", "test-build")
            await call(app, "game/undo", {}, 409)
            await call(app, "game/undo", {}, 409, headers=[current])

    asyncio.run(run())


def test_two_apps_byoyomi_and_restart(tmp_path):
    async def scenario():
        a, b = engine(), engine()
        clock = [100.0]
        left = main.create_app(
            records=tmp_path / "a", engine=a, clock=lambda: clock[0], recovery=RecoveryStore()
        )
        right = main.create_app(records=tmp_path / "b", engine=b, clock=lambda: 99.0)
        async with running(right):
            async with running(left):
                await asyncio.gather(
                    call(left, "game/new", {"size": 9, "time_preset": "blitz"}),
                    call(right, "game/new", {"size": 13}),
                )
                snap = await call(right)
                assert snap["game"]["size"] == 13
                clock[0] += 336
                rev = (await call(left))["session"]["revision"]
                await call(left, "game/suspend", {"revision": snap["session"]["revision"]}, 409)
                await call(left, "game/suspend", {"revision": rev})
                assert (await call(left))["session"]["paused"]["size"] == 9
                assert runtime.active.get() is None
            a.shutdown.assert_awaited_once()
            b.shutdown.assert_not_awaited()
            assert (await call(right)) == snap
            resumed = main.create_app(records=tmp_path / "a", engine=engine(), clock=lambda: 777.0)
            async with running(resumed):
                rev = (await call(resumed))["session"]["revision"]
                await call(resumed, "game/restore", {"revision": rev})
                game = (await call(resumed))["game"]
                assert game["size"] == 9
                black = game["clocks"]["1"]
                assert black["in_byo"]
                assert black["byo_periods"] == 2
                assert black["byo_left"] == 24
                assert (await call(right)) == snap
        b.shutdown.assert_awaited_once()

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_all_game_writes_check_seen_revision(tmp_path):
    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            await call(app, "game/new", {"size": 9, "time_preset": "free"})
            snap = await call(app)
            revision = snap["session"]["revision"]
            stored = (tmp_path / ".unfinished.json").read_bytes()
            for action, fields in {
                "move": {"point": 0},
                "pass": {},
                "score": {},
                "resign": {"color": 1},
                "undo": {},
                "dead-stones": {"points": []},
                "resume": {},
                "confirm-score": {},
            }.items():
                schema = app.openapi()
                request = schema["paths"]["/api/game/" + action]["post"]["requestBody"]
                assert request["required"]
                ref = request["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
                model = schema["components"]["schemas"][ref]
                assert "revision" in model["required"]
                assert model["properties"]["revision"]["type"] == "string"
                for version in ({}, {"revision": None}, {"revision": "stale"}):
                    error = await call(app, "game/" + action, fields | version, 409)
                    assert error["detail"]["code"] == "game.stale"
                    assert (await call(app))["session"]["revision"] == revision
                    assert (tmp_path / ".unfinished.json").read_bytes() == stored
            await call(app, "game/move", {"point": 0, "revision": revision})
            await call(app, "game/pass", {"revision": revision}, 409)
            assert len((await call(app))["game"]["moves"]) == 1

    asyncio.run(run())


def test_second_ai_turn_crosses_byoyomi_during_hint_cleanup(tmp_path):
    async def run():
        clock = [100.0]
        mgr = engine()

        async def pick(moves, *args, **kwargs):
            if len(moves) == 1:
                clock[0] += 299.9
                return 1, None
            assert len(moves) == 3
            return 3, None

        mgr.pick_move = AsyncMock(side_effect=pick)
        app = main.create_app(records=tmp_path, engine=mgr, clock=lambda: clock[0])
        async with running(app):
            await call(
                app,
                "game/new",
                {"size": 9, "time_preset": "blitz", "mode": "ai", "ai_style": "rank"},
            )
            state = app.state.ifgo

            async def move(point):
                revision = (await call(app))["session"]["revision"]
                await call(app, "game/move", {"point": point, "revision": revision})

            await move(0)
            first = state.sessions.ai_task
            await first
            original = state.hints.cancel_stale

            async def advance():
                state.hints.cancel_stale = original
                before = state.revision
                clock[0] += 0.25
                await state.sessions.tick()
                assert before != state.revision
                await original()

            state.hints.cancel_stale = advance
            await move(2)
            second = state.sessions.ai_task
            assert second
            assert second is not first
            await second
            assert mgr.pick_move.await_count == 2
            assert [m.point for m in state.game.moves] == [0, 1, 2, 3]

    asyncio.run(asyncio.wait_for(run(), 10))


def test_wire_samples_with_pass_and_legacy_cache(tmp_path):
    async def run():
        sgf = tmp_path / "sample.sgf"
        sgf.write_text("(;SZ[9]KM[7.5];B[aa];W[])", encoding="ascii")
        cache = {
            "perspective": "black",
            "positions": [{"n": n, "winrate_black": 0, "score_lead_black": 0} for n in range(3)],
        }
        sgf.with_suffix(".analysis.json").write_text(json.dumps(cache))
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            detail = await call(app, "records/sample.sgf")
            assert [m["point"] for m in detail["moves"]] == [0, None]
            assert detail["analysis"]["positions"][2]["winrate_black"] == 0
            assert "visits" not in detail["analysis"]
            assert "model" not in detail["analysis"]
            assert len(await call(app, "records")) == 1
            installed = await call(app, "engines/status")
            wire.EngineReply.model_validate(installed, strict=True)
            wire.StateReply.model_validate(await call(app), strict=True)
            wire.Problem.model_validate(await call(app, "game/pass", {}, 409), strict=True)
            invalid = await call(app, "game/new", {"mode": "invalid"}, 422)
            assert isinstance(invalid["detail"], list)
            wire.BuildIdentity.model_validate(await call(app, "build"), strict=True)

    asyncio.run(run())


def test_all_http_shapes_and_media_types():
    doc = main.create_app().openapi()
    assert doc["info"]["version"] == str(settings.PROTOCOL)
    streams = {
        "/api/game/hint/stream",
        "/api/review/hint/stream",
        "/api/hint/variation",
        "/api/review/practice",
    }
    for path, methods in doc["paths"].items():
        for operation in methods.values():
            responses = operation["responses"]
            content = responses["200"]["content"]
            assert ("application/x-ndjson" in content) == (path in streams)
            assert ("application/json" in content) == (
                path not in streams or path.endswith("/practice")
            )
            if "application/json" in content:
                schema = content["application/json"]["schema"]
                assert any(k in schema for k in ("$ref", "oneOf", "anyOf")), path
            assert responses["409"]["content"]["application/json"]["schema"]["$ref"].endswith(
                "/Problem"
            )
            if "422" in responses:
                assert responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith(
                    "/HTTPValidationError"
                )
    upload = doc["paths"]["/api/records/import"]["post"]["requestBody"]
    assert upload["required"]
    assert upload["content"]["application/octet-stream"]["schema"]["format"] == "binary"


def test_diagnostics_consent_and_issued_identifiers_only(tmp_path):
    async def run():
        a = main.create_app(records=tmp_path / "one", engine=engine())
        b = main.create_app(records=tmp_path / "two", engine=engine())
        async with running(a), running(b):
            assert (await call(a, "diagnostics"))["remaining"] == 0
            await call(a, "diagnostics", {"seconds": 601}, 422)
            await call(a, "diagnostics", {"seconds": True}, 422)
            await call(a, "diagnostics", {"seconds": 20, "name": "A"}, 422)
            await call(a, "diagnostics", {"seconds": 20})
            sample = {"id": "aa34bc890123", "accepted": 51, "paint": 80}
            path = "diagnostics/render"
            assert not (await call(a, path, sample))["ok"]
            diag = a.state.ifgo.diagnostics
            diag.emit("first", "hint", sample["id"], 0.04)
            assert not (await call(b, path, sample))["ok"]
            await call(a, path, {**sample, "id": "myfile.sgf"}, 422)
            await call(a, path, {**sample, "who": "name"}, 422)
            assert (await call(a, path, sample))["ok"]
            assert not (await call(a, path, sample))["ok"]
            data = await call(a, "diagnostics", {"seconds": 0})
            assert [row["event"] for row in data["samples"]] == ["first", "accepted", "paint"]
            assert not (await call(b, "diagnostics"))["samples"]
            diag.emit("first", "hint", sample["id"])
            assert (await call(a, "diagnostics"))["samples"] == data["samples"]

    asyncio.run(run())


def test_records_during_review_and_missing_source_takeover(tmp_path):

    async def run():
        file = tmp_path / "active.sgf"
        file.write_bytes(b"(;SZ[9];B[aa])")
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            await call(app, "game/new", {"size": 9})
            revision = (await call(app))["session"]["revision"]
            detail = await call(app, "records/active.sgf")
            version = detail["record_version"]
            jobs = app.state.ifgo.reviews.active
            job = ReviewJob(file.name, version, 0, 0, 2, "running", asyncio.Event())
            jobs[file.name] = job
            try:
                for status in ("running", "paused"):
                    job.status = status
                    assert (await call(app, "records"))[0]["analysis_status"] == status
            finally:
                jobs.clear()
            request = {
                "revision": revision,
                "decision": "suspend",
                "file": file.name,
                "record_version": version,
                "moves": 1,
            }
            file.unlink()
            for endpoint in ("review/takeover", "session/takeover"):
                error = await call(app, endpoint, request, 404)
                assert error["detail"]["code"] == "record.not_found"
            file.write_bytes(b"bad")
            for endpoint in ("review/takeover", "session/takeover"):
                error = await call(app, endpoint, request, 400)
                assert error["detail"]["code"] == "record.invalid_sgf"
            assert (await call(app))["session"]["revision"] == revision

    asyncio.run(run())


def test_early_http_cursor_preserves_other_views(tmp_path, monkeypatch):
    async def run(root, read_first):
        root.mkdir()
        for file in ["x.sgf", "y.sgf"]:
            (root / file).write_bytes(b"(;SZ[9];B[aa];W[bb])")
        first = main.create_app(records=root, engine=engine())
        async with running(first):
            records = await call(first, "records")
            version = records[0]["record_version"]
            assert (
                await call(
                    first,
                    "records/cursor",
                    {"file": "x.sgf", "moves": 2, "record_version": version},
                )
            )["ok"]
        started, release = threading.Event(), threading.Event()
        actual = library._read_views

        def paused(path):
            result = actual(path) if read_first else None
            started.set()
            assert release.wait(5)
            return result if read_first else actual(path)

        second = main.create_app(records=root, engine=engine())
        with monkeypatch.context() as m:
            m.setattr(library, "_read_views", paused)
            async with running(second):
                try:
                    assert await asyncio.to_thread(started.wait, 5)
                    save = asyncio.create_task(
                        call(
                            second,
                            "records/cursor",
                            {"file": "y.sgf", "moves": 1, "record_version": version},
                        )
                    )
                    await asyncio.sleep(0.05)
                    assert not save.done()
                finally:
                    release.set()
                assert (await save)["ok"]
        third = main.create_app(records=root, engine=engine())
        async with running(third):
            rows = await call(third, "records")
            assert {r["file"]: r["cursor"] for r in rows} == {"x.sgf": 2, "y.sgf": 1}

    for read_first in [True, False]:
        asyncio.run(run(tmp_path / str(read_first), read_first))


def test_teaching_pauses_retries_and_continues_once(tmp_path):
    async def scenario():
        mgr = engine()
        mgr.pick_move = AsyncMock(return_value=(4, None))
        before = Analysis(
            1,
            0.53,
            3,
            [],
            [{"point": 2, "order": 0, "score_lead_black": 9.2, "winrate_black": 0.6}],
        )
        after = Analysis(2, 0.52, 4.2, [])
        worker = SimpleNamespace(
            is_gpu=False,
            model=Path("model.bin.gz"),
            analyze=AsyncMock(
                side_effect=[
                    before,
                    after,
                    before,
                    after,
                    before,
                    after,
                    EngineError(code="engine.exited"),
                ]
            ),
        )
        mgr.engine = mgr.ensure_started.return_value = worker
        app = main.create_app(records=tmp_path, engine=mgr)
        async with running(app):
            owner = app.state.ifgo.sessions
            config = {
                "size": 9,
                "time_preset": "free",
                "mode": "ai",
                "ai_style": "rank",
                "teaching": True,
            }
            await call(app, "game/new", config | {"time_preset": "blitz"}, 422)
            await call(app, "game/new", config | {"mode": "pvp"}, 422)
            await call(app, "game/new", config)

            async def act(path, **kw):
                return await call(app, "game/" + path, dict(revision=owner.revision, **kw))

            await act("move", point=0)
            await owner.ai_task
            assert (await call(app))["game"]["lesson"]["loss"] == 5
            assert mgr.pick_move.await_count == 0
            await act("suspend")
            await act("restore")
            await owner.ai_task
            assert owner.game.lesson["best"] == 2
            old_version = owner.revision
            mgr.status = lambda: {"available": False}
            await app.state.ifgo.engine_changed()
            assert owner.game.lesson == {"played": 0}
            await call(app, "game/lesson", {"revision": old_version}, 409)
            mgr.status = engine().status
            await app.state.ifgo.engine_changed()
            await owner.ai_task
            assert owner.game.lesson["best"] == 2
            await act("undo")
            assert not owner.game.moves
            assert owner.game.lesson is None
            await act("move", point=0)
            await owner.ai_task
            assert owner.game.lesson == {"played": 0}
            previous = owner.revision
            await act("lesson")
            await owner.ai_task
            await call(app, "game/lesson", {"revision": previous}, 409)
            assert len(owner.game.moves) == 2
            assert mgr.pick_move.await_count == 1

    asyncio.run(scenario())


def test_hint_context_follows_local_game(tmp_path):
    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            await call(app, "game/new", {"size": 9, "time_preset": "free"})
            owner = app.state.ifgo.sessions
            receipt = {"position_id": owner.game.position_id(), "revision": owner.revision}
            await call(app, "game/assisted", receipt | {"position_id": "x"}, 409)
            assert not owner.game.assisted
            await call(app, "game/assisted", receipt)
            assert owner.game.assisted
            assert owner.revision == receipt["revision"]
            await call(app, "game/suspend", {"revision": owner.revision})
            await call(app, "game/restore", {"revision": owner.revision})
            assert owner.game.assisted
            await call(app, "game/assisted", receipt, 409)
            await call(app, "game/resign", {"revision": owner.revision, "color": 1})
            file = next(tmp_path.rglob("*.sgf"))
            assert "IGMD[A]" in file.read_text(encoding="utf8")
            key = file.relative_to(tmp_path).as_posix()
            assert (await call(app, "records/" + key))["local_context"] == "A"
            imported = tmp_path / "imported" / "same.sgf"
            imported.parent.mkdir(exist_ok=True)
            imported.write_bytes(file.read_bytes())
            assert (await call(app, "records/imported/same.sgf"))["local_context"] is None

    asyncio.run(run())
