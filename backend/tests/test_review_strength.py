"""复盘棋力的确定性样本、对照向量和隔离作业。"""

import asyncio
import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
from pydantic import ValidationError

from ifgo import backup, main, settings, storage_usage
from ifgo.analysis_queue import EngineError
from ifgo.errors import OperationError
from ifgo.records.growth import transact
from ifgo.review import strength_cache
from ifgo.review.fox import evaluate
from ifgo.review.fox_shapes import design, interval, score
from ifgo.review.fox_table import INTERVALS, OFFSET, WEIGHTS
from ifgo.review.jobs import ReviewReq
from ifgo.review.profile import estimate, log_probability, schedule, select, selections
from ifgo.review.scale import PROFILES, RANKS, SCALE
from ifgo.rules import BLACK, WHITE
from ifgo.sgf import SgfGame, parse_sgf
from ifgo.wire.events import ws_event
from ifgo.wire.growth import GrowthBook, GrowthChange
from ifgo.wire.review import StrengthRequest, StrengthSnapshot


def sample(length=170):
    game = SgfGame(moves=[(i % 2 + 1, i) for i in range(length)])
    positions = [{"winrate_black": 0.5, "best": {"point": 0}} for i in range(length + 1)]
    return game, positions


def test_select_limits_and_interleaving():
    game, positions = sample(172)
    positions[10]["winrate_black"] = 0.05
    positions[169]["winrate_black"] = 0.95
    positions[12]["winrate_black"] = 0.04999
    positions[14]["winrate_black"] = 0.95001
    positions[16]["best"] = None
    positions[18]["best"] = {"point": None}
    game.moves[20] = (BLACK, None)
    assert select(game, "x", positions, WHITE).eligible == 80
    assert select(game, "x", positions, BLACK).eligible == 75
    game, positions = sample(138)
    for i in range(10, 76, 2):
        positions[i]["best"] = None
    black, white = selections(game, "x", {"positions": positions})
    assert black.eligible == 31
    assert black.status == "ready"
    assert white.numbers == tuple(range(14, 139, 4))
    assert len(list(schedule((black, white)))) == 63
    assert list(schedule((black, white)))[-1] == (WHITE, white.numbers[-1])
    positions[10]["best"] = {"point": 0}
    black = select(game, "x", positions, BLACK)
    assert black.numbers == (11, *range(77, 138, 2))
    assert list(schedule((black, white)))[:2] == [(BLACK, 11), (WHITE, 14)]


@pytest.mark.parametrize(
    ("attr", "value"),
    [
        ("komi", 0.5),
        ("initial_player", WHITE),
        ("initial_stones", ((BLACK, 0),)),
        ("size", 13),
        ("size", 9),
        ("handicap", 1),
    ],
)
def test_no_profile_for_special_openings(attr, value):
    game, positions = sample()
    setattr(game, attr, value)
    assert select(game, "x", positions, BLACK).status == "unsupported"


@pytest.mark.parametrize("marker", ["CP[IfGo]IGHC[B]", "CP[PlayGo]PGHC[B]"])
def test_import_identity_and_no_label_leakage(marker):
    raw = f"(;SZ[19]KM[375]AP[foxwq]{marker}PB[A]PW[B]BR[1k]WR[3d]RE[B+R];B[aa](;W[])(;W[dd]))"
    game = parse_sgf((raw + "(;SZ[9])").encode())
    assert game.komi == 7.5
    assert game.moves == [(BLACK, 0), (WHITE, None)]
    _, positions = sample()
    assert select(game, "x.sgf", positions, WHITE).status == "ai"
    assert select(game, "imported/x.sgf", positions, WHITE).status == "too_short"
    other = parse_sgf(
        raw.replace("PB[A]PW[B]BR[1k]WR[3d]RE[B+R]", "PB[B]PW[A]BR[3d]WR[1k]RE[W+R]").encode()
    )
    game.moves = other.moves = sample()[0].moves
    assert selections(game, "x", {"positions": positions}) == selections(
        other, "x", {"positions": positions}
    )


def test_calibration_is_continuous_with_signal_gate_and_residual_floor():
    assert PROFILES == ("5k", "3d", "9d")
    assert estimate([(-2.0, -2.0, -1.98)] * 32) is None
    assert estimate([(-2.0, -2.0, -1.979)] * 32)
    low = tuple(map(math.log, (0.2, 0.1, 0.1)))
    high = tuple(map(math.log, (0.1, 0.2, 0.1)))
    assert estimate([low] * 32) == pytest.approx(
        {"low": 0, "center": 1.14757674, "high": 3.96266907}
    )
    assert estimate([high] * 32)["center"] == 13
    a = estimate([low] * 16 + [high] * 16)
    b = estimate([low, high] * 16)
    assert a["center"] == pytest.approx(b["center"])
    assert a["low"] < b["low"]
    assert a["high"] > b["high"]
    assert estimate([low] * 16 + [high] * 16) == a
    assert estimate([low] * 8 + [(-2.0,) * 3] * 24) is None


