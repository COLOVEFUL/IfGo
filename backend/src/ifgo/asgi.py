"""绑定请求上下文，并对可取消的只读查询监听断连。"""

import asyncio

from starlette.responses import JSONResponse

from ifgo.game_options import clock
from ifgo.local_access import trusted
from ifgo.runtime import active

# 仅这些只读分析请求可随 HTTP 断连中止。写入命令须完成其交接与保存。
_CANCELLABLE = {
    ("GET", "/api/game/hint"),
    ("GET", "/api/game/territory"),
    ("GET", "/api/review/hint"),
    ("POST", "/api/review/practice"),
    ("POST", "/api/review/spar"),
}


async def _monitor(scope, receive, inbox):
    ended = False
    while True:
        message = await receive()
        if not isinstance(message, dict):
            return False
        if message["type"] == "http.disconnect":
            return True
        # ASGI 的最后一块之后不能再有第二份请求体。容忍测试传输重复返回空体。
        if ended or message["type"] != "http.request":
            return False
        ended = not message.get("more_body")
        if scope["method"] == "POST":
            await inbox.put(message)


async def serve_query(app, scope, receive, send):
    """只设一个 ASGI 接收者，同时支持练习 JSON 请求体和逐行推演响应。"""
    inbox: asyncio.Queue[dict] = asyncio.Queue(2)
    complete = False

    async def forward(message):
        nonlocal complete
        if message["type"] == "http.response.body" and not message.get("more_body"):
            complete = True
        await send(message)

    handle = asyncio.create_task(app(scope, inbox.get, forward))
    watcher = asyncio.create_task(_monitor(scope, receive, inbox))
    try:
        done, _ = await asyncio.wait([handle, watcher], return_when=asyncio.FIRST_COMPLETED)
        if handle not in done and watcher.result() and not complete:
            handle.cancel()
        else:
            await handle
    finally:
        for task in (watcher, handle):
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(watcher, handle, return_exceptions=True)


class ApplicationScope:
    def __init__(self, app, resolve):
        self.app = app
        self.resolve = resolve

    async def __call__(self, scope, receive, send):
        ws = scope["type"] == "websocket"
        if (ws or scope.get("method") in {"POST", "PUT", "PATCH", "DELETE"}) and not trusted(scope):
            if ws:
                await send({"type": "websocket.close", "code": 1008})
            else:
                code = (
                    "app.exit_forbidden"
                    if scope["path"] == "/api/app/exit"
                    else "app.origin_forbidden"
                )
                await JSONResponse({"detail": {"code": code, "args": {}}}, status_code=403)(
                    scope, receive, send
                )
            return
        local = self.resolve()
        token = active.set(local)
        tick = clock.set(local.clock)
        try:
            if scope["type"] == "http" and (scope["method"], scope["path"]) in _CANCELLABLE:
                await serve_query(self.app, scope, receive, send)
            else:
                await self.app(scope, receive, send)
        finally:
            clock.reset(tick)
            active.reset(token)
