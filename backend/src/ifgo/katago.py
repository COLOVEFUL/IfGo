"""引擎包、选择持久化、启动回落和有限重试。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from typing import TYPE_CHECKING, TypeVar

from ifgo import settings
from ifgo.analysis_queue import EngineError, QueueClosed
from ifgo.diagnostics import Diagnostics
from ifgo.downloader import installed, item_size
from ifgo.engine_process import KataGoEngine
from ifgo.engine_protocol import Analysis, from_kata_coords, to_kata_coords

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from ifgo.rules import InitialStones

log = logging.getLogger("ifgo.katago")


__all__ = [
    "Analysis",
    "EngineError",
    "EngineManager",
    "KataGoEngine",
    "from_kata_coords",
    "random",
    "to_kata_coords",
]

T = TypeVar("T")

# ── 引擎包选择持久化（backend/engines/choice.json）──────────────────
# 显式选择始终优先；没写过选择时按磁盘上已装好的包推导。


def _choice_path() -> Path:
    return settings.ENGINES_DIR / "choice.json"


def read_choice() -> str | None:
    """读取用户显式选择的引擎包 id；无文件/损坏/非法值 → None（不回写）。"""
    try:
        data = json.loads(_choice_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    value = data.get("engine") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value in settings.PACKAGES else None


def write_choice(pkg_id: str) -> None:
    """原子写入用户选择（tmp + replace；Windows 下 rename 不覆盖已存在目标）。"""
    path = _choice_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"engine": pkg_id}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def package_installed(pkg: settings.EnginePackage) -> bool:
    """旧 CPU、GPU 包可离线运行，missing 仍提示补齐新版引擎或模型。"""
    return (
        pkg.runtime_exe.is_file()
        and pkg.runtime_model.is_file()
        and (pkg.backend != "tensorrt" or all(installed(i) for i in pkg.items))
    )


def _default_choice() -> str:
    for key in settings.ENGINE_PRIORITY:
        pkg = settings.PACKAGES.get(key)
        if pkg and package_installed(pkg):
            return key
    return "cpu"


class EngineManager:
    """用户选择优先，依次尝试其他已安装的包，回落不改写用户选择。"""

    def __init__(self) -> None:
        self.engine: KataGoEngine | None = None
        self._starting: asyncio.Task | None = None
        self.selected_id: str = read_choice() or _default_choice()
        self.on_change: Callable[[], Awaitable[None]] | None = None
        self._restart_lock = asyncio.Lock()
        self._stopping: asyncio.Event | None = None
        self._closing = asyncio.Event()
        self.diagnostics = Diagnostics()

    def begin_shutdown(self) -> None:
        """同步禁止再次启动，让正在等待模型就绪的进程尽快交回控制权。"""
        self._closing.set()

    def is_current(self, engine: KataGoEngine) -> bool:
        """异步查询返回时，拒绝已关停或被替换的实例。"""
        return (
            self.engine is engine
            and self._stopping is None
            and not self._closing.is_set()
            and engine.ready
        )

    def _check_running(self) -> None:
        if self._closing.is_set():
            raise EngineError(code="engine.exited")

    def _ordered_packages(self) -> list[settings.EnginePackage]:
        """TensorRT 启动失败时优先用 OpenCL 加载相同的 Transformer 权重。"""
        selected = settings.PACKAGES[self.selected_id]
        cands = [selected]
        for key in settings.ENGINE_PRIORITY:
            other = settings.PACKAGES.get(key)
            if other and key != selected.id and package_installed(other):
                cands.append(other)
        return cands

    def _package_view(self, pkg: settings.EnginePackage) -> dict:
        """单包状态视图（缺失项 + 汇总量，供前端渲染包卡片）。"""
        missing: list[dict] = [
            {"id": i, "size_mb": item_size(i)} for i in pkg.items if not installed(i)
        ]
        return {
            "id": pkg.id,
            "backend": pkg.backend,
            "gpu": pkg.backend != "eigen",
            "model": pkg.runtime_model.name,
            "installed": package_installed(pkg),
            "active": bool(
                self.engine
                and self.engine.backend == pkg.backend
                and self.engine.model == pkg.runtime_model
            ),
            "missing": missing,
            "size_mb": sum(m["size_mb"] for m in missing),
        }

    def status(self) -> dict:
        human_installed = installed("human-model")
        return {
            "available": self.engine.ready if self.engine else False,
            "starting": self._starting is not None and self.engine is None,
            "engine": self.engine.describe() if self.engine else None,
            "selected": self.selected_id,
            "default_ai_style": settings.default_ai_style(human_installed=human_installed),
            "packages": [self._package_view(p) for p in settings.PACKAGES.values()],
            "human_sl": {
                "model": settings.HUMAN_MODEL_NAME,
                "installed": human_installed,
                "loaded": bool(self.engine and self.engine.ready and self.engine.human_model),
                "size_mb": item_size("human-model"),
            },
            "difficulties": [
                {
                    "id": rank,
                    "strategy": preset["pick"],
                    "visits": preset["visits"],
                    "cpu_visits": preset["cpu_visits"],
                    "quick": rank in settings.QUICK_RANKS or rank == "max",
                }
                for rank, preset in settings.DIFFICULTY_PRESETS.items()
            ],
        }

    async def ensure_started(self) -> KataGoEngine:
        """启动选中（或兜底）引擎（幂等）。无任何可用引擎时抛 EngineError。"""
        self._check_running()
        while self._stopping is not None:
            await self._stopping.wait()
            self._check_running()
        if self.engine and self.engine.ready:
            return self.engine
        if self._starting:
            return await asyncio.shield(self._starting)
        cands = [
            KataGoEngine(p.runtime_exe, p.runtime_model, p.backend, closing=self._closing)
            for p in self._ordered_packages()
            if package_installed(p)
        ]
        if not cands:
            msg = "未找到可用引擎，请先下载"
            raise EngineError(msg, code="engine.not_installed")

        async def _start() -> KataGoEngine:
            last_err: Exception | None = None
            for cand in cands:
                self._check_running()
                try:
                    cand.diagnostics = self.diagnostics
                    await cand.start()
                    self._check_running()
                    previous = self.engine
                    self.engine = cand
                    if previous is not None and self.on_change:
                        await self.on_change()
                    return cand
                except EngineError as e:  # 选中包失败则回退另一包
                    await cand.stop()
                    self._check_running()
                    last_err = e
                    log.warning("引擎 %s 启动失败: %s", cand.backend, e)
            msg = f"所有引擎启动失败: {last_err}"
            raise EngineError(msg, code="engine.all_failed", params={"detail": str(last_err)})

        self._starting = asyncio.create_task(_start())
        self._starting.add_done_callback(self._start_finished)
        # 请求限时结束/浏览器断开不可取消半启动进程；保留任务直至真正完成。
        return await asyncio.shield(self._starting)

    def _start_finished(self, task: asyncio.Task) -> None:
        if self._starting is task:
            self._starting = None
        if not task.cancelled():
            task.exception()  # 所有等待者已离开时也收取启动异常，避免未检索警告

    async def restart(
        self, *, select_id: str | None = None, failed: KataGoEngine | None = None
    ) -> KataGoEngine:
        """重建引擎（下载补齐文件/实例疑似卡死时）。select/_after/自愈重试共用，串行执行。"""
        async with self._restart_lock:
            self._check_running()
            # 切换引擎会唤醒旧进程的挂起查询。等到锁时新实例已就绪，不能再杀一次。
            if failed is not None and failed is not self.engine:
                return await self.ensure_started()
            if select_id is not None:
                write_choice(select_id)
            self.selected_id = read_choice() or _default_choice()
            if self._starting:
                # 等在途启动收尾，绝不 cancel——cancel 会孤儿化半启动的子进程
                with contextlib.suppress(BaseException):
                    await asyncio.shield(self._starting)
            if self.engine:
                signal = self._stopping = asyncio.Event()
                try:
                    # 等旧进程确实退出后再允许其他窗口发起启动。
                    await self.engine.stop()
                    self.engine = None
                finally:
                    self._stopping = None
                    signal.set()
            try:
                return await self.ensure_started()
            finally:
                if self.on_change and not self._closing.is_set():
                    await self.on_change()

    async def select(self, pkg_id: str) -> KataGoEngine:
        """切换引擎包：持久化选择 → 停旧 → 启新（选中包启动失败回落另一已装包，
        选择不回写撤销——保留用户意图，状态里 selected != active 供前端提示）。"""
        return await self.restart(select_id=pkg_id)

    # ── 带自愈的查询入口：超时/进程退出=实例疑似卡死或被切换重启，重启后重试一次 ──

    async def _retry_on_wedge(self, query: Callable[[KataGoEngine], Awaitable[T]]) -> T:
        for attempt in (1, 2):
            engine = await self.ensure_started()
            try:
                return await query(engine)
            except EngineError as e:
                if (
                    self._closing.is_set()
                    or isinstance(e, QueueClosed)
                    or e.code not in ("engine.analyze_timeout", "engine.exited")
                    or attempt == 2
                ):
                    raise
                log.warning("引擎无响应/已退出，检查当前实例后重试: %s", e)
                await self.restart(failed=engine)
        raise EngineError(msg="unreachable", code="engine.not_ready")

    async def analyze(
        self,
        moves: list[tuple[int, int | None]],
        *,
        to_move: int,
        max_visits: int,
        size: int = 19,
        komi: float = settings.KOMI,
        initial_stones: InitialStones = (),
        timeout: float = 0.0,
    ) -> Analysis:
        return await self._retry_on_wedge(
            lambda engine: engine.analyze(
                moves,
                to_move=to_move,
                max_visits=max_visits,
                size=size,
                komi=komi,
                initial_stones=initial_stones,
                timeout=timeout,
            )
        )

    async def pick_move(
        self,
        moves: list[tuple[int, int | None]],
        to_move: int,
        difficulty: str,
        *,
        size: int = 19,
        komi: float = settings.KOMI,
        style: str = "human",
    ) -> tuple[int | None, Analysis]:
        if (
            style == "human"
            and settings.normalize_difficulty(difficulty) != "max"
            and installed("human-model")
        ):
            engine = await self.ensure_started()
            if not engine.human_model:
                # 文件刚下载完成、完成钩子尚未重启的窗口内也能正确加载。
                await self.restart()
        return await self._retry_on_wedge(
            lambda engine: engine.pick_move(
                moves, to_move, difficulty, size=size, komi=komi, style=style
            )
        )

    async def shutdown(self) -> None:
        self.begin_shutdown()
        async with self._restart_lock:
            # 不取消创建子进程的协程。候选拿到进程句柄后会检查退出信号并回收。
            if self._starting:
                await asyncio.gather(asyncio.shield(self._starting), return_exceptions=True)
            if self.engine:
                await self.engine.stop()
                self.engine = None