def test_three_columns_match_anonymous_calibration_example():
    # 第一个样本的均值与还原到原始量纲的岭回归结果。
    means = (-1.579895734, -1.309682069, -1.486986059)
    center = estimate([means] * 32)["center"]
    assert center == pytest.approx(
        6.3866748124 - 9.4671515712 * means[0] + 8.1960562509 * means[1] + 0.6965101079 * means[2]
    )
    assert 0 < center < 13
    assert estimate([(-1.58, -1.30968, -1.48698)] * 32)["center"] != center


@pytest.mark.parametrize(
    "rows",
    [
        [(0.0,) * len(PROFILES)] * 15,
        [(0.0,) * len(PROFILES)] * 33,
        [(0.0,) * (len(PROFILES) - 1)] * 32,
        [(math.nan,) * len(PROFILES)] * 32,
    ],
)
def test_invalid_scores(rows):
    with pytest.raises(EngineError):
        estimate(rows)


def test_reject_legacy_trial():
    data = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/product/strength-review/trial.json").read_text(
            "utf-8"
        )
    )
    assert [rank for rank in RANKS if rank in data["档位"]] == data["档位"]
    # 原始十档只供历史回归，新版只接纳三列特征。
    old = data["双方"][0]["分组平均对数概率"][0]
    with pytest.raises(EngineError):
        estimate([tuple(old)] * 32)
    assert data["算法"] == "human-profile-v1"


def test_snapshot_range_validation():
    sides = [
        {
            "color": 1,
            "eligible": 34,
            "sampled": 32,
            "status": "estimated",
            "rating": {"low": 2, "center": 4.7, "high": 7},
        },
        {"color": 2, "eligible": 33, "sampled": 32, "status": "indistinct", "rating": None},
    ]
    snap = {
        "file": "test",
        "record_version": "r",
        "analysis_revision": "a",
        "basis": "b",
        "model_key": "f" * 64,
        "job_id": "j",
        "seq": 1,
        "scale": SCALE,
        "scope": "both",
        "state": "done",
        "completed": 192,
        "total": 192,
        "sides": sides,
        "error": None,
    }
    StrengthSnapshot.model_validate(snap)
    for ranks in (
        None,
        ["1k"],
        {"low": 0, "center": -1, "high": 3},
        {"low": 2, "center": 2, "high": 2},
        {"low": 0, "center": 3, "high": 2},
        {"low": 2, "center": 9, "high": 14},
        {"low": 1, "center": math.nan, "high": 4},
    ):
        with pytest.raises(ValidationError):
            StrengthSnapshot.model_validate(
                {**snap, "sides": [{**sides[0], "rating": ranks}, sides[1]]}
            )
    for patch in (
        {"state": "running"},
        {"scale": "human-profile-v1"},
        {"scale": "human-profile-v2"},
        {"scale": "human-profile-v4"},
        {"model_key": ""},
        {"scope": "white"},
        {"total": 96, "completed": 96},
    ):
        with pytest.raises(ValidationError):
            StrengthSnapshot.model_validate({**snap, **patch})
    for patch in (
        {"sampled": 31},
        {"eligible": 31},
        {"rating": {"low": 1, "center": 2, "high": 5}},
        {"status": "ready"},
    ):
        with pytest.raises(ValidationError):
            StrengthSnapshot.model_validate({**snap, "sides": [sides[0], {**sides[1], **patch}]})


@pytest.mark.parametrize(
    "policy",
    [
        [],
        [0.0] * 362,
        [-1.0, 1.0] + [0.0] * 360,
        *([bad] + [0.0] * 360 + [1.0] for bad in (None, True, -2, math.inf, math.nan, 1.1)),
    ],
)
def test_invalid_distribution(policy):
    with pytest.raises(EngineError) as exc:
        log_probability(policy, 0)
    assert exc.value.code == "engine.human_policy_missing"


