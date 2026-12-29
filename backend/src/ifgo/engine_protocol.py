"""KataGo 坐标、原始行的有效性和黑方视角投影。"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

from ifgo import settings
from ifgo.analysis_queue import EngineError
from ifgo.rules import BLACK

log = logging.getLogger("ifgo.katago")

KATA_LETTERS = "ABCDEFGHJKLMNOPQRST"  # 跳过 I


def to_kata_coords(point: int, size: int = 19) -> str:
    x, y = point % size, point // size
    return f"{KATA_LETTERS[x]}{size - y}"


def from_kata_coords(s: str, size: int = 19) -> int:
    x = KATA_LETTERS.index(s[0].upper())
    y = size - int(s[1:])
    if x >= size or not 0 <= y < size:
        msg = f"坐标越界: {s}"
        raise ValueError(msg)
    return y * size + x


def _numeric(value: object, low: float = -math.inf, high: float = math.inf) -> bool:
    try:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and low <= value <= high
        )
    except OverflowError:
        return False


def _estimate(info: dict) -> bool:
    return (
        isinstance(info, dict)
        and _numeric(info.get("winrate"), 0, 1)
        and _numeric(info.get("scoreLead"))
    )


def _check_reply(data: dict, size: int, to_move: int, expected_turn: int | None) -> None:
    """校验原始报告。ID 只负责路由，手数、行棋方和数值仍要与查询相符。"""
    root = data.get("rootInfo")
    if not isinstance(root, dict) or not _estimate(root):
        raise EngineError(code="review.invalid_result")
    if expected_turn is not None and (
        type(data.get("turnNumber")) is not int
        or data["turnNumber"] != expected_turn
        or root.get("currentPlayer") != ("B" if to_move == BLACK else "W")
    ):
        raise EngineError(code="review.invalid_result")
    own = data.get("ownership")
    moves = data.get("moveInfos", [])
    visits = root.get("visits", 0)
    if (
        not isinstance(own, list)
        or len(own) != size**2
        or not all(_numeric(v, -1, 1) for v in own)
        or not isinstance(moves, list)
        or type(visits) is not int
        or visits < 0
    ):
        raise EngineError(code="review.invalid_result")
    for info in moves:
        _check_move(info, size)


def _check_move(info: dict, size: int) -> None:
    if not _estimate(info) or type(info.get("order", 0)) is not int or info.get("order", 0) < 0:
        raise EngineError(code="review.invalid_result")
    move = info.get("move")
    if not isinstance(move, str):
        raise EngineError(code="review.invalid_result")
    if move.lower() != "pass":
        try:
            from_kata_coords(move, size)
        except (IndexError, ValueError) as exc:
            raise EngineError(code="review.invalid_result") from exc


def _principal_variation(info: dict, point: int, size: int) -> list[int | None]:
    """KataGo 的 pv 从候选本身开始。截断异常尾部，不能跳过一手导致黑白错位。"""
    line: list[int | None] = [point]
    pv = info.get("pv")
    if not isinstance(pv, list) or not pv or pv[0] != info["move"]:
        return line
    for move in pv[1 : settings.VARIATION_REPLIES + 1]:
        if not isinstance(move, str):
            break
        try:
            line.append(None if move.lower() == "pass" else from_kata_coords(move, size))
        except (ValueError, IndexError):
            break
    return line


@dataclass
class Analysis:
    """一次局面分析的归一化结果（一律“黑方视角”：胜率>0 为黑优）。

    引擎输出本身即黑方视角（启动时已钉死 reportAnalysisWinratesAs=BLACK），
    这里不做任何翻转；to_move 仅记录该局面轮谁走，供上层参考。
    """

    to_move: int  # 分析局面下该谁走（不参与胜率换算）
    winrate_black: float  # 0..1
    score_lead_black: float  # 目差（黑领先为正）
    ownership: list[float]  # +黑 -白，len=size*size
    best_moves: list[dict] = field(default_factory=list)
    # pv 为从候选自身开始的落点数组，None 表示停一手。
    visits: int = 0
    human_policy: list[float] = field(default_factory=list)
    policy: list[float] = field(default_factory=list)
    top_is_pass: bool = False  # 保留搜索第一候选的 pass，推荐列表仍只包含落点
    pass_winrate_black: float | None = None  # 停一手也有独立的落子后胜率
    pass_score_lead_black: float | None = None
    trace_id: str | None = None


def normalize(
    data: dict,
    to_move: int,
    size: int,
    *,
    strict_review: bool = False,
    expected_turn: int | None = None,
) -> Analysis:
    """归一化引擎输出。启动已钉死 reportAnalysisWinratesAs=BLACK，
    winrate/scoreLead/ownership 本身即黑方视角（+黑 −白），直接透传。

    历史 bug：曾以为输出是“行棋方视角”而按 to_move 翻转，导致所有轮白走
    的局面胜率/归属被反向（复盘曲线在 50% 上下锯齿、白回合形势判断黑白颠倒）。
    可用 rootInfo.currentPlayer 核对行棋方，但视角本身不再依赖 to_move。
    """
    _check_reply(data, size, to_move, expected_turn)
    if strict_review and data.get("isDuringSearch"):
        raise EngineError(code="review.invalid_result")
    root = data["rootInfo"]
    ownership = list(data["ownership"])
    best: list[dict] = []
    ordered = sorted(data.get("moveInfos", []), key=lambda m: m.get("order", 99))
    passing = next((m for m in ordered if m.get("move", "").lower() == "pass"), {})
    for m in ordered:
        mv = m.get("move", "")
        if not mv or mv.lower() == "pass":
            continue
        try:
            point = from_kata_coords(mv, size)
        except (ValueError, IndexError):
            continue
        best.append(
            {
                "point": point,
                "order": m.get("order", 99),
                "prior": m.get("prior", 0.0),
                "winrate_black": m["winrate"],
                "score_lead_black": m["scoreLead"],
                "pv": _principal_variation(m, point, size),
            }
        )
    return Analysis(
        to_move=to_move,
        winrate_black=root["winrate"],
        score_lead_black=root["scoreLead"],
        ownership=ownership,
        best_moves=best,
        visits=root.get("visits", 0),
        human_policy=data["humanPolicy"] if isinstance(data.get("humanPolicy"), list) else [],
        policy=list(data.get("policy") or []),
        top_is_pass=bool(ordered and ordered[0].get("move", "").lower() == "pass"),
        pass_winrate_black=passing.get("winrate"),
        pass_score_lead_black=passing.get("scoreLead"),
    )
