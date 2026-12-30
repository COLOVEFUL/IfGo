"""棋谱库及保存游标。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import uuid

from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    Response,
)

from ifgo import contracts as wire
from ifgo import runtime, settings
from ifgo.errors import RecordError, err_detail
from ifgo.inputs import (
    CursorReq,
)
from ifgo.library import library_index
from ifgo.record_import import EXTENSIONS, import_text
from ifgo.records import growth, notes
from ifgo.records.filters import matching
from ifgo.records.source import _load_record, _record_key, human_side, published_analysis
from ifgo.review.fox import reference
from ifgo.runtime import current_state
from ifgo.transport_errors import map_failures
from ifgo.wire.notes import BranchRequest, EditNote, MarkRequest, Notebook

router = APIRouter()
log = logging.getLogger(__name__)


@router.get(
    "/api/records",
    response_model=wire.Catalog | list[wire.RecordItem],
    response_model_exclude_unset=True,
)
async def records(
    offset: int = 0,
    limit: int = 30,
    meta: bool = False,
    refresh: bool = False,
    *,
    anchor: str = "",
    player: str = "",
    since: str = "",
    until: str = "",
    size: int = 0,
    winner: str = "",
    analysis: str = "",
) -> dict | list[dict]:
    library = library_index()
    library.start(force=refresh or bool(anchor), verify=refresh)
    if anchor and library.task:
        # 从复盘返回时先核实文件变动，再按此次快照定位。取消读取不取消共享扫描。
        await asyncio.shield(library.task)
    if not library.first.is_set():
        if meta:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(library.first.wait(), 0.07)
        else:
            await library.first.wait()
    jobs = current_state().reviews.active
    start, count = max(0, offset), min(100, max(1, limit))
    # 与筛选快照在同一事件循环轮次捕获扫描进度，避免后续批次的完成状态覆盖本页。
    page = library.page(start, count, jobs)
    rows = library.rows
    filtered = any((player, since, until, size, winner, analysis))
    if filtered:
        states = {(name, job.version): job.status for name, job in jobs.items()}
        rows = await asyncio.to_thread(
            matching,
            library.rows.copy(),
            states,
            player=player,
            since=since,
            until=until,
            size=size,
            winner=winner,
            analysis=analysis,
        )
    if anchor:
        position = next((i for i, r in enumerate(rows) if r["file"] == anchor), None)
        start = (
            (position // count) * count
            if position is not None
            else (start if start < len(rows) else 0)
        )
    if anchor:
        if not filtered:
            page = library.page(start, count, jobs)
        page["anchor_page"] = start // count
    if filtered:
        page.update(total=len(rows), items=rows[start : start + count])
    return page if meta else page["items"]


@router.post("/api/records/cursor", response_model=wire.Ack, response_model_exclude_unset=True)
async def remember_cursor(req: CursorReq) -> dict:
    library = library_index()
    if not library.loaded:
        library.start()
        await library.initialized.wait()
        if not library.loaded:
            raise HTTPException(503, err_detail("record.cursor_failed"))
    if req.file not in library.entries:
        library.start(force=True)
        if library.task:
            await asyncio.shield(library.task)
    saved = library.remember(req.file, req.record_version, req.moves)
    if saved:
        await library.flush()
        if library.view_error:
            raise HTTPException(503, err_detail("record.cursor_failed"))
    return {"ok": saved}


@router.post(
    "/api/records/import",
    response_model=wire.FileReply,
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "原始棋谱，最大 2 MiB",
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("application/octet-stream", "application/x-go-sgf", "text/plain")
            },
        }
    },
    response_model_exclude_unset=True,
)
async def import_record(request: Request, filename: str) -> dict:
    """接收原始文件，不依赖 multipart；校验成功才以 SGF 写入独立棋谱库路径。"""
    extension = filename.lower().rpartition(".")[2]
    if "." not in filename or extension not in EXTENSIONS:
        raise HTTPException(400, err_detail("record.bad_extension"))
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > settings.RECORD_IMPORT_MAX_BYTES:
            raise HTTPException(413, err_detail("record.too_large", {"max_mb": 2}))
        raw.extend(chunk)
    try:
        text = import_text(bytes(raw), extension)
    except RecordError as exc:
        raise HTTPException(400, err_detail(exc.code, exc.params)) from exc
    except (ValueError, LookupError, OverflowError) as exc:
        raise HTTPException(400, err_detail("record.invalid_sgf")) from exc
    folder = runtime.records_dir() / "imported"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uuid.uuid4().hex}.sgf"
    data = text.encode("utf-8")
    target.write_bytes(data)
    current_state().refresh_records()
    return {
        "file": target.relative_to(runtime.records_dir()).as_posix(),
        "record_version": hashlib.sha256(data).hexdigest(),
    }


@router.get(
    "/api/records/{file_path:path}",
    response_model=wire.RecordDetail,
    response_model_exclude_unset=True,
)
@map_failures
async def record_detail(file_path: str) -> dict:
    g, f, version = await asyncio.to_thread(_load_record, file_path)
    file_path = _record_key(f)
    analysis, revision = await asyncio.to_thread(published_analysis, f, g, version)
    return {
        "file": file_path,
        "record_version": version,
        "player_color": human_side(g, file_path),
        "local_context": None
        if file_path.casefold().startswith("imported/")
        else g.local_context or None,
        "conditions": {
            "origin": g.application,
            "stated_komi": g.stated_komi,
            "rule": g.stated_rule,
            "main": g.stated_main,
            "overtime": g.stated_overtime,
            "handicap": g.handicap,
        },
        "analysis_revision": revision,
        "takeover_with_move": True,  # 旧服务会静默忽略 point，前端据此启用点击试下
        "size": g.size,
        "komi": g.komi,
        "black": g.black_name,
        "white": g.white_name,
        "result": g.result,
        "date": g.date,
        "initial_stones": [{"color": c, "point": p} for c, p in g.initial_stones],
        "initial_player": g.initial_player,
        "moves": [{"color": c, "point": p} for c, p in g.moves],
        "analysis": analysis,
    }


@router.get("/api/notebook/marks")
@map_failures
async def marks(position_id: str) -> Notebook:
    return notes.protect(notes.bookmarks, position_id)


@router.post("/api/notebook/marks")
@map_failures
async def mark(req: MarkRequest) -> Notebook:
    return notes.protect(notes.bookmarks, req.position_id, req)


@router.get("/api/notebook/record")
@map_failures
async def record_notes(file: str, record_version: str) -> Notebook:
    return notes.protect(notes.notebook, file, record_version)


@router.post("/api/notebook/branch")
@map_failures
async def branch(req: BranchRequest) -> Notebook:
    return notes.protect(notes.save_line, req)


@router.post("/api/notebook/edit")
@map_failures
async def edit_note(req: EditNote) -> Notebook:
    return notes.protect(notes.edit_line, req)


@router.get("/api/review/quick-strength")
@map_failures
async def quick_strength(file: str, record_version: str) -> wire.FoxReference:
    return await asyncio.to_thread(reference, file, record_version)


@router.get("/api/growth")
@map_failures
async def growth_book(response: Response) -> wire.GrowthBook:
    response.headers["Cache-Control"] = "no-store"
    return await asyncio.to_thread(growth.transact, current_state().growth_lock)


@router.post("/api/growth")
@map_failures
async def change_growth(req: wire.GrowthChange) -> wire.GrowthBook:
    return await asyncio.to_thread(growth.transact, current_state().growth_lock, req)
