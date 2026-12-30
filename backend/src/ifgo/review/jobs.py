"""整谱队列。每个文件串行控制，所有文件共享一次低优先级搜索。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from ifgo import settings
from ifgo.contracts import ReviewSnapshot, review_event
from ifgo.errors import OperationError, RecordError, payload_of
from ifgo.katago import Analysis, EngineError
from ifgo.records.source import _load_record, _read_review_analysis, _record_key, _record_path
from ifgo.review_cache import (
    append_position,
    load_prefix,
    review_opening,
    valid_position,
    write_complete,
)
from ifgo.rules import opponent

if TYPE_CHECKING:
    from pathlib import Path

    from ifgo.engine_process import KataGoEngine
    from ifgo.sgf import SgfGame

log = logging.getLogger(__name__)


class ReviewReq(BaseModel):
    file: str
    force: bool = False  # 自动进入复用合格缓存；手动按钮可强制重算
    record_version: str | None = None
    action: Literal["auto", "pause", "resume", "current"] = "auto"


def _review_pick(ana: Analysis) -> dict | None:
    """保留一选自身的胜率和目差。停一手为一选时不能把次选落点存成一选。"""
    if ana.top_is_pass:
        return {
            "point": None,
            "winrate_black": ana.pass_winrate_black,
            "score_lead_black": ana.pass_score_lead_black,
        }
    pick = next((move for move in ana.best_moves if move.get("order") == 0), None)
    if pick is None:
        return None
    return {key: pick[key] for key in ("point", "winrate_black", "score_lead_black")}


def _review_matches(data: dict | None, metadata: dict, game: SgfGame) -> bool:
    if not data or not isinstance(data.get("positions"), list):
        return False
    return (
        all(data.get(k) == v for k, v in metadata.items() if k != "visits")
        and type(data.get("visits")) is int
        and data["visits"] >= metadata["visits"]
        and len(data["positions"]) == len(game.moves) + 1
        and all(valid_position(p, n, game.size**2) for n, p in enumerate(data["positions"]))
    )


def _verify_source(path: Path, version: str) -> None:
    if hashlib.sha256(path.read_bytes()).hexdigest() != version:
        raise RecordError(code="record.stale")


async def _review_write(func, *args):
    # 取消协程不会中断文件线程。完成本次写入才允许后继任务复用相同临时路径。
    write = asyncio.create_task(asyncio.to_thread(func, *args))
    try:
        return await asyncio.shield(write)
    except asyncio.CancelledError:
        await write
        raise


def _check_positions(valid: bool) -> None:
    if not valid:
        raise EngineError(code="review.invalid_result")


@dataclass(slots=True)
class ReviewJob:
    file: str
    version: str
    size: int
    mtime: int
    total: int
    status: Literal["queued", "running", "paused", "done", "error"]
    gate: asyncio.Event
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    task: asyncio.Task = field(init=False, repr=False)
    engine: KataGoEngine | None = None
    analysis: dict | None = None
    fingerprint: str | None = None
    model: str | None = None
    backend: str | None = None
    visits: int | None = None
    eta: int | None = None
    error: dict | None = None
    progress: int = 0
    seq: int = 0

    def bind(self, meta: dict):
        self.model, self.backend = meta["model"], meta["backend"]
        self.visits, self.fingerprint = meta["visits"], meta["fingerprint"]

    def complete(self):
        self.progress, self.status = self.total, "done"
        self.analysis = None


def _metadata(engine, job: ReviewJob, req, game) -> dict:
    fingerprint = getattr(engine, "fingerprint", None)
    if not isinstance(fingerprint, str) or not fingerprint:
        raise EngineError(code="review.invalid_result")
    return {
        "fingerprint": fingerprint,
        "file": req.file,
        "visits": settings.review_visits(is_gpu=engine.is_gpu),
        "perspective": "black",
        "pick_version": 2,
        "model": engine.model.name,
        "backend": engine.backend,
        "record_mtime_ns": job.mtime,
        "record_size": job.size,
        "record_version": job.version,
        "opening": review_opening(game),
    }


class ReviewJobs:
    def __init__(self, host):
        self.host = host
        self.cleaning = False
        self.active: dict[str, ReviewJob] = {}
        self.recent: OrderedDict[str, dict] = OrderedDict()
        self.controls: dict[str, asyncio.Lock] = {}
        self.users: dict[str, int] = {}
        self.queue = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def control(self, key: str):
        lock = self.controls.setdefault(key, asyncio.Lock())
        self.users[key] = self.users.get(key, 0) + 1
        try:
            async with lock:
                yield
        finally:
            self.users[key] -= 1
            if not self.users[key]:
                del self.controls[key], self.users[key]

    @staticmethod
    def snapshot(job: ReviewJob, *, prefix=False):
        data = {
            k: getattr(job, k)
            for k in (
                "file",
                "job_id",
                "fingerprint",
                "seq",
                "status",
                "progress",
                "total",
                "eta",
                "model",
                "visits",
                "backend",
                "error",
            )
            if getattr(job, k) is not None
        }
        data["record_version"] = job.version
        if prefix and job.analysis:
            data["analysis"] = job.analysis
        return ReviewSnapshot.model_validate(data).model_dump(exclude_unset=True)

    async def notify(self, job: ReviewJob, kind="review_status", *, snapshot=False, **extra):
        job.seq += 1
        event = {"type": kind, "job": self.snapshot(job, prefix=snapshot), **extra}
        review_event.validate_python(event)
        await self.host.broadcast(event)

    async def get(self, file: str, record_version: str):
        key = _record_key(_record_path(file))
        async with self.control(key):
            _, _, version = _load_record(key)
            if version != record_version:
                raise OperationError(reason="conflict", code="record.stale")
            live = self.active.get(key)
            snap = self.snapshot(live, prefix=True) if live else self.recent.get(key)
            if snap and snap["record_version"] == version:
                return {"kind": "job", "job": snap}
            return {"kind": "idle", "status": "paused"}

    async def submit(self, req: ReviewReq):
        if self.cleaning:
            raise OperationError(reason="conflict", code="space.busy")
        key = _record_key(_record_path(req.file))
        async with self.control(key):
            return await self._submit_review(req.model_copy(update={"file": key}))

    def _check_review(self, job: ReviewJob, path: Path) -> None:
        if self.active.get(job.file) is not job or self.host.engine.engine is not job.engine:
            raise EngineError(code="engine.exited")
        stat = path.stat()
        if stat.st_mtime_ns != job.mtime or stat.st_size != job.size:
            raise RecordError(code="record.stale")

    async def _advance_review(
        self, job: ReviewJob, game: SgfGame, path: Path, partial: Path, metadata: dict
    ) -> None:
        engine = job.engine
        assert engine is not None
        assert job.analysis is not None
        total = job.total
        times: list[float] = []
        while job.progress < total:
            await job.gate.wait()
            if self.queue.locked():
                job.status = "queued"
                await self.notify(job)
            async with self.queue:
                if not job.gate.is_set():
                    continue
                if job.status == "queued":
                    job.status = "running"
                    await self.notify(job)
                while job.progress < total and job.gate.is_set():
                    self._check_review(job, path)
                    n = job.progress
                    start = time.monotonic()
                    ana = await engine.analyze(
                        list(game.moves[:n]),
                        to_move=opponent(game.moves[n - 1][0]) if n else game.initial_player,
                        max_visits=metadata["visits"],
                        size=game.size,
                        komi=game.komi,
                        initial_stones=game.initial_stones,
                        priority=-100,
                        strict_review=True,
                    )
                    await asyncio.to_thread(_verify_source, path, job.version)
                    self._check_review(job, path)
                    position = {
                        "n": n,
                        "winrate_black": ana.winrate_black,
                        "score_lead_black": ana.score_lead_black,
                        "best": _review_pick(ana),
                        "ownership": ana.ownership,
                    }
                    # 只取手前主网一选的先验。旧整谱、停着与缺少先验的引擎仍可正常评级。
                    if not ana.top_is_pass:
                        prior = next(
                            (m.get("prior") for m in ana.best_moves if m.get("order") == 0), None
                        )
                        if (
                            isinstance(prior, (int, float))
                            and not isinstance(prior, bool)
                            and 0 < prior <= 1
                        ):
                            position["best_prior"] = prior
                    _check_positions(valid_position(position, n, game.size**2))
                    # 先验证未经舍入的原始值，避免越界值和布尔值被取整为合法归属。
                    position["ownership"] = [round(v, 3) for v in ana.ownership]
                    await _review_write(append_position, partial, metadata, position)
                    await asyncio.to_thread(_verify_source, path, job.version)
                    self._check_review(job, path)
                    job.analysis["positions"].append(position)
                    job.progress = n + 1
                    times.append(time.monotonic() - start)
                    if len(times) >= 3:
                        job.eta = round(sum(times[-12:]) / min(12, len(times)) * (total - n - 1))
                    await self.notify(job, "review_progress", position=position)

    async def _run_review(self, job: ReviewJob, req: ReviewReq, game: SgfGame, path: Path) -> None:
        try:
            # 引擎就绪和首报都可能很慢，其他页面要先获知新任务，移除旧作业的断点。
            if job.seq == 0:
                await self.notify(job)
            engine = job.engine = await self.host.engine.ensure_started()
            self._check_review(job, path)
            metadata = _metadata(engine, job, req, game)
            job.bind(metadata)
            partial = path.with_suffix(".analysis.partial.ndjson")
            total = job.total
            cached = (
                None if req.force else await asyncio.to_thread(_read_review_analysis, path, game)
            )
            prefix = (
                []
                if req.force
                else await asyncio.to_thread(load_prefix, partial, metadata, total, game.size)
            )
            if prefix or not _review_matches(cached, metadata, game):
                await self.host.strength.invalidate(req.file)
                data = metadata | {"positions": prefix}
                job.analysis, job.progress = data, len(prefix)
                if prefix:
                    await asyncio.to_thread(_verify_source, path, job.version)
                    self._check_review(job, path)
                    await self.notify(job, snapshot=True)
                await self._advance_review(job, game, path, partial, metadata)
                output = path.with_suffix(".analysis.json")
                _check_positions(_review_matches(data, metadata, game))
                temporary = await _review_write(write_complete, output, data)
                await asyncio.to_thread(_verify_source, path, job.version)
                self._check_review(job, path)
                temporary.replace(output)
                with contextlib.suppress(OSError):
                    partial.unlink(missing_ok=True)
            else:
                # 命中完整缓存亦须重验，真正发布后直接进入终态，不再引入新的切换窗口。
                await asyncio.to_thread(_verify_source, path, job.version)
                self._check_review(job, path)
            job.complete()
            self.host.refresh_records()
            job.analysis = None
            await self.notify(job, "review_done")
        except Exception as exc:
            log.exception("复盘分析失败")
            job.error, job.status = payload_of(exc), "error"
            job.analysis = None
            await self.notify(job, "review_error", error=job.error)
        finally:
            if self.active.get(req.file) is job:
                self.active.pop(req.file)
                if job.status in {"done", "error"}:
                    self.recent[req.file] = self.snapshot(job)
                    if len(self.recent) > 32:
                        self.recent.popitem(last=False)
            job.engine = None
            job.analysis = None

    def _replace(self, job: ReviewJob, req, version):
        return job.version != version or (
            job.status == "paused"
            and (
                req.force
                or (
                    req.action == "resume"
                    and job.engine is not None
                    and job.engine is not self.host.engine.engine
                )
            )
        )

    async def _submit_review(self, req: ReviewReq) -> dict:
        sgf, path, version = _load_record(req.file)
        if req.record_version is not None and req.record_version != version:
            raise OperationError(reason="conflict", code="record.stale")
        job = self.active.get(req.file)
        pause = req.action in {"pause", "current"}
        if job and job.status not in {"done", "error"} and not job.task.done():
            if self._replace(job, req, version):
                job.task.cancel()
                await asyncio.gather(job.task, return_exceptions=True)
                if self.active.get(req.file) is job:
                    del self.active[req.file]
                # 取消期间文件可能再次被外部替换，不能把旧请求套到新内容。
                sgf, path, version = _load_record(req.file)
                if req.record_version is not None and req.record_version != version:
                    raise OperationError(reason="conflict", code="record.stale")
            else:
                if pause:
                    job.gate.clear()
                    job.status = "paused"
                elif req.action == "resume" and job.status == "paused":
                    job.status = "queued" if self.queue.locked() else "running"
                    job.gate.set()
                if req.action != "auto":
                    await self.notify(job)
                return {
                    "kind": "job",
                    "already_running": True,
                    "job": self.snapshot(job, prefix=True),
                }
        return await self._start_unless_paused(req, sgf, path, version, pause)

    async def _start_unless_paused(self, req, sgf, path, version, pause):
        if pause:
            return {"kind": "idle", "status": "paused"}
        if req.force:
            await self.host.strength.invalidate(req.file)
        self.recent.pop(req.file, None)
        stat = path.stat()
        gate = asyncio.Event()
        gate.set()
        job = ReviewJob(
            file=req.file,
            total=len(sgf.moves) + 1,
            gate=gate,
            version=version,
            status="queued" if self.queue.locked() else "running",
            mtime=stat.st_mtime_ns,
            size=stat.st_size,
        )
        self.active[req.file] = job
        job.task = asyncio.create_task(self._run_review(job, req, sgf, path))
        return {"kind": "job", "job": self.snapshot(job)}
