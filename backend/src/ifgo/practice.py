"""在原谱前缀的独立棋盘上验证重下。估值只使用出题时的引擎和预算。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, FiniteFloat, StrictInt

from ifgo import settings
from ifgo.analysis_queue import SharedQueries, short_analysis
from ifgo.errors import OperationError
from ifgo.katago import EngineError
from ifgo.review_cache import valid_estimate, valid_pick
from ifgo.rules import Board, IllegalMove, opponent

if TYPE_CHECKING:
    from ifgo.katago import EngineManager
    from ifgo.sgf import SgfGame


class PracticeBasis(BaseModel):
    """题目打开时的黑方原始估值。相同模型和预算重算也可能改变答案。"""

    point: int | None = Field(strict=True)
    before: tuple[FiniteFloat, FiniteFloat]
    best: tuple[FiniteFloat, FiniteFloat]
    after: tuple[FiniteFloat, FiniteFloat]

    def matches(self, before: dict, after: dict, area: int) -> bool:
        if not valid_estimate(before) or not valid_estimate(after):
            return False
        pick = before.get("best")
        if not isinstance(pick, dict) or not valid_pick(pick, area):
            return False
        return self.point == pick["point"] and all(
            expected == (actual["winrate_black"], actual["score_lead_black"])
            for expected, actual in ((self.before, before), (self.best, pick), (self.after, after))
        )


class PracticeReq(BaseModel):
    file: str
    record_version: str
    n: int = Field(strict=True, ge=1)
    point: int | None = Field(strict=True)
    visits: int = Field(strict=True, ge=1)
    fingerprint: str | None = None
    model: str
    backend: str
    engine_id: str | None = None
    line: Literal["played", "top", "mine"] | None = None
    limit: Literal[10, 20] = 10
    basis: PracticeBasis | None = None

    def matches(self, data: dict | None, area: int) -> bool:
        if not isinstance(data, dict) or self.basis is None:
            return False
        positions = data.get("positions")
        if not isinstance(positions, list) or len(positions) <= self.n:
            return False
        before, after = positions[self.n - 1 : self.n + 1]
        return bool(
            data.get("record_version") == self.record_version
            and data.get("fingerprint") == self.fingerprint
            and data.get("model") == self.model
            and data.get("backend") == self.backend
            and data.get("visits") == self.visits
            and data.get("perspective") == "black"
            and data.get("pick_version") == 2
            and self.basis.matches(before, after, area)
            and before.get("n") == self.n - 1
            and after.get("n") == self.n
        )


def validate_choice(record: SgfGame, req: PracticeReq) -> dict:
    board = Board(
        record.size,
        record.komi,
        initial_stones=record.initial_stones,
        initial_player=record.initial_player,
    )
    color = record.moves[req.n - 1][0]
    try:
        for side, point in record.moves[: req.n - 1]:
            board.play(side, point)
        if req.basis and req.basis.point is not None and not board.legal(color, req.basis.point):
            raise OperationError(reason="conflict", code="practice.unavailable")
        move = board.play(color, req.point)
    except IllegalMove as exc:
        raise OperationError(reason="invalid", code=exc.code, params=exc.params) from exc
    return {"color": color, "point": req.point, "captured": move.captured}


async def evaluate_choice(
    record: SgfGame,
    req: PracticeReq,
    data: dict,
    manager: EngineManager,
    queries: SharedQueries | None = None,
) -> dict:
    move = validate_choice(record, req)
    positions = data["positions"]
    best = positions[req.n - 1]["best"]
    if req.point == best["point"]:
        estimate = best
    elif req.point == record.moves[req.n - 1][1]:
        estimate = positions[req.n]
    else:
        engine = manager.engine
        if not engine or (
            not req.fingerprint
            or engine.fingerprint != req.fingerprint
            or engine.model.name != req.model
            or engine.backend != req.backend
            or settings.review_visits(is_gpu=engine.is_gpu) != req.visits
        ):
            return {"move": move, "estimate": None}
        try:
            response = await short_analysis(
                engine,
                [*record.moves[: req.n - 1], (move["color"], req.point)],
                queries=queries,
                scope=("choice", req.file, req.record_version, req.model, req.backend, req.n),
                to_move=opponent(move["color"]),
                size=record.size,
                komi=record.komi,
                initial_stones=record.initial_stones,
                max_visits=req.visits,
            )
        except EngineError:
            return {"move": move, "estimate": None}
        if manager.engine is not engine:
            return {"move": move, "estimate": None}
        estimate = {
            "winrate_black": response.winrate_black,
            "score_lead_black": response.score_lead_black,
        }
    return {
        "move": move,
        "estimate": {key: estimate[key] for key in ("winrate_black", "score_lead_black")},
    }


class SparReq(PracticeReq):
    sequence: list[StrictInt | None] = Field(min_length=1, max_length=7)


def _verify_spar(req: SparReq, engine) -> None:
    if (
        req.line is not None
        or len(req.sequence) % 2 != 1
        or req.point != req.sequence[0]
        or (len(req.sequence) > 1 and not req.engine_id)
    ):
        raise OperationError(reason="invalid", code="move.illegal")
    if (
        not engine
        or not req.fingerprint
        or engine.fingerprint != req.fingerprint
        or engine.model.name != req.model
        or engine.backend != req.backend
        or req.visits != settings.review_visits(is_gpu=engine.is_gpu)
        or (req.engine_id is not None and req.engine_id != engine.instance_id)
    ):
        raise OperationError(reason="conflict", code="practice.unavailable")


async def spar_reply(record: SgfGame, req: SparReq, engine, queries: SharedQueries):
    """第一手为本次选择，随后玩家可再走三手。短局不持有活动棋或写入磁盘。"""
    _verify_spar(req, engine)
    validate_choice(record, req)
    board = Board(
        record.size,
        record.komi,
        initial_stones=record.initial_stones,
        initial_player=record.initial_player,
    )
    history = record.moves[: req.n - 1]
    for side, point in history:
        board.play(side, point)
    color = record.moves[req.n - 1][0]
    steps = []

    def append(p):
        nonlocal color
        if steps and board.is_over_by_passes():
            raise OperationError(reason="invalid", code="move.illegal")
        try:
            move = board.play(color, p)
        except IllegalMove as exc:
            raise OperationError(reason="invalid", code=exc.code) from exc
        steps.append({"color": color, "point": p, "captured": move.captured})
        history.append((color, p))
        color = opponent(color)

    for p in req.sequence:
        append(p)
    if not board.is_over_by_passes():
        try:
            result = await short_analysis(
                engine,
                history,
                queries=queries,
                scope=("spar", req.file, req.record_version, req.n),
                size=record.size,
                komi=record.komi,
                initial_stones=record.initial_stones,
                to_move=color,
                max_visits=req.visits,
            )
        except EngineError as exc:
            raise OperationError(reason="conflict", code=exc.code, params=exc.params) from exc
        if result.to_move != color or (not result.top_is_pass and not result.best_moves):
            raise OperationError(reason="conflict", code="practice.unavailable")
        append(None if result.top_is_pass else result.best_moves[0]["point"])
    return {
        "record_version": req.record_version,
        "n": req.n,
        "engine_id": engine.instance_id,
        "moves": steps,
        "ended": len(steps) >= 8 or board.is_over_by_passes(),
        "visits": req.visits,
    }
