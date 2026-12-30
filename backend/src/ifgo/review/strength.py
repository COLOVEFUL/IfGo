"""棋力估算只读已发布的原谱。每份服务一次只排一个后台查询。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass
from statistics import fmean
from typing import TYPE_CHECKING

from ifgo.analysis_queue import EngineError
from ifgo.errors import IfGoError, OperationError, err_detail, payload_of
from ifgo.provenance import human_id
from ifgo.records.source import (
    _load_record,
    _read_record,
    _record_key,
    _record_path,
    published_analysis,
)
from ifgo.review import strength_cache
from ifgo.review.profile import estimate, log_probability, schedule, selections
from ifgo.review.profile_fit import INTERCEPT, RADIUS, WEIGHTS
from ifgo.review.scale import (
    COLORS,
    MINIMUM,
    PROFILES,
    SAMPLES,
    SCALE,
    SMALL_GROUPS,
    STANDARD_GROUPS,
    SYMMETRIES,
    TAIL_PERCENT,
    TIE,
    scope_for,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ifgo.review.profile import Selection
    from ifgo.sgf import SgfGame
    from ifgo.wire.review import StrengthRequest


def conflict(code="strength.stale"):
    return OperationError(reason="conflict", code=code)


@dataclass(frozen=True, slots=True)
class Source:
    file: str
    path: Path
    version: str
    revision: str
    game: SgfGame
    picks: tuple[Selection, ...]
    fingerprint: str

    def verify(self):
        _, path, version = _read_record(self.file)
        if path != self.path or version != self.version:
            msg = "record.stale"
            raise conflict(msg)
        try:
            raw = path.with_suffix(".analysis.json").read_bytes()
        except OSError as exc:
            raise conflict() from exc
        if hashlib.sha256(raw).hexdigest() != self.revision:
            raise conflict()


def source_for(file: str, version: str, revision: str) -> Source:
    game, path, digest = _load_record(file)
    if version != digest:
        msg = "record.stale"
        raise conflict(msg)
    data, current = published_analysis(path, game, version)
    if not data or not current or revision != current:
        raise conflict()
    key = _record_key(path)
    return Source(
        key, path, version, revision, game, selections(game, key, data), data["fingerprint"]
    )


def engine_error(engine) -> str | None:
    if not engine or not engine.ready or not engine.fingerprint:
        return "engine.not_ready"
    if not engine.human_model:
        return "engine.human_model_required"
    if not engine.human_fingerprint or human_id(engine.human_model) != engine.human_fingerprint:
        return "strength.weights"
    return None


def initial(source: Source, engine) -> dict:
    sides = []
    total = 0
    available = any(p.numbers for p in source.picks)
    error = engine_error(engine) if available else None
    for pick in source.picks:
        status = pick.status
        reason = None
        if pick.numbers and error:
            status = "unavailable"
            reason = err_detail(error)
        elif pick.numbers:
            total += len(pick.numbers) * len(PROFILES)
        else:
            reason = err_detail(f"strength.{status}", {"n": pick.eligible})
        sides.append(
            {
                "color": pick.color,
                "eligible": pick.eligible,
                "extra": pick.extra,
                "status": status,
                "reason": reason,
                "sampled": 0,
                "rating": None,
            }
        )
    basis = model_key = None
    if total:
        # 跨棋谱只比较同一引擎、人类权重、校准系数和标尺。单谱另核对完整依据。
        model_key = hashlib.sha256(
            json.dumps(
                [
                    SCALE,
                    PROFILES,
                    INTERCEPT,
                    WEIGHTS,
                    RADIUS,
                    engine.fingerprint,
                    engine.human_fingerprint,
                ]
            ).encode()
        ).hexdigest()
        game = source.game
        inputs = [
            model_key,
            (MINIMUM, SAMPLES, SMALL_GROUPS, STANDARD_GROUPS, SYMMETRIES, TIE, TAIL_PERCENT),
            source.file,
            source.version,
            source.revision,
            source.fingerprint,
            game.size,
            game.komi,
            game.initial_player,
            game.initial_stones,
            engine.fingerprint,
            engine.human_fingerprint,
            [p.numbers for p in source.picks],
        ]
        basis = hashlib.sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()
    return {
        "file": source.file,
        "record_version": source.version,
        "analysis_revision": source.revision,
        "basis": basis,
        "scale": SCALE,
        "model_key": model_key,
        "state": "idle" if total else "blocked",
        "seq": 0,
        "completed": 0,
        "total": total,
        "scope": scope_for(tuple(p.color for p in source.picks if p.numbers and not error)),
        "sides": sides,
        "error": None,
        "job_id": None,
        "eta": None,
    }


def model_stamp(engine):
    # 短查询间先检查低成本的本机文件身份。读快照、启动及发布前仍核对实际权重内容。
    path = engine.human_model
    if path is None:
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    return (
        engine.fingerprint,
        engine.human_fingerprint,
        stat.st_dev,
        stat.st_ino,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
    )


@dataclass(slots=True)
class Job:
    snapshot: dict
    model: tuple
    task: asyncio.Task | None = None

    def update(self, **kwargs):
        # 每次发布新快照，已返回给 HTTP 的对象不随下一次查询而变。
        self.snapshot = {**self.snapshot, "seq": self.snapshot["seq"] + 1, **kwargs}

    def finish(self, state, results=None, error=None):
        sides = []
        for side in self.snapshot["sides"]:
            if side["status"] == "pending":
                status, rating = "ready", None
                if results:
                    rating = results[side["color"]]
                    status = "estimated" if rating else "indistinct"
                sides.append(
                    {
                        **side,
                        "status": status,
                        "rating": rating,
                        "sampled": min(SAMPLES, side["eligible"]) if results else 0,
                    }
                )
            else:
                sides.append(side)
        self.update(state=state, sides=sides, error=error, eta=None)


def progress_event(snap: dict, *, invalidated=False) -> dict:
    fields = (
        "file",
        "record_version",
        "analysis_revision",
        "basis",
        "job_id",
        "scope",
        "scale",
        "state",
        "seq",
        "completed",
        "total",
        "eta",
    )
    frame = {key: snap[key] for key in fields}
    if invalidated:
        frame.update(state="invalidated", seq=snap["seq"] + 1)
    return {"type": "strength_progress", **frame}


class StrengthJobs:
    def __init__(self, host):
        self.host = host
        self.lock = asyncio.Lock()
        self.active: Job | None = None
        self.recent: OrderedDict[str, dict] = OrderedDict()
        self.closed = False

    def _cache(self, snap):
        self.recent[snap["file"]] = snap
        self.recent.move_to_end(snap["file"])
        if len(self.recent) > 16:
            _, expired = self.recent.popitem(last=False)
            self.host.notify(progress_event(expired, invalidated=True))

    def _remember(self, job):
        if self.active is not job:
            return
        snap = job.snapshot
        self.active = None
        self._cache(snap)

    async def _cancel(self, job):
        job.finish("cancelled")
        self._remember(job)
        if job.task:
            job.task.cancel()
            await asyncio.gather(job.task, return_exceptions=True)
        await self.host.broadcast(progress_event(job.snapshot))

    async def invalidate(self, file: str | None = None):
        async with self.lock:
            if self.active and (file is None or self.active.snapshot["file"] == file):
                await self._cancel(self.active)
            if not self.closed:
                for key, snap in self.recent.items():
                    if file is None or key == file:
                        await self.host.broadcast(progress_event(snap, invalidated=True))
            if file is None:
                self.recent.clear()
            else:
                self.recent.pop(file, None)
                try:
                    path = _record_path(file)
                except IfGoError:
                    return
                await asyncio.to_thread(strength_cache.discard, path)

    async def shutdown(self):
        self.closed = True
        await self.invalidate()

    def _check_review(self, file):
        reviews = self.host.reviews
        live = reviews.active.get(file)
        if (
            self.closed
            or reviews.cleaning
            or (live and live.status != "done")
            or (not live and reviews.recent.get(file, {}).get("status") == "error")
        ):
            raise conflict()

    async def read(self, file: str, version: str, revision: str):
        return await self._request(file, version, revision, None)

    async def control(self, req: StrengthRequest):
        return await self._request(req.file, req.record_version, req.analysis_revision, req)

    async def _request(self, file, version, revision, req):
        key = _record_key(_record_path(file))
        async with self.host.reviews.control(key), self.lock:
            self._check_review(key)
            source = await asyncio.to_thread(source_for, key, version, revision)
            engine = self.host.engine.engine
            stamp = model_stamp(engine) if engine else None
            base = await asyncio.to_thread(initial, source, engine)
            saved = (
                await asyncio.to_thread(strength_cache.restore, source.path, base)
                if key not in self.recent
                else None
            )
            await asyncio.to_thread(source.verify)
            self._check_review(key)
            if self.host.engine.engine is not engine:
                raise conflict()
            current = self.active
            live = current if current and current.snapshot["file"] == key else None
            snap = live.snapshot if live else self.recent.get(key)
            if not snap and saved:
                snap = saved
                self._cache(saved)
            if snap and snap["basis"] != base["basis"]:
                strength_cache.discard(source.path)
                cancelled = await self._drop_outdated(key, snap, live)
                if req and req.action == "cancel":
                    return await self._cancel_target(req, None, cancelled)
                snap = None
            elif req and req.action == "cancel":
                return await self._cancel_target(req, live, snap)
            if req is None:
                if snap and not live:
                    self.recent.move_to_end(key)
                return snap or base
            return self._start(req, base, snap, source, engine, stamp=stamp)

    async def _drop_outdated(self, key, snap, live):
        # 提前核对到模型变化就释放槽位。仅无档位的取消回执可按原任务号重复取得。
        if live:
            await self._cancel(live)
            snap = live.snapshot
        if snap["state"] == "cancelled" and not any(
            s["status"] in {"estimated", "indistinct"} for s in snap["sides"]
        ):
            return snap
        self.recent.pop(key, None)
        await self.host.broadcast(progress_event(snap, invalidated=True))
        return None

    async def _cancel_target(self, req, live, snap):
        if (
            not snap
            or req.job_id != snap["job_id"]
            or req.scope != snap["scope"]
            or req.basis != snap["basis"]
            or req.record_version != snap["record_version"]
            or req.analysis_revision != snap["analysis_revision"]
        ):
            raise conflict()
        if live:
            await self._cancel(live)
            return live.snapshot
        if snap["state"] != "cancelled":
            raise conflict()
        return snap

    def _start(self, req, base, snap, source, engine, *, stamp):
        if not base["basis"]:
            for side in base["sides"]:
                if side["status"] == "unavailable":
                    raise OperationError(reason="storage", code=side["reason"]["code"])
            msg = "strength.ineligible"
            raise conflict(msg)
        if req.basis != base["basis"] or stamp is None or stamp != model_stamp(engine):
            raise conflict()
        allowed = {s["color"] for s in base["sides"] if s["status"] == "ready"}
        requested = allowed.intersection(COLORS[req.scope])
        if not requested:
            msg = "strength.ineligible"
            raise conflict(msg)

        # 只有独立任务的完整终态可以跨任务沿用，失败的半行策略不作缓存。
        prior = {
            s["color"]: s
            for s in (snap["sides"] if snap else ())
            if s["status"] in {"estimated", "indistinct"}
        }
        missing = tuple(sorted(requested.difference(prior)))
        if not missing:
            return snap
        if (
            snap
            and snap["state"] in ("queued", "running")
            and set(missing).issubset(COLORS[snap["scope"]])
        ):
            return snap
        if self.active:
            msg = "strength.busy"
            raise conflict(msg)

        self.recent.pop(source.file, None)
        sides = [
            dict(s, status="pending") if s["color"] in missing else prior.get(s["color"], s)
            for s in base["sides"]
        ]
        job = Job(
            dict(
                base,
                state="queued",
                job_id=uuid.uuid4().hex,
                seq=1,
                sides=sides,
                scope=scope_for(missing),
                total=sum(len(p.numbers) for p in source.picks if p.color in missing)
                * len(PROFILES),
            ),
            stamp,
        )
        self.active = job
        job.task = asyncio.create_task(self._run(job, source, engine))
        return job.snapshot

    def _guard(self, job, engine):
        if (
            self.active is not job
            or self.closed
            or self.host.engine.engine is not engine
            or not engine.ready
        ):
            raise conflict()

        if model_stamp(engine) != job.model:
            raise EngineError(code="strength.weights")

    async def _check_final(self, job, source, engine):
        final = await asyncio.to_thread(initial, source, engine)
        await asyncio.to_thread(source.verify)
        self._guard(job, engine)
        if final["basis"] != job.snapshot["basis"]:
            raise conflict()

    async def _run(self, job, source, engine):
        try:
            await self.host.broadcast(progress_event(job.snapshot))
            results = await self._measure(job, source, engine)
            await self._check_final(job, source, engine)
            job.finish("done", results)
            if not strength_cache.publish(source.path, job.snapshot):
                job.snapshot["memory_only"] = True
        except IfGoError as exc:
            if self.active is job:
                job.finish("error", error=payload_of(exc))
        except Exception:  # noqa: BLE001 任务边界不在快照中暴露底层异常文本
            if self.active is job:
                job.finish("error", error=err_detail("review.invalid_result"))
        finally:
            if self.active is job:
                self._remember(job)
                await self.host.broadcast(progress_event(job.snapshot))

    async def _measure(self, job, source, engine):
        samples: dict[int, list[tuple[float, ...]]] = {}
        times: deque[float] = deque(maxlen=30)
        start = time.monotonic()
        colors = COLORS[job.snapshot["scope"]]
        picks = tuple(p for p in source.picks if p.color in colors)
        last_sent = start
        for color, n in schedule(picks):
            row = []
            for rank in PROFILES:
                self._guard(job, engine)
                begin = time.monotonic()
                row.append(await query(engine, source.game, n, rank))
                self._guard(job, engine)
                now = time.monotonic()
                times.append(now - begin)
                done = job.snapshot["completed"] + 1
                eta = None
                if done >= 30 and now - start >= 3:
                    eta = round((job.snapshot["total"] - done) * fmean(times))
                sides = job.snapshot["sides"]
                if len(row) == len(PROFILES):
                    sides = [
                        dict(s, sampled=s["sampled"] + 1) if s["color"] == color else s
                        for s in sides
                    ]
                # 完整快照保留实时计数。序号只在发出通知时增加，限频不会制造丢帧。
                job.snapshot = dict(
                    job.snapshot, state="running", completed=done, eta=eta, sides=sides
                )
                if now - last_sent >= 1:
                    last_sent = now
                    job.update()
                    await self.host.broadcast(progress_event(job.snapshot))
            samples.setdefault(color, []).append(tuple(row))
            await asyncio.to_thread(source.verify)
        return {color: estimate(rows) for color, rows in samples.items()}


async def query(engine, game, n, rank):
    color, point = game.moves[n - 1]
    result = await engine.analyze(
        game.moves[: n - 1],
        to_move=color,
        initial_stones=game.initial_stones,
        size=game.size,
        komi=game.komi,
        max_visits=1,
        human_profile=f"rank_{rank}",
        root_symmetries=SYMMETRIES,
        priority=-100,
        strict_review=True,
    )
    if result.to_move != color or point is None:
        raise EngineError(code="review.invalid_result")
    return log_probability(result.human_policy, point)
