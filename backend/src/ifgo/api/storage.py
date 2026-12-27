"""本机数据管理仅接受同源命令。"""

import asyncio

from fastapi import APIRouter

from ifgo import runtime
from ifgo.storage_usage import CleanRequest, Usage, clear_analysis, inspect_space
from ifgo.transport_errors import map_failures

router = APIRouter(prefix="/api/storage")


@router.post("/usage")
@map_failures
async def usage() -> Usage:
    return await asyncio.to_thread(inspect_space, runtime.records_dir())


@router.post("/clear")
@map_failures
async def clear(req: CleanRequest) -> Usage:
    return await clear_analysis(runtime.current_state(), runtime.records_dir(), req)
