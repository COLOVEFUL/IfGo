"""单实例子进程、查询调度和管道生命期。"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from ifgo import provenance, settings
from ifgo.analysis_queue import EngineError, Scheduler
from ifgo.diagnostics import Diagnostics
from ifgo.engine_policy import choose, pick_move
from ifgo.engine_protocol import Analysis, normalize, to_kata_coords
from ifgo.rules import BLACK

if TYPE_CHECKING:
    from collections.abc import Callable

    from ifgo.rules import InitialStones

log = logging.getLogger("ifgo.katago")


def _engine_path(path: Path) -> str:
    """Windows 原生引擎对补充平面字符转码有误，仅选能核实为同一文件的短名。"""
    name = str(path)
    if sys.platform == "win32" and any(ord(c) > 0xFFFF for c in name):
        alias = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(name, alias, len(alias))
        if 0 < size < len(alias) and path.samefile(alias.value):
            return alias.value
    return name


class KataGoEngine:
    """单进程 analysis 引擎。所有方法线程安全（内部 asyncio 锁）。"""

    def __init__(
        self, exe: Path, model: Path, backend: str, *, closing: asyncio.Event | None = None
    ) -> None:
        self.exe = exe
        self.fingerprint: str | None = None
        self.human_fingerprint: str | None = None
        self.instance_id = uuid.uuid4().hex
        self._closing = closing
        self.model = model
        self.backend = backend
        self.version: str | None = None  # 按运行中进程的输出识别，允许旧版离线启动
        human_path = settings.DOWNLOADED_DIR / settings.HUMAN_MODEL_NAME
        self.human_model = human_path if human_path.exists() else None
        self.proc: asyncio.subprocess.Process | None = None
        self.scheduler = Scheduler()
        self.diagnostics = Diagnostics()
        self._cancelled: dict[str, tuple[float, str]] = {}
        self._pending: dict[str, asyncio.Future[dict]] = {}
        self._progress: dict[str, Callable[[dict], None]] = {}
        self._reader: asyncio.Task | None = None
        self._watcher: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.ready = False
        self.failed_reason: str | None = None
        self._any_response_seen = False
        self._ready_line_seen = False
        self._stderr_tail: list[str] = []
        self.num_threads = 12 if self.is_gpu else 2

    @property
    def is_gpu(self) -> bool:
        return self.backend in {"opencl", "tensorrt"}

    def describe(self) -> dict:
        return {
            "engine_id": self.instance_id,
            "fingerprint": self.fingerprint,
            "exe": str(self.exe),
            "model": self.model.name,
            "backend": self.backend,
            "version": self.version,
            "gpu": self.is_gpu,
            "human_model": self.human_model.name if self.human_model else None,
        }

    async def start(self) -> None:
        """启动并等待就绪。失败抛 EngineError。"""
        async with self._lock:
            if self.ready:
                return
            cfg = self.exe.parent / "analysis_example.cfg"
            options = [
                # 官方 cfg（v1.13+）默认 reportAnalysisWinratesAs=BLACK：winrate/scoreLead/
                # ownership 一律黑方视角。显式钉死，防止未来 cfg 变更悄悄改变视角语义。
                "reportAnalysisWinratesAs=BLACK",
                "logToStderr=true",
                "logToStdout=false",
                "logAllGTPCommunication=false",
                "allowResignation=false",
                # 推荐可持续搜索数万次，留出第二个并行位置给形势判断或整谱复盘。
                "numAnalysisThreads=2",
                f"numSearchThreadsPerAnalysisThread={self.num_threads}",
                f"maxVisits={settings.ENGINE_MAX_VISITS}",
            ]
            # 发行启动器已将工作目录定位到数据根。避免通过原生命令行传递扩展汉字。
            logs = settings.LOGS_DIR
            cwd = Path.cwd()
            if settings.RELEASE.is_file() and logs.is_relative_to(cwd):
                logs = logs.relative_to(cwd)
            overrides = ",".join([f"logDir={Path(_engine_path(logs)).as_posix()}", *options])
            files = await asyncio.to_thread(provenance.engine_files, self.exe, self.model, cfg)
            human = await asyncio.to_thread(provenance.human_id, self.human_model)
            cmd = [
                str(self.exe),
                "analysis",
                "-config",
                _engine_path(cfg),
                "-model",
                _engine_path(self.model),
                "-override-config",
                overrides,
            ]
            if self.human_model:
                cmd.extend(["-human-model", _engine_path(self.human_model)])
            env = None
            if self.backend == "tensorrt":
                env = os.environ.copy()
                paths = [str(path) for path in settings.nvidia_dirs()]
                env["PATH"] = os.pathsep.join([*paths, env.get("PATH", "")])
            log.info("启动引擎: %s", " ".join(cmd))
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    env=env,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    # KataGo 的单行 JSON 响应可达数百 KB（visits 大/PV 长时），
                    # 默认 64KB 行上限会让 readline 抛错杀死读取任务 → 引擎"失聪"
                    limit=2**22,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                )
            except OSError as e:
                msg = f"引擎启动失败: {e}"
                self.failed_reason = msg
                raise EngineError(msg, code="engine.start_failed", params={"detail": str(e)}) from e

            self._reader = asyncio.create_task(self._read_stdout())
            self._watcher = asyncio.create_task(self._read_stderr())

            # 首次 OpenCL 调优和 TensorRT 构建可能耗时数分钟，与分析查询时限无关。
            ready_timeout = 600 if self.is_gpu else 120
            try:
                await asyncio.wait_for(self._wait_ready(), timeout=ready_timeout)
            except TimeoutError:
                await self.stop()
                msg = f"引擎就绪超时（{ready_timeout}s）"
                self.failed_reason = msg
                raise EngineError(
                    msg, code="engine.ready_timeout", params={"seconds": ready_timeout}
                ) from None
            confirmed = await asyncio.to_thread(
                provenance.engine_files, self.exe, self.model, cfg
            )
            checked = await asyncio.to_thread(provenance.human_id, self.human_model)
            self.human_fingerprint = human if human == checked else None
            # 就绪通知后复核文件仍可能耗时，此间进程或读取任务都可能失败。
            if (
                self.proc is None
                or self.proc.returncode is not None
                or self._reader.done()
                or self.scheduler.closed
                or (self._closing and self._closing.is_set())
            ):
                raise EngineError(code="engine.exited")
            if files and files == confirmed:
                self.fingerprint = provenance.analysis_id(
                    files, self.backend, self.version, options
                )
            else:
                self.fingerprint = None
                log.warning("引擎文件无法核实，暂停持久分析复用")
            self.ready = True
            log.info("引擎就绪: %s", self.describe())

    async def _wait_ready(self) -> None:
        """等待就绪：stderr 出现就绪标记，或 stdout 收到任何 JSON。"""
        while self.proc and self.proc.returncode is None:
            if self._closing and self._closing.is_set():
                raise EngineError(code="engine.exited")
            if self._ready_line_seen or self._any_response_seen:
                return
            await asyncio.sleep(0.1)
        if self.proc and self.proc.returncode is not None:
            tail = "\n".join(self._stderr_tail)
            msg = f"引擎进程退出(code={self.proc.returncode}): {tail[-800:]}"
            self.failed_reason = msg
            raise EngineError(
                msg,
                code="engine.exited",
                params={"code": self.proc.returncode, "tail": tail[-800:]},
            )

    _any_response_seen = False
    _ready_line_seen = False

    async def _read_stdout(self) -> None:
        assert self.proc
        assert self.proc.stdout
        try:
            while True:
                line = await self.proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    self._handle_stdout_line(text)
        except Exception:
            # 读取任务死亡 = 引擎从此"失聪"，必须显式记录而非静默退出
            log.exception("引擎 stdout 读取任务异常")
        finally:
            self.ready = False
            self.scheduler.close()
            # 进程结束或读取异常：唤醒所有等待者
            for fut in self._pending.values():
                if not fut.done():
                    msg = "引擎进程已退出"
                    fut.set_exception(EngineError(msg, code="engine.exited"))

    def _handle_stdout_line(self, text: str) -> None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return  # 表头等非 JSON 行
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            return
        self._any_response_seen = True
        fut = self._pending.get(data.get("id"))
        if not fut or fut.done():
            if not data.get("isDuringSearch") and (late := self._cancelled.pop(data["id"], None)):
                self.diagnostics.emit("late", late[1], data["id"], time.monotonic() - late[0])
            return
        if data.get("isDuringSearch"):
            callback = self._progress.get(data.get("id"))
            if callback:
                try:
                    callback(data)
                except (
                    EngineError,
                    TypeError,
                    ValueError,
                    OverflowError,
                    KeyError,
                    IndexError,
                ) as exc:
                    # 仅结束这次查询，保持读管道可为其他请求服务。
                    fut.set_exception(EngineError(str(exc), code="review.invalid_result"))
                    self._terminate(data["id"])
            return
        if "warning" in data and "rootInfo" not in data:
            log.warning("引擎告警: %s", data)
            return  # 告警行可能带查询 id，不能当结果
        fut.set_result(data)

    async def _read_stderr(self) -> None:
        assert self.proc
        assert self.proc.stderr
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if text:
                self._stderr_tail.append(text)
                del self._stderr_tail[:-30]  # 只留末尾 30 行供排错
                if self.version is None:
                    match = re.search(r"\bKataGo (v\d+\.\d+\.\d+)", text)
                    if match:
                        self.version = match[1]
                if "Started, ready to begin handling requests" in text:
                    self._ready_line_seen = True
                log.debug("[katago] %s", text)

    async def stop(self) -> None:
        self.ready = False
        self.scheduler.close()
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(EngineError("引擎进程已退出", code="engine.exited"))
        if self.proc:
            if self.proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    self.proc.kill()
            # 保持读取管道直到子进程退出，避免积压的输出阻塞 wait。
            await self.proc.wait()
        readers = [task for task in (self._reader, self._watcher) if task]
        for task in readers:
            task.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        self.proc = None

    def auto_timeout(self, max_visits: int) -> float:
        """按 visits 与后端估算单次查询超时：GPU 快，CPU(Eigen) 慢。"""
        per_visit = 0.12 if self.is_gpu else 2.5
        return max(60.0, 30.0 + max_visits * per_visit)

    async def analyze(
        self,
        moves: list[tuple[int, int | None]],
        *,
        to_move: int,
        max_visits: int,
        size: int = 19,
        komi: float = settings.KOMI,
        initial_stones: InitialStones = (),
        timeout: float | None = 0.0,
        human_profile: str | None = None,
        root_symmetries: int | None = None,
        include_policy: bool = False,
        max_time: float | None = None,
        priority: int = 0,
        strict_review: bool = False,
        on_update: Callable[[Analysis], None] | None = None,
    ) -> Analysis:
        """分析当前局面。moves 为已落子的历史（不含即将走的一手）。

        timeout<=0 时按 visits/后端自动估算（困难档 800 visits 在 GPU 上
        也可能超过固定 60s）；None 禁用总时限，仅供上层自行监测进展的推荐流使用。
        """
        if not self.ready:
            msg = "引擎未就绪"
            raise EngineError(msg, code="engine.not_ready")
        if timeout is not None and timeout <= 0:
            timeout = self.auto_timeout(max_visits)
        rid = uuid.uuid4().hex[:12]
        payload: dict = {
            "id": rid,
            "priority": priority,
            # 停一手必须以 "pass" 传给引擎：丢掉会破坏黑白轮转，分析出错误局面
            "moves": [
                ["B" if c == BLACK else "W", to_kata_coords(p, size) if p is not None else "pass"]
                for c, p in moves
            ],
            "initialStones": [
                ["B" if c == BLACK else "W", to_kata_coords(p, size)] for c, p in initial_stones
            ],
            "analyzeTurns": [len(moves)],
            # 多搜索线程收尾可能多走 num_threads-1 visits，硬上限预留收尾空间。
            "maxVisits": min(max(1, max_visits), settings.ENGINE_MAX_VISITS - self.num_threads),
            "includeOwnership": True,
            "boardXSize": size,
            "boardYSize": size,
            "rules": provenance.RULES,
            "komi": komi,
            "initialPlayer": "B" if (moves[0][0] if moves else to_move) == BLACK else "W",
        }
        if human_profile or include_policy:
            payload["includePolicy"] = True
        if human_profile:
            overrides: dict[str, str | int | bool] = {
                "humanSLProfile": human_profile,
                "ignorePreRootHistory": False,
            }
            if root_symmetries is not None:
                overrides["rootNumSymmetriesToSample"] = root_symmetries
            payload["overrideSettings"] = overrides
        if max_time is not None:
            payload.setdefault("overrideSettings", {})["maxTime"] = max_time
        if on_update:
            payload["analysisPVLen"] = settings.VARIATION_REPLIES
            payload["reportDuringSearchEvery"] = settings.HINT_REPORT_SECONDS
        kind = (
            "play"
            if priority >= 100
            else "review"
            if priority < 0
            else "hint"
            if on_update
            else "query"
        )
        return await self._scheduled(
            payload,
            to_move,
            size,
            on_update=on_update,
            timeout=timeout,
            kind=kind,
            strict_review=strict_review,
        )

    async def _scheduled(
        self,
        payload: dict,
        to_move: int,
        size: int,
        *,
        on_update: Callable[[Analysis], None] | None,
        timeout: float | None,
        kind: str,
        strict_review: bool,
    ) -> Analysis:
        rid = payload["id"]
        priority = payload["priority"]
        queued = time.monotonic()
        diag = self.diagnostics
        diag.emit("enqueue", kind, rid, backend=self.backend)
        try:
            async with self.scheduler.slot(
                priority, on_update is not None and timeout is None, timeout
            ):
                started = time.monotonic()
                diag.emit("queue", kind, rid, started - queued)
                first = True

                def report(analysis: Analysis):
                    nonlocal first
                    if first and analysis.visits > 0:
                        first = False
                        diag.emit("first", kind, rid, time.monotonic() - started)
                        if diag.enabled and kind == "hint":
                            analysis.trace_id = rid
                    if on_update:
                        on_update(analysis)

                if on_update:
                    self._progress[rid] = lambda data: report(
                        self._normalize(
                            data, to_move, size, expected_turn=payload["analyzeTurns"][0]
                        )
                    )
                result = await self._query(
                    payload, to_move, size, strict_review=strict_review, timeout=timeout, kind=kind
                )
                if first:
                    diag.emit("first", kind, rid, time.monotonic() - started)
                    if diag.enabled and kind == "hint":
                        result.trace_id = rid
                diag.emit("finish", kind, rid, time.monotonic() - started)
                return result
        except asyncio.CancelledError:
            diag.emit("cancel", kind, rid, time.monotonic() - queued)
            raise
        except EngineError as exc:
            outcome = (
                "timeout"
                if "timeout" in exc.code
                else "busy"
                if exc.code == "engine.queue_full"
                else "error"
            )
            diag.emit(outcome, kind, rid, time.monotonic() - queued)
            raise

    async def _query(
        self,
        payload: dict,
        to_move: int,
        size: int,
        *,
        strict_review: bool,
        timeout: float | None,
        kind: str,
    ) -> Analysis:
        rid = payload["id"]
        fut: asyncio.Future[dict] = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            assert self.proc
            assert self.proc.stdin
            self.proc.stdin.write((json.dumps(payload) + "\n").encode())
            await self.proc.stdin.drain()
            data = await asyncio.wait_for(fut, timeout)
        except TimeoutError:
            log.warning("引擎查询超时，耗时上限 %ss", timeout)
            msg = f"分析超时({timeout}s)"
            raise EngineError(
                msg, code="engine.analyze_timeout", params={"timeout": timeout}
            ) from None
        finally:
            # 超时/HTTP 断开也必须终止引擎工作，不能只丢弃 Python future。
            if not fut.done() or fut.cancelled():
                if len(self._cancelled) >= 64:
                    self._cancelled.pop(next(iter(self._cancelled)))
                self._cancelled[rid] = (time.monotonic(), kind)
                self._terminate(rid)
            self._pending.pop(rid, None)
            self._progress.pop(rid, None)

        if "error" in data or data.get("noResults"):
            msg = "引擎无可用分析结果"
            raise EngineError(msg, code="engine.not_ready")
        return self._normalize(
            data,
            to_move,
            size,
            strict_review=strict_review,
            expected_turn=payload["analyzeTurns"][0],
        )

    def _terminate(self, rid: str) -> None:
        if self.proc and getattr(self.proc, "returncode", None) is None and self.proc.stdin:
            payload = {"id": uuid.uuid4().hex, "action": "terminate", "terminateId": rid}
            with contextlib.suppress(OSError, RuntimeError):
                self.proc.stdin.write((json.dumps(payload) + "\n").encode())

    _normalize = staticmethod(normalize)
    _choose = staticmethod(choose)

    async def pick_move(
        self,
        moves: list[tuple[int, int | None]],
        to_move: int,
        difficulty: str,
        **options,
    ) -> tuple[int | None, Analysis]:
        return await pick_move(self, moves, to_move, difficulty, **options)