def corpus(folder, name="a", *, as_ai=False, same_side=False):
    game, _ = sample(76)
    game.moves[0] = (BLACK, None)
    game.moves[10] = (BLACK, 0)
    if same_side:
        game.moves[10:] = [(3 - color, point) for color, point in game.moves[10:74]]
    if as_ai:
        game.player_color = WHITE
    path = folder / f"{name}.sgf"
    path.write_bytes(game.to_sgf().encode())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    positions = [
        {
            "n": i,
            "winrate_black": 0.5,
            "score_lead_black": 0,
            "ownership": [0.0] * 361,
            "best": {"point": 0, "winrate_black": 0.5, "score_lead_black": 1},
        }
        for i in range(len(game.moves) + 1)
    ]
    data = {
        "file": path.name,
        "record_version": digest,
        "model": "unit",
        "backend": "eigen",
        "visits": 160,
        "fingerprint": "a" * 64,
        "pick_version": 2,
        "perspective": "black",
        "positions": positions,
    }
    raw = json.dumps(data).encode()
    path.with_suffix(".analysis.json").write_bytes(raw)
    return {
        "file": path.name,
        "record_version": digest,
        "analysis_revision": hashlib.sha256(raw).hexdigest(),
    }


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RECORDS_DIR", tmp_path)
    weights = tmp_path / "human.gz"
    weights.write_bytes(b"weights")
    host = main.AppState()
    monkeypatch.setattr(main, "state", host)
    engine = SimpleNamespace(
        ready=True,
        fingerprint="a" * 64,
        human_fingerprint=hashlib.sha256(b"weights").hexdigest(),
        human_model=weights,
        analyze=AsyncMock(),
        backend="eigen",
        model=Path("unit"),
        is_gpu=False,
    )
    host.engine.engine = engine
    host.engine.ensure_started = AsyncMock(return_value=engine)
    host.broadcast = AsyncMock()
    host.refresh_records = lambda: None
    return host, engine, corpus(tmp_path)


async def request(
    params, status=200, *, post=False, trusted=True, build=b"source/4", path="/api/review/strength"
):
    scope = {
        "type": "http",
        "scheme": "http",
        "client": ("127.0.0.1", 9999),
        "method": "POST" if post else "GET",
        "path": path,
        "headers": [
            (b"host", b"127.0.0.1:9999"),
            (b"content-type", b"application/json"),
            (b"x-ifgo-build", build),
            (b"origin", b"http://127.0.0.1:9999" if trusted else b"https://example.org"),
        ],
        "query_string": b"" if post else urlencode(params).encode(),
    }
    send = AsyncMock()
    await main.app(
        scope,
        AsyncMock(return_value={"type": "http.request", "body": json.dumps(params).encode()}),
        send,
    )
    start, content = (call.args[0] for call in send.await_args_list)
    assert start["status"] == status, content
    if not post and status == 200:
        assert dict(start["headers"])[b"cache-control"] == b"no-store"
    return json.loads(content["body"])


async def check_inputs(host, engine, params):
    initial = await request(params)
    assert initial["state"] == "idle"
    assert initial["total"] == 192
    host.engine.ensure_started.assert_not_awaited()
    engine.analyze.assert_not_awaited()
    await request({}, 422)
    await request(dict(params, file="../x.sgf"), 404)
    await request(dict(params, record_version="old"), 409)
    await request(dict(params, analysis_revision="old"), 409)
    start = dict(params, basis=initial["basis"], action="start")
    await request(start, 403, post=True, trusted=False)
    await request(start, 409, post=True, build=b"old")
    await request(dict(start, action="cancel"), 422, post=True)
    await request(dict(start, job_id="bad"), 422, post=True)
    await request(dict(start, basis="stale"), 409, post=True)
    return start


async def check_missing(start, engine, params):
    engine.human_model.write_bytes(b"changed")
    blocked = await request(params)
    assert blocked["state"] == "blocked"
    assert blocked["sides"][0]["reason"]["code"] == "strength.weights"
    await request(start, 503, post=True)
    engine.human_model = None
    assert (await request(params))["sides"][0]["reason"]["code"] == "engine.human_model_required"
    await request(start, 503, post=True)
    assert engine.fingerprint == "a" * 64


def test_strength_transport_and_full_run(session, tmp_path):
    host, engine, params = session
    calls = []
    busy = False

    async def answer(moves, **kwargs):
        nonlocal busy
        assert not busy
        busy = True
        assert kwargs["size"] == 19
        assert kwargs["priority"] == -100
        assert kwargs["max_visits"] == 1
        assert kwargs["root_symmetries"] == 8
        assert moves[0] == (BLACK, None)
        player = kwargs["to_move"]
        calls.append((len(moves) + 1, kwargs["human_profile"]))
        hot = kwargs["human_profile"] == ("rank_5k" if player == BLACK else "rank_9d")
        point = 0 if len(moves) == 10 else len(moves)
        weights = [0.0] * 362
        weights[point] = 0.2 if hot else 0.1
        weights[-1] = 1 - weights[point]
        await asyncio.sleep(0)
        busy = False
        return SimpleNamespace(to_move=player, human_policy=weights)

    async def run():
        engine.analyze.side_effect = answer
        start = await check_inputs(host, engine, params)
        first = await request(start, post=True)
        assert first["state"] == "queued"
        task = host.strength.active.task
        other = await request(dict(start, file="./a.sgf"), post=True)
        assert other["job_id"] == first["job_id"]
        assert all(not s["rating"] for s in first["sides"])
        await task
        done = await request(params)
        assert done["state"] == "done", done
        assert done["scale"] == "human-profile-v5"
        assert done["completed"] == 192
        assert [s["rating"]["center"] for s in done["sides"]] == pytest.approx(
            [1.14757674, 8.19249017]
        )
        assert [s["sampled"] for s in done["sides"]] == [32, 32]
        assert (await request(start, post=True)) == done
        assert len(calls) == 192
        assert calls[:3] == [(11, "rank_" + r) for r in PROFILES]
        assert host.game is None
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "a.analysis.json",
            "a.sgf",
            "a.strength.json",
            "human.gz",
        ]
        assert main.AppState().strength.recent == {}
        await check_disk(host, params, start, tmp_path, done, calls=calls)
        await check_missing(start, engine, params)

    asyncio.run(run())


