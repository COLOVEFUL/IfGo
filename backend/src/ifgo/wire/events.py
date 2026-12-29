from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter

from ifgo.wire.common import ErrPayload, Failure, Wire
from ifgo.wire.engine import EngineStatus
from ifgo.wire.game import ClocksEvent, SessionView, StateEvent
from ifgo.wire.review import (
    DoneEvent,
    ErrorEvent,
    HintFrame,
    ProgressEvent,
    StatusEvent,
    StrengthEvent,
    VariationFrame,
)


class StateReply(SessionView):
    board_sizes: list[int]
    engine: EngineStatus
    downloading: bool


class ExitEvent(Wire):
    type: Literal["exiting"]


class SavedEvent(Wire):
    type: Literal["saved"]
    path: str


class FaultEvent(Failure):
    type: Literal["error"]


class EngineEvent(Wire):
    type: Literal["engine", "engine_restarted"]
    engine: EngineStatus


class DownloadEvent(Wire):
    type: Literal["download"]
    id: str = Field(min_length=1)
    phase: Literal["downloading", "extracting", "done", "error"]
    pct: float | None = None
    got_mb: float | None = None
    total_mb: float | None = None
    speed_kbps: float | None = None
    error: ErrPayload | None = None


class Pong(Wire):
    type: Literal["pong"]
    t: float


WsEvent = Annotated[
    StateEvent
    | ClocksEvent
    | StatusEvent
    | StrengthEvent
    | ProgressEvent
    | DoneEvent
    | ErrorEvent
    | ExitEvent
    | SavedEvent
    | FaultEvent
    | EngineEvent
    | DownloadEvent
    | Pong,
    Field(discriminator="type"),
]
ws_event = TypeAdapter(WsEvent)
hint_line = TypeAdapter(HintFrame | Failure)
variation_line = TypeAdapter(VariationFrame | Failure)

NDJSON: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/x-ndjson": {"schema": {"type": "string"}}}}
}
