"""题面校验、独立搜索与版本派生。原谱只在收藏时读取。"""

import asyncio

from pydantic import ValidationError

from ifgo import runtime, settings
from ifgo.analysis_queue import EngineError, short_analysis
from ifgo.errors import OperationError
from ifgo.practice import PracticeReq, validate_choice
from ifgo.records.source import _load_record, _read_record, _read_review_analysis, _record_key
from ifgo.review.jobs import _review_pick
from ifgo.rules import opponent
from ifgo.study import store
from ifgo.study.models import (
    Diagram,
    Evaluation,
    Ply,
    Snapshot,
    StudyStone,
    require,
)


def library():
    app = runtime.current_state()
    if app.study is None:
        app.study = store.StudyStore(runtime.records_dir())
    return app.study


async def collect(req: PracticeReq):
    game, path, version = await asyncio.to_thread(_load_record, req.file)
    require(req.record_version == version and 1 <= req.n <= len(game.moves), "record.stale")
    key = _record_key(path)
    job = runtime.current_state().reviews.active.get(key)
    data = job.analysis if job else None
    if not req.matches(data, game.size**2):
        data = await asyncio.to_thread(_read_review_analysis, path, game)
    require(
        bool(
            data
            and req.fingerprint
            and req.basis
            and req.matches(data, game.size**2)
            and data.get("file", "").replace("\\", "/") == key
        ),
        "practice.unavailable",
    )
    assert req.basis is not None
    assert req.fingerprint is not None
    color, played = game.moves[req.n - 1]
    validate_choice(game, req.model_copy(update={"point": played}))
    d = Diagram(
        size=game.size,
        komi=game.komi,
        color=color,
        initial_player=game.initial_player,
        initial_stones=[StudyStone(color=c, point=p) for c, p in game.initial_stones],
        moves=[Ply(color=c, point=p) for c, p in game.moves[: req.n - 1]],
    )

    def estimate(pair):
        return Evaluation(winrate_black=pair[0], score_lead_black=pair[1])

    try:
        snap = Snapshot(
            diagram=d,
            record_version=version,
            played=played,
            best=req.basis.point,
            before=estimate(req.basis.before),
            top=estimate(req.basis.best),
            after=estimate(req.basis.after),
            model=req.model,
            backend=req.backend,
            visits=req.visits,
            fingerprint=req.fingerprint,
        )
    except ValidationError as exc:
        raise OperationError(reason="conflict", code="practice.unavailable") from exc
    require((await asyncio.to_thread(_read_record, key))[2] == version, "record.stale")
    return await library().run(store.create, snap, store.now())


async def search(engine, d, visits, tail):
    local = runtime.current_state()
    moves = [(m.color, m.point) for m in d.moves] + tail
    return await short_analysis(
        engine,
        moves,
        queries=local.queries,
        scope=("study", engine.fingerprint),
        to_move=opponent(d.color) if tail else d.color,
        max_visits=visits,
        size=d.size,
        komi=d.komi,
        initial_stones=tuple((v.color, v.point) for v in d.initial_stones),
        strict_review=True,
    )


def score(ana):
    return Evaluation(winrate_black=ana.winrate_black, score_lead_black=ana.score_lead_black)


async def estimate_move(item, snap):
    if item.action == "reveal":
        return None
    if item.point == snap.best:
        return snap.top
    if item.point == snap.played:
        return snap.after
    manager = runtime.current_state().engine
    engine = manager.engine
    if (
        not engine
        or not engine.ready
        or engine.fingerprint != snap.fingerprint
        or engine.model.name != snap.model
        or engine.backend != snap.backend
        or settings.review_visits(is_gpu=engine.is_gpu) != snap.visits
    ):
        return None
    try:
        ans = await search(engine, snap.diagram, snap.visits, [(snap.diagram.color, item.point)])
        return score(ans) if engine is manager.engine and engine.ready else None
    except (EngineError, ValueError):
        return None


async def submit(req, *, retry=False):
    db = library()
    if retry:
        work = await db.run(store.retry, req.request_id)
    else:
        work = await db.run(store.begin_attempt, req, store.now())
    if work is None:
        return await db.run(store.answer, req.edition)
    item, snap = work
    estimate = await estimate_move(item, snap)
    return await db.run(store.finish, item, snap, estimate, store.now())


async def reanalyze(key):
    previous = (await library().run(store.answer, key)).answer
    manager = runtime.current_state().engine
    engine = manager.engine
    require(engine and engine.ready and engine.fingerprint, "practice.unavailable")
    assert engine is not None
    assert engine.fingerprint is not None
    d = previous.diagram
    budget = settings.review_visits(is_gpu=engine.is_gpu)
    try:
        root = await search(engine, d, budget, [])
        best = _review_pick(root)
        require(best and manager.engine is engine and engine.ready, "practice.unavailable")
        assert best is not None
        child = await search(engine, d, budget, [(d.color, previous.played)])
        require(manager.engine is engine and engine.ready, "practice.unavailable")
        fresh = Snapshot(
            diagram=d,
            record_version=previous.record_version,
            played=previous.played,
            best=best["point"],
            before=score(root),
            after=score(child),
            top=Evaluation(
                winrate_black=best["winrate_black"], score_lead_black=best["score_lead_black"]
            ),
            model=engine.model.name,
            backend=engine.backend,
            visits=budget,
            fingerprint=engine.fingerprint,
        )
        fresh.validate_board()
    except (EngineError, ValueError) as exc:
        raise OperationError(reason="conflict", code="practice.unavailable") from exc
    return await library().run(store.create, fresh, store.now(), key)