def test_busy_cancel_shared_retries_and_shutdown(session, tmp_path):
    host, engine, params = session

    async def run():
        jobs = host.strength
        entered = asyncio.Event()

        async def wait(*args, **kwargs):
            entered.set()
            await asyncio.Future()

        engine.analyze.side_effect = wait
        second = corpus(tmp_path, "b", as_ai=True)
        idle = await request(second)
        assert idle["sides"][0]["status"] == "ai"
        assert idle["total"] == 96
        start = dict(params, basis=(await request(params))["basis"], action="start")
        active = await request(start, post=True)
        await entered.wait()
        busy = await request(dict(second, basis=idle["basis"], action="start"), 409, post=True)
        assert busy["detail"]["code"] == "strength.busy"
        cancel = dict(start, action="cancel", job_id=active["job_id"])
        stopped = await request(cancel, post=True)
        assert stopped["state"] == "cancelled"
        assert (await request(cancel, post=True)) == stopped
        assert jobs.active is None
        assert engine.analyze.await_count == 1
        again = await request(start, post=True)
        await request(cancel, 409, post=True)
        assert (await request(params))["job_id"] == again["job_id"]
        task = jobs.active.task
        await jobs.shutdown()
        assert task.done()
        assert jobs.active is None
        assert not jobs.recent
        await request(start, 409, post=True)

    asyncio.run(run())


@pytest.mark.parametrize(
    "failure",
    ["queue", "wrong", "policy", "weights", "replace", "remove", "revision", "engine", "force"],
)
def test_invalidated_strength(session, tmp_path, failure):
    host, engine, params = session

    async def run():
        entered = asyncio.Event()
        proceed = asyncio.Event()

        async def answer(*args, **kwargs):
            entered.set()
            await proceed.wait()
            if failure == "queue":
                raise EngineError(code="engine.queue_timeout")
            return SimpleNamespace(
                to_move=WHITE if failure == "wrong" else kwargs["to_move"],
                human_policy=[] if failure == "policy" else [0.0] * 361 + [1.0],
            )

        engine.analyze.side_effect = answer
        start = dict(params, basis=(await request(params))["basis"], action="start")
        await request(start, post=True)
        task = host.strength.active.task
        await entered.wait()
        path = tmp_path / "a.sgf"
        if failure == "weights":
            engine.human_model.write_bytes(b"new")
        if failure == "replace":
            path.write_bytes(path.read_bytes().replace(b"Black", b"Other"))
        if failure == "remove":
            path.unlink()
        if failure == "revision":
            with path.with_suffix(".analysis.json").open("ab") as f:
                f.write(b" ")
        if failure == "engine":
            host.engine.engine = None
            await host.engine_changed()
        if failure == "force":
            await host.reviews.submit(ReviewReq(file="a.sgf", force=True))
            job = host.reviews.active["a.sgf"]
            job.task.cancel()
            await asyncio.gather(job.task, return_exceptions=True)
        proceed.set()
        await asyncio.gather(task, return_exceptions=True)
        assert host.strength.active is None
        if failure in ("engine", "force"):
            assert not host.strength.recent
            return
        if failure == "weights":
            assert engine.analyze.await_count == 1
        snap = host.strength.recent["a.sgf"]
        assert snap["state"] == "error"
        assert not any(s["rating"] for s in snap["sides"])
        if failure in ("queue", "wrong", "policy"):
            detail = await request(params)
            assert (
                detail["error"]["code"]
                == {
                    "queue": "engine.queue_timeout",
                    "wrong": "review.invalid_result",
                    "policy": "engine.human_policy_missing",
                }[failure]
            )
        elif failure != "weights":
            await request(params, 404 if failure == "remove" else 409)

    asyncio.run(run())


def test_strength_recent_is_bounded(session, tmp_path):
    host, engine, _ = session

    async def run():
        engine.analyze.side_effect = EngineError(code="engine.queue_full")
        for i in range(17):
            query = corpus(tmp_path, str(i))
            payload = await request(query)
            await host.strength.control(
                StrengthRequest(**query, basis=payload["basis"], action="start")
            )
            await host.strength.active.task
        assert len(host.strength.recent) == 16
        assert "0.sgf" not in host.strength.recent
        host.engine.ensure_started.assert_not_awaited()

    asyncio.run(run())


