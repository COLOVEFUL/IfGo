"""绑定当前 ASGI 应用，后台任务和 asyncio.to_thread 继承同一上下文。"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING

from ifgo import settings
from ifgo.game_options import clock, now  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from ifgo.application import AppState

active: ContextVar[AppState | None] = ContextVar("ifgo_app", default=None)


fallback: Callable[[], AppState] | None = None


def current_state() -> AppState:
    current = active.get()
    if current is not None:
        return current
    if fallback:
        return fallback()
    msg = "尚未装配应用"
    raise RuntimeError(msg)


def records_dir() -> Path:
    local = active.get()
    return local.records if local and local.records is not None else settings.RECORDS_DIR
