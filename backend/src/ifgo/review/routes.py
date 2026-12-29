"""复盘 HTTP 边界。业务状态由当前应用注入。"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from ifgo import contracts as wire
from ifgo import settings
from ifgo.analysis_queue import on_engine
from ifgo.contracts import NDJSON, PracticeReply, ReviewControlReply, ReviewQuickHint
from ifgo.errors import OperationError, err_detail
from ifgo.hint_response import hint_data
from ifgo.hints import start_bound
from ifgo.katago import EngineError, EngineManager, KataGoEngine
from ifgo.practice import PracticeReq, SparReq, evaluate_choice, spar_reply, validate_choice
from ifgo.records.identity import RecordStamp
from ifgo.records.source import (
    _load_record,
    _parse_record,
    _read_record,
    _read_review_analysis,
    _record_key,
)
from ifgo.review.alternative import AlternativeReq, compare
from ifgo.review.jobs import ReviewReq  # noqa: TC001
from ifgo.review.strength import source_for
from ifgo.rules import opponent
from ifgo.transport_errors import map_failures
from ifgo.variations import variation_stream
from ifgo.wire.review import SparReply

if TYPE_CHECKING:
    from pathlib import Path


def _check_quick_source(file: str, path: Path, version: str) -> None:
    # 同一份字节已解析过。仅在内容变化时重验新谱，区分损坏与正常换谱。
    raw, current, digest = _read_record(file)
    if current != path or digest != version:
        _parse_record(raw)
        raise HTTPException(409, err_detail("record.stale"))


class ReviewAPI:
    def __init__(self, current, takeover):
        self.current = current
        self.router = APIRouter(prefix="/api/review")
        self.router.get("/hint/stream", response_class=StreamingResponse, responses=NDJSON)(
            self.review_hint_stream
        )
        self.router.get("/hint", response_model=ReviewQuickHint, response_model_exclude_unset=True)(
            self.review_hint
        )
        self.router.post("/practice", response_model=PracticeReply, responses=NDJSON)(self.practice)
        self.router.post("/alternative", response_model=wire.HumanComparison)(self.alternative)
        self.router.post("/spar", response_model=SparReply)(self.spar)
        self.router.post("/takeover", response_model=wire.GameReply)(takeover)
        self.router.post(
            "/analyze", response_model=ReviewControlReply, response_model_exclude_unset=True
        )(self.review_analyze)
        self.router.get(
            "/snapshot", response_model=ReviewControlReply, response_model_exclude_unset=True
        )(self.review_snapshot)

        self.router.get("/strength", response_model=wire.StrengthSnapshot)(self.strength_snapshot)
        self.router.post("/strength", response_model=wire.StrengthSnapshot)(self.strength_control)

    @map_failures
    async def strength_snapshot(
        self,
        response: Response,
        file: str = Query(min_length=1),
        record_version: str = Query(min_length=1),
        analysis_revision: str = Query(min_length=1),
    ):
        response.headers["Cache-Control"] = "no-store"
        return await self.current().strength.read(file, record_version, analysis_revision)

    @map_failures
    async def strength_control(self, req: wire.StrengthRequest):
        return await self.current().strength.control(req)

    @map_failures
    async def review_analyze(self, req: ReviewReq):
        return await self.current().reviews.submit(req)

    @map_failures
    async def review_snapshot(self, file: str, record_version: str, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return await self.current().reviews.get(file, record_version)

    @map_failures
    async def review_hint_stream(
        self, file: str, moves: int, record_version: str
    ) -> StreamingResponse:
        state = self.current()
        pinned = state.engine.engine
        sgf, path, version = await asyncio.to_thread(_load_record, file)
        if version != record_version or not 0 <= moves <= len(sgf.moves):
            raise HTTPException(409, err_detail("record.stale"))
        n = moves
        hist = list(sgf.moves[:n])
        return StreamingResponse(
            state.hints.stream(
                state.engine,
                hist,
                to_move=opponent(hist[-1][0]) if hist else sgf.initial_player,
                size=sgf.size,
                komi=sgf.komi,
                initial_stones=sgf.initial_stones,
                source=(path, version, sgf.initial_player),
                stamp=RecordStamp(path, version, n),
                pinned=pinned,
                is_current=lambda: True,
            ),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    def _quick_visits(self, manager: EngineManager, engine: KataGoEngine) -> int:
        state = self.current()
        if state.exit_task is not None:
            raise HTTPException(503, err_detail("app.exiting"))
        if manager is not state.engine or not manager.is_current(engine):
            raise HTTPException(503, err_detail("engine.exited"))
        return settings.HINT_VISITS if engine.is_gpu else settings.HINT_VISITS_CPU

    @map_failures
    async def review_hint(
        self, file: str, moves: int, record_version: str, response: Response
    ) -> dict:
        """原谱前缀的单次补算。文件版本取自打开详情时读取的原始字节。"""
        state = self.current()
        pinned = state.engine.engine
        sgf, path, version = await asyncio.to_thread(_load_record, file)
        if version != record_version or not 0 <= moves <= len(sgf.moves):
            raise HTTPException(409, err_detail("record.stale"))
        cache = state.quick_cache
        manager = state.engine
        try:
            engine = await start_bound(manager, pinned)
            visits = self._quick_visits(manager, engine)
            key = (path, version, moves, visits)
            data = cache.get(engine, key)
            if data is None:
                hist = list(sgf.moves[:moves])
                to_move = opponent(hist[-1][0]) if hist else sgf.initial_player
                ana = await state.queries.get(
                    ("quick", id(engine), *key),
                    lambda: on_engine(
                        manager,
                        engine,
                        hist,
                        to_move=to_move,
                        max_visits=visits,
                        size=sgf.size,
                        komi=sgf.komi,
                        initial_stones=sgf.initial_stones,
                    ),
                )
                data = hint_data(ana, to_move, moves) | {"record_version": version}
        except EngineError as e:
            raise HTTPException(503, err_detail(e.code, e.params)) from e
        # 即使命中缓存，等待引擎就绪期间也可能换谱。终检之后直到发布不再让出执行权。
        await asyncio.to_thread(_check_quick_source, file, path, version)
        if self._quick_visits(manager, engine) != visits:
            raise HTTPException(503, err_detail("engine.exited"))
        cache.remember(engine, key, data)
        response.headers["Cache-Control"] = "no-store"
        return data

    async def _practice_data(self, req: PracticeReq):
        state = self.current()
        sgf, path, version = _load_record(req.file)
        if version != req.record_version or req.n > len(sgf.moves):
            raise HTTPException(409, err_detail("record.stale"))
        req = req.model_copy(update={"file": _record_key(path)})
        job = state.reviews.active.get(req.file)
        data = job.analysis if job else None
        if not req.matches(data, sgf.size**2):
            # 重算期间旧完整缓存仍可匹配原题；两者都不符时禁止静默改题。
            data = await asyncio.to_thread(_read_review_analysis, path, sgf)
        if not data or not req.matches(data, sgf.size**2):
            raise HTTPException(409, err_detail("practice.unavailable"))
        if _read_record(req.file)[2] != version:
            raise HTTPException(409, err_detail("record.stale"))
        return sgf, path, version, data

    @map_failures
    async def alternative(self, req: AlternativeReq) -> dict:
        state = self.current()
        engine = state.engine.engine
        source = await asyncio.to_thread(
            source_for, req.file, req.record_version, req.analysis_revision
        )
        req = req.model_copy(update={"file": source.file})
        sgf, _, _, _ = await self._practice_data(req)
        try:
            result = await compare(state, engine, req, sgf)
        except EngineError as exc:
            raise HTTPException(503, err_detail(exc.code, exc.params)) from exc
        await asyncio.to_thread(source.verify)
        if not engine or not state.engine.is_current(engine):
            raise HTTPException(409, err_detail("practice.unavailable"))
        return result

    @map_failures
    async def spar(self, req: SparReq) -> dict:
        state = self.current()
        pinned = state.engine.engine
        sgf, _, _, _ = await self._practice_data(req)
        if not pinned or not state.engine.is_current(pinned):
            raise HTTPException(409, err_detail("practice.unavailable"))
        result = await spar_reply(sgf, req, pinned, state.queries)
        await self._practice_data(req)
        if not state.engine.is_current(pinned) or pinned.fingerprint != req.fingerprint:
            raise HTTPException(409, err_detail("practice.unavailable"))
        return result

    @map_failures
    async def practice(self, req: PracticeReq) -> dict | StreamingResponse:
        state = self.current()
        pinned = state.engine.engine
        sgf, path, version, data = await self._practice_data(req)
        req = req.model_copy(update={"file": _record_key(path)})
        if req.line is None:
            result = await evaluate_choice(sgf, req, data, state.engine, state.queries)
            if _load_record(req.file)[2] != version:
                raise HTTPException(409, err_detail("record.stale"))
            return result
        color, played = sgf.moves[req.n - 1]
        if req.line == "mine":
            # 自选首手也须从开局按完整历史复核，不能把停着当作未作答。
            first = validate_choice(sgf, req)["point"]
        else:
            first = (
                played if req.line == "played" else data["positions"][req.n - 1]["best"]["point"]
            )
        if req.point != first:
            raise HTTPException(409, err_detail("practice.unavailable"))
        engine = state.engine.engine
        if (
            not engine
            or engine is not pinned
            or not engine.ready
            or (req.engine_id is not None and engine.instance_id != req.engine_id)
            or not req.fingerprint
            or engine.fingerprint != req.fingerprint
            or engine.model.name != req.model
            or engine.backend != req.backend
            or settings.review_visits(is_gpu=engine.is_gpu) != req.visits
        ):
            raise HTTPException(409, err_detail("practice.unavailable"))
        replies = variation_stream(
            state.engine,
            sgf.moves[: req.n - 1],
            [first],
            limit=req.limit,
            size=sgf.size,
            komi=sgf.komi,
            initial_stones=sgf.initial_stones,
            initial_player=sgf.initial_player,
            played_color=color,
            stamp=RecordStamp(path, version, req.n - 1),
            queries=state.queries,
            scope=("practice", req.line, req.model, req.backend, req.visits),
            pinned=pinned,
            current=lambda: state.engine.engine is engine,
        )

        async def checked():
            async for frame in replies:
                try:
                    await self._practice_data(req)
                    valid = (
                        state.engine.engine is engine
                        and engine.ready
                        and engine.fingerprint == req.fingerprint
                        and (req.engine_id is None or state.engine.is_current(engine))
                    )
                except (HTTPException, OperationError):
                    valid = False
                if not valid:
                    yield json.dumps({"error": err_detail("practice.unavailable")}) + "\n"
                    return
                yield frame

        return StreamingResponse(checked(), media_type="application/x-ndjson")
