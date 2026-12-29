"""以两档 Human SL 选点倾向筛选另一手，独立按主网估值。"""

import asyncio
import math

from pydantic import Field

from ifgo import settings
from ifgo.analysis_queue import EngineError, short_analysis
from ifgo.errors import OperationError
from ifgo.practice import PracticeReq, validate_choice
from ifgo.review.scale import RANKS, SYMMETRIES, Rank
from ifgo.review.strength import engine_error, model_stamp
from ifgo.rules import Board, opponent


class AlternativeReq(PracticeReq):
    reference: Rank
    analysis_revision: str = Field(min_length=1)


def _check(ok):
    if not ok:
        raise OperationError(reason="conflict", code="practice.unavailable")


def _current(state, engine, req, stamp):
    _check(state.engine.is_current(engine) and model_stamp(engine) == stamp)
    _check(
        engine.fingerprint == req.fingerprint
        and engine.model.name == req.model
        and engine.backend == req.backend
        and settings.review_visits(is_gpu=engine.is_gpu) == req.visits
    )
    job = state.reviews.active.get(req.file)
    _check(not state.reviews.cleaning and (not job or job.status == "done"))


async def _policy(game, engine, queries, req, rank, *, side):
    result = await short_analysis(
        engine,
        game.moves[: req.n - 1],
        queries=queries,
        scope=("human-alternative", req.file, req.record_version, req.analysis_revision, rank),
        to_move=side,
        size=game.size,
        komi=game.komi,
        initial_stones=game.initial_stones,
        max_visits=1,
        human_profile=f"rank_{rank}",
        root_symmetries=SYMMETRIES,
        strict_review=True,
    )
    policy = result.human_policy
    played = game.moves[req.n - 1][1]
    if (
        result.to_move != side
        or len(policy) != game.size**2 + 1
        or not all(type(p) in (int, float) and (p == -1 or 0 <= p <= 1) for p in policy)
        or policy[played if played is not None else -1] < 0
        or not 0.999 <= math.fsum(p for p in policy if p >= 0) <= 1.001
    ):
        raise EngineError(code="engine.human_policy_missing")
    return policy


def _choose(game, n, ref, strong):
    board = Board(
        game.size, game.komi, initial_stones=game.initial_stones, initial_player=game.initial_player
    )
    for color, p in game.moves[: n - 1]:
        board.play(color, p)
    color, actual = game.moves[n - 1]
    ranked = sorted(range(game.size**2), key=lambda i: -strong[i])
    return next(
        (p for p in ranked if p != actual and 0 <= ref[p] < strong[p] and board.legal(color, p)),
        None,
    )


async def _measure(game, state, engine, req, choice, *, side):
    try:
        answer = await short_analysis(
            engine,
            [*game.moves[: req.n - 1], (side, choice)],
            queries=state.queries,
            scope=("human-verify", req.file, req.record_version, req.analysis_revision),
            to_move=opponent(side),
            size=game.size,
            komi=game.komi,
            initial_stones=game.initial_stones,
            max_visits=req.visits,
            strict_review=True,
        )
    except EngineError:
        return None
    if (
        answer.to_move != opponent(side)
        or not 0 <= answer.winrate_black <= 1
        or not math.isfinite(answer.score_lead_black)
    ):
        return None
    return {"winrate_black": answer.winrate_black, "score_lead_black": answer.score_lead_black}


async def compare(state, engine, req, game):
    side, played = game.moves[req.n - 1]
    index = RANKS.index(req.reference)
    _check(req.line is None and req.point == played and index < len(RANKS) - 1)
    _check(game.size in settings.BOARD_SIZES and req.fingerprint and engine)
    higher = RANKS[min(index + 2, len(RANKS) - 1)]
    load_error = await asyncio.to_thread(engine_error, engine)
    if load_error:
        raise OperationError(reason="conflict", code=load_error)
    stamp = model_stamp(engine)
    _current(state, engine, req, stamp)
    low = await _policy(game, engine, state.queries, req, req.reference, side=side)
    _current(state, engine, req, stamp)
    high = await _policy(game, engine, state.queries, req, higher, side=side)
    _current(state, engine, req, stamp)
    point = _choose(game, req.n, low, high)
    response = {"higher": higher, "reference": req.reference, "candidate": None}
    if point is not None:
        move = validate_choice(game, req.model_copy(update={"point": point}))
        estimate = await _measure(game, state, engine, req, point, side=side)
        response["candidate"] = {
            "move": move,
            "estimate": estimate,
            "lower_rate": low[point],
            "higher_rate": high[point],
        }
    _check(await asyncio.to_thread(engine_error, engine) is None)
    _current(state, engine, req, stamp)
    return response
