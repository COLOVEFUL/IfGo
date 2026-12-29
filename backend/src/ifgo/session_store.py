"""对局写入策略。调用者持有写权限，存盘和交接之间不让出执行权。"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from ifgo import runtime
from ifgo.errors import err_detail
from ifgo.game import (
    STATUS_ENDED,
    STATUS_PLAYING,
    GameSession,
)
from ifgo.records.notes import bind_marks

if TYPE_CHECKING:
    from ifgo.recovery import Checkpoint

log = logging.getLogger(__name__)


if TYPE_CHECKING:
    from ifgo.sessions import SessionCoordinator


class SessionError(Exception):
    def __init__(self, status: int, detail: dict):
        super().__init__(detail.get("code"))
        self.status = status
        self.detail = detail


async def finalize(owner: SessionCoordinator, writer) -> None:
    """先固化终局，再存谱和清理。重启时可以没有活动会话。"""
    g = owner.game
    store = owner.state.recovery
    if store.pending is None and (
        not g or g.status != STATUS_ENDED or g.cfg.takeover or owner.state.saved_id == g.id
    ):
        return
    try:
        pending = store.prepare_result(g, runtime.records_dir())
        bind_marks(runtime.records_dir(), pending.game_id, pending.record)
        path = (owner.state.record_writer or writer)(pending.record, runtime.records_dir())
        if owner.state.saved_id != pending.game_id:
            owner.state.saved_id = pending.game_id
            owner.state.saved_file = path.relative_to(runtime.records_dir()).as_posix()
            owner.state.notify(
                {"type": "saved", "path": str(Path("records") / owner.state.saved_file)}
            )
            log.info("棋谱已保存: %s", path)
        store.complete_result()
        # 跨重启补存时没有活动棋对象，只使用已提交的待存文件和版本。
        owner.state.saved_record = {
            "file": path.relative_to(runtime.records_dir()).as_posix(),
            "record_version": hashlib.sha256(pending.record.content.encode()).hexdigest(),
        }
        owner.state.refresh_records()
    except (OSError, ValueError):
        log.exception("终局存谱或清理恢复记录失败")
        store.error = "recovery.save_failed"


def save(owner: SessionCoordinator, g: GameSession, *, required: bool = False) -> Checkpoint | None:
    try:
        return owner.state.recovery.write(g)
    except (OSError, ValueError) as exc:
        log.exception("保存未完棋局失败")
        if required:
            raise SessionError(503, err_detail("recovery.save_failed")) from exc
        owner.state.recovery.error = "recovery.save_failed"
        return None


def save_trial(
    owner: SessionCoordinator,
    game: GameSession,
    previous: GameSession | None = None,
    *,
    required: bool = False,
) -> None:
    try:
        owner.state.trials.save(game, previous)
    except (OSError, ValueError) as exc:
        log.exception("保存试下失败")
        if required:
            raise SessionError(503, err_detail("trial.save_failed")) from exc
        owner.state.trials.error = "trial.save_failed"


def periodic_save(owner: SessionCoordinator, g: GameSession, now: float) -> None:
    """走时期间记录余时，不使正在等待用户选择的确认失效。"""
    clock = g.clocks[g.to_play]
    if (
        owner.game is g
        and g.status == STATUS_PLAYING
        and not g.cfg.takeover
        and not clock.unlimited
        and now - owner.state.recovery.last_write >= (1 if clock.in_byo else 10)
    ):
        owner.save(g)