def test_blocked_model_releases_inflight_query(session):
    host, engine, params = session

    async def run():
        entered = asyncio.Event()

        async def wait(*args, **kwargs):
            entered.set()
            await asyncio.Future()

        engine.analyze.side_effect = wait
        idle = await request(params)
        start = dict(params, basis=idle["basis"], action="start")
        job = await request(start, post=True)
        await entered.wait()
        engine.human_model.write_bytes(b"new-weights")
        blocked = await request(params)
        assert blocked["state"] == "blocked"
        assert host.strength.active is None
        cancel = dict(start, action="cancel", job_id=job["job_id"])
        assert (await request(cancel, post=True))["state"] == "cancelled"
        assert engine.analyze.await_count == 1
        engine.human_model.write_bytes(b"weights")
        other = corpus(engine.human_model.parent, "other")
        retry = dict(other, action="start", basis=(await request(other))["basis"])
        submitted = await request(retry, post=True)
        await request(cancel, post=True)
        assert host.strength.active.snapshot["job_id"] == submitted["job_id"]
        await host.strength.shutdown()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("mass", "valid"),
    [
        (0.999, True),
        (1.001, True),
        (math.nextafter(0.999, 0), False),
        (math.nextafter(1.001, 2), False),
    ],
)
def test_probability_closed_interval(mass, valid):
    policy = [0.5, mass - 0.5] + [-1.0] * 360
    if valid:
        assert log_probability(policy, 0) == math.log(0.5)
    else:
        with pytest.raises(EngineError):
            log_probability(policy, 0)


def test_same_side_move_does_not_spoil_other_player(session, tmp_path):
    host, engine, _ = session
    params = corpus(tmp_path, "consecutive", same_side=True)

    async def answer(moves, **kwargs):
        assert moves[9][0] == WHITE
        assert moves[10] == (WHITE, 0)
        assert moves[-1][0] != kwargs["to_move"]
        assert kwargs["to_move"] in (BLACK, WHITE)
        policy = [0.0] * 362
        policy[len(moves)] = 0.5 if kwargs["human_profile"] == "rank_5k" else 0.125
        policy[-1] = 0.999 - policy[len(moves)]
        return SimpleNamespace(to_move=kwargs["to_move"], human_policy=policy)

    async def run():
        engine.analyze.side_effect = answer
        idle = await request(params)
        assert [s["eligible"] for s in idle["sides"]] == [32, 31]
        assert idle["total"] == 189
        await request(dict(params, action="start", basis=idle["basis"]), post=True)
        await host.strength.active.task
        result = await request(params)
        assert result["state"] == "done"
        assert engine.analyze.await_count == 189
        assert result["sides"][0]["rating"]["center"] == 0
        assert result["sides"][1]["status"] == "estimated"

    asyncio.run(run())


def test_alternative_still_has_every_dan_rank():
    assert ("20k", "15k", "10k", "5k", "1k", *(f"{i}d" for i in range(1, 10))) == RANKS


def test_side_jobs_and_events(session):  # noqa: PLR0915 共享任务贯穿同一个隔离实例。
    host, engine, params = session
    paused = asyncio.Event()
    calls = []

    async def answer(moves, **kwargs):
        color = kwargs["to_move"]
        calls.append(color)
        await paused.wait()
        weights = [0.0] * 362
        point = 0 if len(moves) == 10 else len(moves)
        weights[point] = 0.3 if kwargs["human_profile"] == "rank_3d" else 0.05
        weights[-1] = 1 - weights[point]
        return SimpleNamespace(to_move=color, human_policy=weights)

    async def run():
        engine.analyze.side_effect = answer
        base = dict(params, basis=(await request(params))["basis"], action="start")
        await request(dict(base, scope="red"), 422, post=True)
        black = dict(base, scope="black")
        white = dict(base, scope="white")
        jobs = host.strength
        queued = await request(black, post=True)
        assert queued["scope"] == "black"
        assert queued["total"] == 96
        assert (await request(black, post=True))["job_id"] == queued["job_id"]
        await request(white, 409, post=True)
        await request(base, 409, post=True)
        task = jobs.active.task
        paused.set()
        await task
        finished = await request(params)
        assert calls == [1] * 96
        assert finished["sides"][0]["rating"]["center"] == 13
        assert finished["sides"][1]["status"] == "ready"
        assert (await request(black, post=True)) == finished
        await check_supplement(base, white, finished)

    async def check_supplement(base, white, finished):
        jobs = host.strength
        paused.clear()
        next_job = await request(base, post=True)
        assert next_job["scope"] == "white"
        assert next_job["total"] == 96
        assert next_job["sides"][0] == finished["sides"][0]
        assert (await request(white, post=True))["job_id"] == next_job["job_id"]
        cancel = dict(white, action="cancel", job_id=next_job["job_id"])
        await request(dict(cancel, scope="black"), 409, post=True)
        cancelled = await request(cancel, post=True)
        assert cancelled["sides"] == finished["sides"]
        engine.analyze.side_effect = EngineError(code="engine.queue_full")
        await request(white, post=True)
        await jobs.active.task
        failed = await request(params)
        assert failed["state"] == "error"
        assert failed["sides"] == finished["sides"]
        engine.analyze.side_effect = answer
        old = len(calls)
        await request(white, post=True)
        await request(cancel, 409, post=True)
        task = jobs.active.task
        paused.set()
        await task
        done = await request(params)
        assert [s["rating"]["center"] for s in done["sides"]] == [13, 13]
        assert done["total"] == done["completed"] == 96
        assert done["scope"] == "white"
        assert await request(base, post=True) == done
        assert calls[old:] == [2] * 96
        assert jobs.active is None
        await jobs.invalidate(params["file"])
        assert (await request(params))["state"] == "idle"
        check_side_events(host)

    asyncio.run(run())


