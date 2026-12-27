"""HTTP 适配器对业务错误的唯一转换。"""

from functools import wraps

from fastapi import HTTPException

from ifgo.errors import OperationError, payload_of


def map_failures(handler):
    @wraps(handler)
    async def mapped(*args, **kwargs):
        try:
            return await handler(*args, **kwargs)
        except OperationError as exc:
            status = {"missing": 404, "conflict": 409, "invalid": 400, "storage": 503}
            raise HTTPException(status[exc.reason], payload_of(exc)) from exc

    return mapped
