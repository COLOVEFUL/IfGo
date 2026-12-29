import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from ifgo import main
from ifgo.katago import Analysis
from test_factory import call, engine, running
from test_study import FINGERPRINT, fixture


def test_short_game_ends_and_rejects_old_engine(tmp_path):
    req = fixture(tmp_path)
    mgr = engine()
    worker = mgr.engine = SimpleNamespace(ready=True)
    mgr.is_current = lambda instance: instance is mgr.engine and instance.ready
    worker.fingerprint = FINGERPRINT
    worker.model = tmp_path / "lite"
    worker.instance_id = "live"
    worker.backend = "eigen"
    worker.is_gpu = False
    worker.analyze = AsyncMock(
        side_effect=[Analysis(1, 0.5, 2, [], best_moves=[{"point": p}]) for p in (2, 4, 6, 8)]
    )

    async def play():
        app = main.create_app(records=tmp_path, engine=mgr)
        async with running(app):
            await call(app, "game/new", {"size": 9})
            before = await call(app)
            for i in range(4):
                seq = list(range(1, 2 * i + 2))
                seq[0] = 0
                payload = req | {"point": 0, "sequence": seq, "engine_id": "live" if i else None}
                res = await call(app, "review/spar", payload)
                assert [m["point"] for m in res["moves"]] == [*seq, 2 * i + 2]
                assert res["ended"] == (i == 3)
            assert worker.analyze.await_count == 4
            await call(
                app, "review/practice", req | {"point": 0, "line": "top", "engine_id": "old"}, 409
            )
            await call(app, "review/spar", payload | {"engine_id": "old"}, 409)
            await call(app, "review/spar", payload | {"sequence": [0, 2, 1]}, 400)
            await call(app, "review/spar", payload | {"record_version": "changed"}, 409)
            assert (await call(app))["session"]["revision"] == before["session"]["revision"]

    asyncio.run(play())


def test_spar_disconnect_releases_query(tmp_path):
    payload = fixture(tmp_path) | {"point": 0, "sequence": [0]}
    mgr = engine()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def search(*_args, **_kw):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    worker = mgr.engine = SimpleNamespace(
        ready=True,
        instance_id="demo",
        is_gpu=False,
        backend="eigen",
        model=tmp_path / "lite",
        fingerprint=FINGERPRINT,
        analyze=search,
    )
    mgr.is_current = lambda obj: obj is worker

    async def run():
        app = main.create_app(records=tmp_path, engine=mgr)
        async with running(app):
            inbox = asyncio.Queue()
            await inbox.put({"type": "http.request", "body": json.dumps(payload).encode()})
            scope = {
                "type": "http",
                "method": "POST",
                "path": "/api/review/spar",
                "query_string": b"",
                "client": ("127.0.0.1", 9988),
                "scheme": "http",
                "headers": [
                    (b"host", b"127.0.0.1:9999"),
                    (b"origin", b"http://127.0.0.1:9999"),
                    (b"content-type", b"application/json"),
                ],
            }
            task = asyncio.create_task(app(scope, inbox.get, AsyncMock()))
            await asyncio.wait_for(started.wait(), 3)
            await inbox.put({"type": "http.disconnect"})
            await asyncio.wait_for(task, 3)
            assert cancelled.is_set()
            assert not app.state.ifgo.queries.active

    asyncio.run(run())