def check_side_events(host):
    frames = [
        ws_event.validate_python(c.args[0], strict=True) for c in host.broadcast.await_args_list
    ]
    assert frames[-1].state == "invalidated"
    for task_id in {f.job_id for f in frames}:
        group = [f for f in frames if f.job_id == task_id]
        assert [f.seq for f in group] == list(range(1, len(group) + 1))
        assert all(not hasattr(f, "sides") for f in group)
        assert group[0].state == "queued"
    assert {"done", "error", "cancelled"}.issubset({f.state for f in frames})


def test_no_silent_switch_to_other_color(session, tmp_path):
    host, engine, _ = session

    async def run():
        params = corpus(tmp_path, "human", as_ai=True)
        snap = await request(params)
        await request(
            dict(params, action="start", basis=snap["basis"], scope="black"), 409, post=True
        )
        assert not host.strength.active
        engine.analyze.assert_not_awaited()

    asyncio.run(run())


def test_limit_progress_and_invalidate_prior_side(session, monkeypatch):
    host, engine, params = session
    # 每次查询的模拟耗时可控，不替换异步循环使用的系统计时器。
    ticks = iter(range(10000))
    clock = SimpleNamespace(monotonic=lambda: next(ticks) / 16)
    monkeypatch.setattr("ifgo.review.strength.time", clock)
    gate = asyncio.Event()

    async def answer(moves, **kwargs):
        await gate.wait()
        weights = [0.0] * 362
        i = 0 if len(moves) == 10 else len(moves)
        weights[i] = 0.3 if kwargs["human_profile"] == "rank_9d" else 0.1
        weights[-1] = 1 - weights[i]
        return SimpleNamespace(to_move=kwargs["to_move"], human_policy=weights)

    async def run():
        gate.set()
        engine.analyze.side_effect = answer
        start = dict(params, basis=(await request(params))["basis"], action="start")
        await request(dict(start, scope="black"), post=True)
        await host.strength.active.task
        frames = [
            ws_event.validate_python(c.args[0], strict=True) for c in host.broadcast.await_args_list
        ]
        regular = [f for f in frames if f.state == "running"]
        assert [f.completed for f in regular] == list(range(8, 97, 8))
        assert [f.seq for f in frames] == list(range(1, len(frames) + 1))
        assert (await request(params))["sides"][0]["rating"]["center"] == pytest.approx(8.4749007)
        gate.clear()
        snap = await request(dict(start, scope="white"), post=True)
        engine.human_model.write_bytes(b"overwritten")
        await request(
            dict(start, scope="white", action="cancel", job_id=snap["job_id"]), 409, post=True
        )
        assert host.strength.active is None
        assert not host.strength.recent
        engine.human_model.write_bytes(b"weights")
        assert (await request(params))["state"] == "idle"

    asyncio.run(run())


@pytest.mark.parametrize(
    ("count", "extra"), [(11, 0), (12, 4), (15, 1), (16, 0), (23, 0), (24, 0), (31, 0), (32, 0)]
)
def test_sample_tiers(count, extra):
    game, positions = sample(10 + 2 * (count + 4))
    for i in range(4):
        positions[10 + 2 * i].update(
            winrate_black=0.98 if i % 2 else 0.02, score_lead_black=-10 if i % 2 else 10
        )
    pick = select(game, "x", positions, BLACK)
    assert pick.extra == extra
    assert len(pick.numbers) == (count + extra if count >= 12 else 0)
    assert tuple(sorted(pick.numbers)) == pick.numbers
    if count == 12:
        positions[10]["score_lead_black"] = 10.01
        assert select(game, "x", positions, BLACK).status == "too_short"
        positions[10].update(score_lead_black=0, winrate_black=0.01999)
        assert select(game, "x", positions, BLACK).status == "too_short"


