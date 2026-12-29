"""仅用人类选点倾向比较档位，不把对局结果、标注或练习带入估算。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product
from statistics import fmean
from typing import TYPE_CHECKING

from ifgo.analysis_queue import EngineError
from ifgo.records.source import human_side
from ifgo.review.scale import BLOCK, RANKS, SAMPLES, TAIL_PERCENT, TIE
from ifgo.rules import BLACK, WHITE

if TYPE_CHECKING:
    from ifgo.sgf import SgfGame

# 均分一票给任意数量的并列档时都可以用整数，累计到分位点不受加法顺序影响。
_VOTE = math.lcm(*range(1, len(RANKS) + 1))
_TOLERANCE = TIE + 1e-12


@dataclass(frozen=True, slots=True)
class Selection:
    color: int
    status: str
    eligible: int | None = None
    numbers: tuple[int, ...] = ()


def select(game: SgfGame, file: str, positions: list[dict], color: int) -> Selection:
    player = human_side(game, file)
    if player and color != player:
        return Selection(color, "ai")
    if (
        game.size != 19
        or game.initial_stones
        or game.handicap
        or game.initial_player != BLACK
        or game.komi not in (6.5, 7.5)
    ):
        return Selection(color, "unsupported")
    # 输入已按整谱缓存和主线契约验证。只检查落子前，不因实战失误剔除局面。
    eligible = []
    for n, (side, point) in enumerate(game.moves[10:170], 11):
        before = positions[n - 1]
        best = before["best"]
        if (
            side == color
            # 同色连走时上一局面的一选属于对方。保留主线历史，但该手不可评。
            and game.moves[n - 2][0] != side
            and point is not None
            and best
            and best["point"] is not None
            and 0.05 <= before["winrate_black"] <= 0.95
        ):
            eligible.append(n)
    count = len(eligible)
    if count < SAMPLES:
        return Selection(color, "too_short", count)
    numbers = tuple(eligible[(2 * j + 1) * count // (2 * SAMPLES)] for j in range(SAMPLES))
    return Selection(color, "ready", count, numbers)


def schedule(selections: tuple[Selection, ...]):
    for j in range(SAMPLES):
        for side in selections:
            if side.numbers:
                yield side.color, side.numbers[j]


def log_probability(policy: list[float], point: int) -> float:
    if (
        len(policy) != 362
        or not all(type(p) in (int, float) and (p == -1 or 0 <= p <= 1) for p in policy)
        # 直接比较闭区间，避免 1 - 0.999 的浮点消减把下界误判为超限。
        or not 0.999 <= math.fsum(p for p in policy if p >= 0) <= 1.001
        or policy[point] < 0
    ):
        raise EngineError(code="engine.human_policy_missing")
    return math.log(max(policy[point], 1e-6))


def _means(rows) -> tuple[float, ...]:
    return tuple(fmean(column) for column in zip(*rows, strict=True))


def _leaders(scores: tuple[float, ...]) -> list[int]:
    peak = max(scores)
    return [i for i, score in enumerate(scores) if peak - score <= _TOLERANCE]


def _endpoint(votes: list[int], order: range) -> int:
    threshold = sum(votes) * TAIL_PERCENT
    total = 0
    for i in order:
        total += votes[i]
        if 100 * total >= threshold:
            return i
    raise AssertionError


def estimate(rows: list[tuple[float, ...]]) -> list[str]:
    """以全样本和分块重采样的两端给出参考范围，不将票数解释为定级概率。"""
    if len(rows) != SAMPLES or any(
        len(row) != len(RANKS) or not all(map(math.isfinite, row)) for row in rows
    ):
        raise EngineError(code="engine.human_policy_missing")
    blocks = [_means(rows[i : i + BLOCK]) for i in range(0, SAMPLES, BLOCK)]
    if sum(max(b) - min(b) > _TOLERANCE for b in blocks) < 2:
        return []

    # 枚举全部 4⁴ 种有序组合。只复用分组均值，无需额外引擎查询或随机数。
    votes = [0] * len(RANKS)
    for sample in product(blocks, repeat=len(blocks)):
        leaders = _leaders(_means(sample))
        for i in leaders:
            votes[i] += _VOTE // len(leaders)

    # 全样本近似并列档始终纳入，避免遗漏只在完整棋局上突出的档位。
    full = _leaders(_means(blocks))
    lo = min(full[0], _endpoint(votes, range(len(RANKS))))
    hi = max(full[-1], _endpoint(votes, range(len(RANKS) - 1, -1, -1)))
    if lo == 0 and hi == len(RANKS) - 1:
        return []
    return [RANKS[lo]] if lo == hi else [RANKS[lo], RANKS[hi]]


def selections(game: SgfGame, file: str, data: dict) -> tuple[Selection, ...]:
    return tuple(select(game, file, data["positions"], c) for c in (BLACK, WHITE))
