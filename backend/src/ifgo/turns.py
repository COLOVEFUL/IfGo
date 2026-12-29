"""仅在协调器持有的局面仍有效时提交应手和点目。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ifgo.errors import payload_of
from ifgo.game import (
    STATUS_ENDED,
    STATUS_SCORING,
    GameSession,
)
from ifgo.katago import Analysis, EngineError
from ifgo.rules import BLACK, EMPTY, WHITE, IllegalMove
from ifgo.teaching import assess

log = logging.getLogger(__name__)


if TYPE_CHECKING:
    from ifgo.sessions import SessionCoordinator


def _required_analysis(value: Analysis | None) -> Analysis:
    if value is None:
        raise EngineError(code="engine.exited")
    return value


async def _pause(owner, g, current, moves):
    if not g.teaching:
        return False
    if g.lesson:
        return True
    if not g.lesson_accepted and moves and moves[-1][1] is not None:
        version = owner.revision
        lesson = await assess(owner.state, g, moves)
        if not current() or owner.revision != version or not owner.needs_move():
            return True
        if lesson:
            owner.changed(g)
            g.lesson = lesson
            return True
    return False


def _play(g, point):
    if point is None:
        g.pass_move(g.to_play)
    else:
        g.play(g.to_play, point)


async def ai_move(owner: SessionCoordinator) -> None:
    g = owner.game
    if not g:
        return
    task = owner.ai_task

    def current() -> bool:
        # 同一盘悔棋重走也会重新调度，旧任务不能修改新任务的思考状态。
        return owner.game is g and owner.ai_task is task

    g.ai_thinking = True
    owner.state.emit_state()
    try:
        moves = [(m.color, m.point) for m in g.moves]
        if await _pause(owner, g, current, moves):
            return
        point, _ana = await owner.state.engine.pick_move(
            moves,
            g.to_play,
            g.cfg.difficulty,
            size=g.board.size,
            komi=g.cfg.komi,
            style=g.cfg.ai_style,
        )
        if (
            not current()
            or not owner.needs_move()
            or moves != [(m.color, m.point) for m in g.moves]
        ):
            return
        _play(g, point)
        owner.changed(g)
        await owner.state.hints.cancel_stale()
    except (EngineError, IllegalMove) as e:
        if not current():
            return
        if g.status == STATUS_ENDED:
            owner.changed(g)
            await owner.finalize()
        log.exception("AI 行棋失败")
        owner.state.notify({"type": "error", "error": payload_of(e)})
    finally:
        if current():
            g.ai_thinking = False
            owner.state.emit_state()
    # 若点目阶段到来（双停一手），触发自动死活判定
    if current() and g.status == STATUS_SCORING:
        await owner.auto_scoring()


# ── 终局自动点目 ─────────────────────────────────────


async def auto_scoring(owner: SessionCoordinator, expected: GameSession | None = None) -> None:
    g = owner.game
    if not g or (expected is not None and g is not expected) or g.status != STATUS_SCORING:
        return
    revision = owner.revision

    def current() -> bool:
        return owner.game is g and g.status == STATUS_SCORING and owner.revision == revision

    try:
        await owner.state.engine.ensure_started()
        if not current():
            return
        ana = await owner.state.analyze_current(visits=None, territory=True)
        if not current():
            return  # 判定期间玩家已"继续对弈"，不拉回点目
        ana = _required_analysis(ana)
        dead: set[int] = set()
        for p, occ in enumerate(g.board.grid):
            if occ == EMPTY:
                continue
            own = ana.ownership[p]
            if (occ == BLACK and own < -0.25) or (occ == WHITE and own > 0.25):
                dead.add(p)
        g.enter_scoring(dead)
    except EngineError:
        log.exception("自动点目失败")
        if not current():
            return
        g.enter_scoring(set())  # 无引擎时手动点目
    owner.changed(g)
    owner.state.emit_state()