def test_short_blocks_require_signal_in_every_group():
    clear = (1.0,) + (0.0,) * (len(PROFILES) - 1)
    flat = (0.0,) * len(PROFILES)
    for length in range(16, 33):
        assert estimate([clear] * length)["center"] == 0
    assert estimate([flat] * 5 + [clear] * 11) is None
    assert estimate([flat] * 6 + [clear] * 18)["center"] == 0


def test_fox_historical_requires_full_window_and_skips_ai():
    game, _ = sample(120)
    result = evaluate(game, "imported/a.sgf")
    assert [x.moves for x in result] == [60, 60]
    assert all(x.status == "ok" and x.high != x.low for x in result)
    assert all(x.rating.low <= x.rating.center <= x.rating.high for x in result)
    game.handicap = 2
    assert evaluate(game, "a")[0].status == "unsupported"
    game.handicap = 0
    game.moves.pop()
    assert evaluate(game, "a")[0].status == "short"
    game.moves[1] = (WHITE, None)
    assert evaluate(game, "a")[1].status == "unsupported"
    local = parse_sgf(b"(;SZ[19]KM[7.5]CP[IfGo]IGHC[B];B[aa];W[bb])")
    assert evaluate(local, "a.sgf")[1].status == "ai"


async def check_disk(host, params, start, tmp_path, done, *, calls):
    host.strength.recent.clear()
    restored = await request(params)
    assert restored["from_disk"]
    assert restored["sides"] == done["sides"]
    assert (await request(start, post=True)) == restored
    assert len(calls) == 192
    host.strength.recent.clear()
    cache = tmp_path / "a.strength.json"
    payload = cache.read_bytes()
    space = storage_usage.inspect_space(tmp_path)
    assert space.strength.removable == 1
    await storage_usage.clear_analysis(
        host,
        tmp_path,
        storage_usage.CleanRequest(category="strength", stamp=space.strength.stamp, confirm=True),
    )
    assert not cache.exists()
    assert (await request(params))["state"] == "idle"
    cache.write_bytes(payload)
    host.engine.engine.fingerprint = "e" * 64
    assert (await request(params))["state"] == "idle"
    host.engine.engine.fingerprint = "a" * 64
    cache.write_text("broken")
    assert (await request(params))["state"] == "idle"


def test_growth_archive_and_backup(session, tmp_path):
    _, _, p = session
    entry = {
        "file": p["file"],
        "version": p["record_version"],
        "analysis": p["analysis_revision"],
        "side": 1,
        "opponent": "human",
        "rank": "",
        "mode": "ordinary",
    }

    async def run():
        path = "/api/growth"
        book = await request({}, path=path)
        assert not book["entries"]
        data = {"revision": book["revision"], "action": "add", "entries": [entry]}
        await request(data, 403, path=path, post=True, trusted=False)
        growth = await request(data, path=path, post=True)
        assert growth["entries"] == [entry]
        assert await request({}, path=path) == growth
        await request(data, 409, path=path, post=True)
        data["revision"] = growth["revision"]
        updated = await request(data, path=path, post=True)
        assert len(updated["entries"]) == 1
        data["revision"] = updated["revision"]
        await request(
            data | {"entries": [entry | {"version": "a" * 64}]}, 409, path=path, post=True
        )
        folder = backup.backup(tmp_path, tmp_path / "no_choice", tmp_path.parent / "archive")
        restored = tmp_path.parent / "restored-growth"
        backup.restore(folder, restored, ("records",))
        assert json.loads((restored / "records" / ".growth-v1.json").read_bytes()) == updated
        deleted = await request(data | {"action": "clear", "entries": []}, path=path, post=True)
        assert deleted["entries"] == []
        assert (tmp_path / "a.sgf").is_file()

    asyncio.run(run())


