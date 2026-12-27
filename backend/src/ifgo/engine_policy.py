"""按难度组织实战请求与合法候选采样。"""

from __future__ import annotations

import logging
import math
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ifgo.engine_protocol import Analysis
from ifgo import settings
from ifgo.analysis_queue import EngineError
from ifgo.rules import Board
from ifgo.strength import quick_move

log = logging.getLogger("ifgo.katago")


async def pick_move(
    engine,
    moves: list[tuple[int, int | None]],
    to_move: int,
    difficulty: str,
    *,
    size: int = 19,
    komi: float = settings.KOMI,
    style: str = "human",
) -> tuple[int | None, Analysis]:
    """按难度选点。返回 (落点(None=停一手), 分析结果)。"""
    difficulty = settings.normalize_difficulty(difficulty)
    if difficulty not in settings.DIFFICULTY_PRESETS:
        msg = "未知难度"
        raise EngineError(msg, code="game.bad_difficulty")
    preset = settings.DIFFICULTY_PRESETS[difficulty]
    human = preset["pick"] == "human" and style == "human"
    quick = preset["pick"] == "human" and style == "rank"
    if style not in {"rank", "human"} or (quick and difficulty not in settings.QUICK_RANKS):
        msg = "快速模式不支持此段级位"
        raise EngineError(msg, code="game.quick_rank_unavailable")
    if human and not engine.human_model:
        msg = "缺少人类棋风模型"
        raise EngineError(msg, code="engine.human_model_required")
    if human and size not in settings.BOARD_SIZES:
        msg = "不支持的对局路数"
        raise EngineError(msg, code="game.bad_board_size")
    visits = preset["cpu_visits"] if not engine.is_gpu else preset["visits"]
    if quick:
        visits = 1
    ana = await engine.analyze(
        moves,
        to_move=to_move,
        max_visits=visits,
        size=size,
        komi=komi,
        human_profile=preset["profile"] if human else None,
        priority=100,
        include_policy=quick,
    )
    legal = None
    if human or quick:
        board = Board(size=size, komi=komi)
        for color, point in moves:
            board.play(color, point)
        legal = set(board.legal_moves(to_move))
    if quick:
        if (
            len(ana.policy) != size * size + 1
            or not all(math.isfinite(w) for w in ana.policy)
            or not any(w > 0 for w in ana.policy)
        ):
            msg = "无有效策略"
            raise EngineError(msg, code="engine.policy_missing")
        assert legal is not None
        return quick_move(ana.policy, legal, difficulty, model=engine.model.name), ana
    point = choose(ana, preset, legal, size=size)
    return point, ana


def choose(
    ana: Analysis,
    preset: dict,
    legal: set[int] | None = None,
    *,
    size: int = settings.BOARD_SIZE,
) -> int | None:
    if preset["pick"] == "human":
        msg = "无有效人类策略"
        # 缺字段/模型不兼容必须报错，绝不静默用超强主网络替代目标等级。
        if len(ana.human_policy) != size * size + 1:
            raise EngineError(msg, code="engine.human_policy_missing")
        if ana.top_is_pass:
            return None
        choices = [
            (p, weight)
            for p, weight in enumerate(ana.human_policy[:-1])
            if math.isfinite(weight) and weight > 0 and (legal is None or p in legal)
        ]
        if not choices:
            if legal:
                raise EngineError(msg, code="engine.human_policy_missing")
            return None
        points, weights = zip(*choices, strict=True)
        return random.choices(points, weights=weights, k=1)[0]  # noqa: S311
    if ana.top_is_pass or not ana.best_moves:
        return None
    return ana.best_moves[0]["point"]
