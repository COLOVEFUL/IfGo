from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ifgo.wire.common import Count, ErrPayload, Ownership, Rate, Side, Wire
from ifgo.wire.game import LineMove


class FileReply(Wire):
    file: str


class RecordHeader(FileReply):
    date: str
    black: str
    white: str
    size: int = Field(ge=2, le=19)
    komi: float
    result: str
    record_version: str = Field(min_length=1)


class RecordItem(RecordHeader):
    cursor: Count | None
    analyzed: bool
    analysis_status: Literal["queued", "running", "paused", "done", "error", "none"]
    moves: Count


class Catalog(Wire):
    items: list[RecordItem]
    total: Count
    invalid: Count
    scanned: Count
    found: Count
    revision: Count
    scanning: bool
    error: bool


class Stone(Wire):
    point: Count
    color: Side


class RecordMove(Wire):
    point: Count | None
    color: Side


class Estimate(Wire):
    winrate_black: Rate
    score_lead_black: float


class HintMove(Estimate):
    point: Count
    order: Count
    pv: list[Count | None] = Field(default_factory=list)
    prior: float | None = None


class HintPosition(Estimate):
    to_play: Side
    move_count: Count
    recommend_pass: bool
    pass_winrate_black: Rate | None
    pass_score_lead_black: float | None
    moves: list[HintMove]


class ReviewQuickHint(HintPosition):
    record_version: str = Field(min_length=1)


class HintFrame(HintPosition):
    trace_id: str | None = None
    engine_id: str = Field(min_length=1, pattern=r"\S")
    record_version: str | None = None
    visits: Count
    budget_visits: Count
    ai_visits: Count
    ownership: Ownership
    thinking: bool
    stop_reason: Literal["visits", "idle", "error"] | None
    retained: bool = False

    @model_validator(mode="after")
    def check_final(self):
        if self.thinking != (self.stop_reason is None):
            msg = "推荐流终态与停止原因不符"
            raise ValueError(msg)
        return self


class VariationFrame(Wire):
    record_version: str | None = None
    move_count: Count | None = None
    moves: list[LineMove]
    done: bool


class PracticeReply(Wire):
    move: LineMove
    estimate: Estimate | None


class Pick(Wire):
    point: Count | None
    winrate_black: Rate | None
    score_lead_black: float | None


class ReviewPosition(Estimate):
    n: Count
    best: Pick | None
    ownership: Ownership


class Opening(Wire):
    komi: float
    player: Side
    stones: list[list[int]]


class Prefix(Wire):
    fingerprint: str | None = None
    opening: Opening | None = None
    record_mtime_ns: int | None = None
    record_size: Count | None = None
    file: str
    record_version: str = Field(min_length=1)
    model: str
    backend: str
    visits: Count
    perspective: Literal["black"]
    pick_version: int
    positions: list[ReviewPosition]


class ReviewSnapshot(Wire):
    fingerprint: str | None = None
    job_id: str = Field(min_length=1)
    file: str
    record_version: str = Field(min_length=1)
    status: Literal["queued", "running", "paused", "done", "error"]
    progress: Count
    total: int = Field(ge=1)
    seq: Count
    eta: int | None = None
    visits: int | None = None
    model: str | None = None
    backend: str | None = None
    analysis: Prefix | None = None
    error: ErrPayload | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.progress > self.total or (self.status == "done" and self.progress != self.total):
            msg = "整谱进度越界"
            raise ValueError(msg)
        if self.analysis and (
            self.analysis.fingerprint != self.fingerprint
            or self.analysis.record_version != self.record_version
            or self.analysis.file != self.file
            or len(self.analysis.positions) != self.progress
            or any(p.n != i for i, p in enumerate(self.analysis.positions))
        ):
            msg = "整谱前缀不连续或来源不符"
            raise ValueError(msg)
        return self


class Idle(Wire):
    kind: Literal["idle"]
    status: Literal["paused", "done"]


class JobReply(Wire):
    kind: Literal["job"]
    job: ReviewSnapshot
    already_running: bool = False


ReviewControlReply = Annotated[Idle | JobReply, Field(discriminator="kind")]


class StatusEvent(Wire):
    type: Literal["review_status"]
    job: ReviewSnapshot


class ProgressEvent(Wire):
    type: Literal["review_progress"]
    job: ReviewSnapshot
    position: ReviewPosition


class DoneEvent(Wire):
    type: Literal["review_done"]
    job: ReviewSnapshot


class ErrorEvent(Wire):
    type: Literal["review_error"]
    job: ReviewSnapshot
    error: ErrPayload


ReviewEvent = Annotated[
    StatusEvent | ProgressEvent | DoneEvent | ErrorEvent, Field(discriminator="type")
]
review_event = TypeAdapter(ReviewEvent)


class ReviewAnalysis(Wire):
    fingerprint: str | None = None
    # 旧缓存只保证黑方视角、完整手数与可靠的根估值。禁止借当前模型或预算补全其来源。
    perspective: Literal["black"]
    positions: list[ReviewPosition]
    file: str | None = None
    record_version: str | None = None
    model: str | None = None
    backend: str | None = None
    visits: Count | None = None
    pick_version: Count | None = None
    opening: Opening | None = None
    record_mtime_ns: int | None = None
    record_size: Count | None = None


class RecordDetail(RecordHeader):
    initial_player: Side
    initial_stones: list[Stone]
    player_color: Side | None
    takeover_with_move: bool
    moves: list[RecordMove]
    analysis: ReviewAnalysis | None


class TerritoryData(Estimate):
    engine_id: str = Field(min_length=1, pattern=r"\S")
    move_count: Count
    visits: Count
    ownership: Ownership


def cached_analysis(data: dict) -> dict | None:
    # 上游已检查谱源、局面、黑方视角和连续手数。仅序列化受支持的字段。
    projection = {k: v for k, v in data.items() if k in ReviewAnalysis.model_fields}
    projection["positions"] = [
        {
            "ownership": [],
            "best": None,
            **{k: v for k, v in entry.items() if k in ReviewPosition.model_fields},
        }
        for entry in data["positions"]
    ]
    try:
        return ReviewAnalysis.model_validate(projection, strict=True).model_dump(exclude_unset=True)
    except ValidationError:
        return None