def test_alternative_policy_and_separate_estimate(session, tmp_path):
    _, engine, params = session
    path = "/api/review/alternative"
    base = {
        **params,
        "model": "unit",
        "backend": "eigen",
        "visits": 160,
        "fingerprint": engine.fingerprint,
        "n": 3,
        "reference": "5k",
        "point": 2,
        "basis": {"point": 0, "before": [0.5, 0], "best": [0.5, 1], "after": [0.5, 0]},
    }

    async def measure(moves, **options):
        if profile := options.get("human_profile"):
            assert options["max_visits"] == 1
            assert options["root_symmetries"] == 8
            assert moves == [(BLACK, None), (WHITE, 1)]
            assert options["to_move"] == BLACK
            policy = [0.0] * 362
            policy[0], policy[1], policy[2] = (
                (0.01, 0.01, 0.01) if profile in {"rank_5k", "rank_8d"} else (0.2, 0.4, 0.3)
            )
            policy[-1] = 1 - sum(policy)
            return SimpleNamespace(to_move=BLACK, human_policy=policy)
        assert moves[-1] == (BLACK, 0)
        assert options["max_visits"] == 160
        assert options["to_move"] == WHITE
        return SimpleNamespace(to_move=WHITE, winrate_black=0.3, score_lead_black=-2)

    async def run():
        engine.analyze.side_effect = measure
        reply = await request(base, post=True, path=path)
        assert reply["higher"] == "1d"
        item = reply["candidate"]
        assert item["move"]["point"] == 0
        assert item["higher_rate"] == 0.2
        assert item["estimate"]["score_lead_black"] == -2
        edge = await request(base | {"reference": "8d"}, post=True, path=path)
        assert edge["higher"] == "9d"
        assert edge["candidate"]["move"]["point"] == 0
        await request(base | {"reference": "9d"}, 409, post=True, path=path)
        await request(base | {"point": 1}, 409, post=True, path=path)
        await request(base | {"analysis_revision": "wrong"}, 409, post=True, path=path)
        saved = engine.human_model
        engine.human_model = None
        await request(base, 409, post=True, path=path)
        engine.human_model = saved
        for masked in ("rank_5k", "rank_1d"):

            async def corrupt(moves, *, target=masked, **options):
                result = await measure(moves, **options)
                if options.get("human_profile") == target:
                    result.human_policy[-1] += result.human_policy[2]
                    result.human_policy[2] = -1
                return result

            engine.analyze.side_effect = corrupt
            error = await request(base, 503, post=True, path=path)
            assert error["detail"]["code"] == "engine.human_policy_missing"

        async def replace(moves, **options):
            (tmp_path / "a.analysis.json").write_bytes(b"{}")
            return await measure(moves, **options)

        engine.analyze.side_effect = replace
        await request(base, 409, post=True, path=path)

    asyncio.run(run())


def test_fox_shape_symmetry_and_lookup():
    points = [(i * 41) % 361 for i in range(120)]
    for side in (1, 2):
        baseline = design(points, side)
        assert baseline == design([360 - p for p in points], side)
        assert baseline == design([p // 19 + 19 * (p % 19) for p in points], side)
        assert 0 <= interval(score(baseline, WEIGHTS, OFFSET), INTERVALS)[0] < 14
    assert len(INTERVALS) == 10
    assert len(WEIGHTS) > 10000
    for i, (cut, low, high) in enumerate(INTERVALS):
        assert 0 <= low < high <= 13
        assert interval(cut, INTERVALS) == (low, high)
        if i:
            assert INTERVALS[i - 1][0] < cut
    game, _ = sample(125)
    before = evaluate(game, "imported/t.sgf")
    game.black_name = "9D"
    game.result = "B+R"
    game.moves[120:] = [(BLACK, None)]
    assert evaluate(game, "imported/t.sgf") == before


def test_growth_serializes_simultaneous_writes(session):
    host, _, _ = session
    request_data = GrowthChange(revision="", action="clear", entries=[])

    async def race():
        results = await asyncio.gather(
            *(asyncio.to_thread(transact, host.growth_lock, request_data) for _ in range(9)),
            return_exceptions=True,
        )
        assert sum(isinstance(reply, GrowthBook) for reply in results) == 1
        assert (
            sum(
                isinstance(reply, OperationError) and reply.code == "growth.stale"
                for reply in results
            )
            == 8
        )

    asyncio.run(race())


def test_legacy_strength_cache_only_for_cleanup_or_valid_replacement(tmp_path):
    record = tmp_path / "source.sgf"
    cache = record.with_suffix(".strength.json")
    snap = {
        "file": record.name,
        "record_version": "v",
        "analysis_revision": "a",
        "basis": "b",
        "job_id": "id",
        "state": "done",
        "scope": "black",
        "seq": 2,
        "error": None,
        "scale": "human-profile-v4",
        "completed": 448,
        "total": 448,
        "sides": [
            {
                "color": 1,
                "status": "estimated",
                "sampled": 32,
                "eligible": 32,
                "ranks": ["1k", "1d"],
            },
            {"color": 2, "status": "ready", "sampled": 0, "eligible": 32, "ranks": []},
        ],
    }
    assert strength_cache.publish(record, snap)
    assert storage_usage.inspect_space(tmp_path).strength.removable == 1
    new = dict(
        snap,
        scale=SCALE,
        model_key="c" * 64,
        completed=96,
        total=96,
        sides=[{k: v for k, v in s.items() if k != "ranks"} for s in snap["sides"]],
    )
    new["sides"][0]["rating"] = {"low": 1.5, "center": 4.5, "high": 7.5}
    new["sides"][1]["rating"] = None
    base = dict(new, sides=[dict(s, status="ready", rating=None, sampled=0) for s in new["sides"]])
    assert strength_cache.restore(record, base) is None
    assert strength_cache.publish(record, new)
    assert strength_cache.restore(record, base)["sides"][0]["rating"] == new["sides"][0]["rating"]
    assert strength_cache.restore(record, dict(base, model_key="f" * 64)) is None
    cache.write_bytes(b"unknown")
    assert not strength_cache.publish(record, new)
    assert cache.read_bytes() == b"unknown"
