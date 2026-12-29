"""本机数据管理仅接受同源命令。"""

import asyncio

from fastapi import APIRouter

from ifgo import runtime
from ifgo.contracts import StorageLocation
from ifgo.storage_usage import CleanRequest, Usage, clear_analysis, inspect_space
from ifgo.transport_errors import map_failures

router = APIRouter(prefix="/api/storage")


@router.post("/location")
async def location() -> StorageLocation:
    """受写请求来源和构建校验保护的只读握手，不遍历文件。"""
    return StorageLocation(records_dir=str(runtime.records_dir().resolve()))


@router.post("/usage")
@map_failures
async def usage() -> Usage:
    return await asyncio.to_thread(inspect_space, runtime.records_dir())


@router.post("/clear")
@map_failures
async def clear(req: CleanRequest) -> Usage:
    return await clear_analysis(runtime.current_state(), runtime.records_dir(), req)
