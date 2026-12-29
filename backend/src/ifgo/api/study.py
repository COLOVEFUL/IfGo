"""本机独立复练。进入题目、查阅答案并发起作答分开。"""

from fastapi import APIRouter

from ifgo.practice import PracticeReq
from ifgo.study import service, store
from ifgo.study.models import (
    AttemptRequest,
    Card,
    Comparison,
    DueSummary,
    Id,
    Manage,
    Question,
    Retry,
    StudyCatalog,
    StudyExport,
    WeeklyLog,
)
from ifgo.transport_errors import map_failures

router = APIRouter(prefix="/api/study")


@router.post("/exercises")
@map_failures
async def collect(req: PracticeReq) -> Card:
    return await service.collect(req)


@router.get("/due")
@map_failures
async def due() -> DueSummary:
    return await service.library().run(store.due_summary, store.now())


@router.get("/cards")
@map_failures
async def cards() -> StudyCatalog:
    return await service.library().run(store.catalog, store.now())


@router.get("/question")
@map_failures
async def question(edition: Id) -> Question:
    return await service.library().run(store.view, edition)


@router.get("/history")
@map_failures
async def history(edition: Id) -> Comparison:
    return await service.library().run(store.answer, edition)


@router.post("/attempts")
@map_failures
async def attempt(req: AttemptRequest) -> Comparison:
    return await service.submit(req)


@router.post("/retry")
@map_failures
async def retry(req: Retry) -> Comparison:
    return await service.submit(req, retry=True)


@router.post("/manage")
@map_failures
async def manage(req: Manage) -> StudyCatalog:
    if req.action == "reanalyze":
        await service.reanalyze(req.edition)
    else:
        await service.library().run(store.manage, req)
    return await cards()


@router.get("/export")
@map_failures
async def export_study() -> StudyExport:
    return await service.library().run(store.dump)


@router.post("/import")
@map_failures
async def import_study(req: StudyExport) -> StudyCatalog:
    await service.library().run(store.restore_export, req)
    return await cards()


@router.get("/week")
@map_failures
async def week() -> WeeklyLog:
    return await service.library().run(store.week, store.now())
