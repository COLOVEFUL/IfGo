"""仅用人类选点倾向比较档位，不把对局结果、标注或练习带入估算。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product
from statistics import fmean
from typing import TYPE_CHECKING

from ifgo.analysis_queue import EngineError
from ifgo.records.source import human_side
from ifgo.review.scale import (
    MINIMUM,
    RANKS,
    SAMPLES,
    SMALL_GROUPS,
    STANDARD_GROUPS,
    TAIL_PERCENT,
    TIE,
)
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
    extra: int = 0


def _midpoints(items, count):
    return [items[(2 * j + 1) * len(items) // (2 * count)] for j in range(count)]


def _combine(color, primary, reserves):
    count = len(primary)
    extra = max(0, MINIMUM - count)
    if extra > 4 or extra > len(reserves):
        return Selection(color, "too_short", count)
    chosen = _midpoints(primary, min(SAMPLES, count)) + _midpoints(reserves, extra)
    return Selection(color, "ready", count + extra, tuple(sorted(chosen)), extra)


def _available(before, n, side, color, game):
    best = before["best"]
    # 同色连走时上一局面的一选属于对方。保留主线历史，但该手不可评。
    return (
        side == color
        and game.moves[n - 2][0] != side
        and game.moves[n - 1][1] is not None
        and best
        and best["point"] is not None
    )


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
    eligible, reserves = [], []
    for n, (side, _) in enumerate(game.moves[10:170], 11):
        before = positions[n - 1]
        if not _available(before, n, side, color, game):
            continue
        win = before["winrate_black"]
        lead = before.get("score_lead_black")
        if 0.05 <= win <= 0.95:
            eligible.append(n)
        elif 0.02 <= win <= 0.98 and lead is not None and abs(lead) <= 10:
            reserves.append(n)
    return _combine(color, eligible, reserves)


def schedule(selections: tuple[Selection, ...]):
    for j in range(SAMPLES):
        for side in selections:
            if j < len(side.numbers):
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


def _endpoint(votes: list[int], order: range, tail: int) -> int:
    threshold = sum(votes) * tail
    total = 0
    for i in order:
        total += votes[i]
        if 100 * total >= threshold:
            return i
    raise AssertionError


def estimate(rows: list[tuple[float, ...]]) -> list[str]:
    """以全样本和分块重采样的两端给出参考范围，不将票数解释为定级概率。"""
    if not MINIMUM <= len(rows) <= SAMPLES or any(
        len(row) != len(RANKS) or not all(map(math.isfinite, row)) for row in rows
    ):
        raise EngineError(code="engine.human_policy_missing")
    small = len(rows) < 24
    count = SMALL_GROUPS if small else STANDARD_GROUPS
    tail = 10 if small else TAIL_PERCENT
    blocks = [rows[i * len(rows) // count : (i + 1) * len(rows) // count] for i in range(count)]
    if sum(max(b) - min(b) > _TOLERANCE for b in map(_means, blocks)) < (3 if small else 2):
        return []

    # 枚举所有有序组合。按实际组长逐行复算，无需额外引擎查询或随机数。
    votes = [0] * len(RANKS)
    for sample in product(blocks, repeat=len(blocks)):
        leaders = _leaders(_means([row for group in sample for row in group]))
        for i in leaders:
            votes[i] += _VOTE // len(leaders)

    # 全样本近似并列档始终纳入，避免遗漏只在完整棋局上突出的档位。
    full = _leaders(_means(rows))
    lo = min(full[0], _endpoint(votes, range(len(RANKS)), tail))
    hi = max(full[-1], _endpoint(votes, range(len(RANKS) - 1, -1, -1), tail))
    if lo == 0 and hi == len(RANKS) - 1:
        return []
    return [RANKS[lo]] if lo == hi else [RANKS[lo], RANKS[hi]]


def selections(game: SgfGame, file: str, data: dict) -> tuple[Selection, ...]:
    return tuple(select(game, file, data["positions"], c) for c in (BLACK, WHITE))
