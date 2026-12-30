from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ifgo.review.scale import (
    COLORS,
    MINIMUM,
    PROFILES,
    QUERIES,
    SAMPLES,
    Rank,
    Scope,
    StrengthScale,
)
from ifgo.wire.common import Count, ErrPayload, Ownership, Rate, Side, Wire
from ifgo.wire.game import LineMove


class FileReply(Wire):
    file: str
    record_version: str = Field(min_length=1)


class RecordHeader(FileReply):
    date: str
    black: str
    white: str
    size: int = Field(ge=2, le=19)
    komi: float
    result: str


class RecordItem(RecordHeader):
    cursor: Count | None
    analyzed: bool
    analysis_status: Literal["queued", "running", "paused", "done", "error", "none"]
    moves: Count


class Catalog(Wire):
    anchor_page: Count | None = None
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


class SparReply(Wire):
    record_version: str
    n: Count
    engine_id: str
    moves: list[LineMove]
    ended: bool
    visits: Count


class PracticeReply(Wire):
    move: LineMove
    estimate: Estimate | None


class HumanCandidate(PracticeReply):
    lower_rate: Rate
    higher_rate: Rate


class HumanComparison(Wire):
    reference: Rank
    higher: Rank
    candidate: HumanCandidate | None


class Pick(Wire):
    point: Count | None
    winrate_black: Rate | None
    score_lead_black: float | None


class ReviewPosition(Estimate):
    best_prior: Rate | None = None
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


class PlayConditions(Wire):
    origin: str = ""
    stated_komi: bool
    handicap: Count
    rule: str
    main: str
    overtime: str


class RecordDetail(RecordHeader):
    conditions: PlayConditions | None = None
    analysis_revision: str | None = None
    initial_player: Side
    initial_stones: list[Stone]
    player_color: Side | None
    local_context: Literal["T", "A", "N", "TA"] | None = None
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


class StrengthRequest(Wire):
    file: str = Field(min_length=1)
    record_version: str = Field(min_length=1)
    analysis_revision: str = Field(min_length=1)
    basis: str = Field(min_length=1)
    action: Literal["start", "cancel"]
    scope: Scope = "both"
    job_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def target(self):
        if (self.action == "cancel") != (self.job_id is not None):
            msg = "取消估算必须指定任务，开始估算不带任务编号"
            raise ValueError(msg)
        return self


StrengthValue = Annotated[float, Field(ge=0, le=13, strict=True)]


class StrengthBand(Wire):
    low: StrengthValue
    center: StrengthValue
    high: StrengthValue

    @model_validator(mode="after")
    def ordered(self):
        if not self.low <= self.center <= self.high or self.low == self.high:
            msg = "棋力参考区间无效"
            raise ValueError(msg)
        return self


class StrengthSide(Wire):
    color: Side
    eligible: Count | None
    sampled: Count = Field(le=SAMPLES)
    extra: Count = Field(default=0, le=4)
    status: Literal[
        "ready",
        "pending",
        "estimated",
        "indistinct",
        "too_short",
        "unsupported",
        "ai",
        "unavailable",
    ]
    rating: StrengthBand | None
    reason: ErrPayload | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.status == "too_short" and (self.eligible or 0) >= MINIMUM:
            msg = "达到门槛的棋手不能标为样本不足"
            raise ValueError(msg)
        if (self.extra and self.eligible != MINIMUM) or self.sampled > min(
            self.eligible or 0, SAMPLES
        ):
            msg = "棋力取样数量无效"
            raise ValueError(msg)
        if (self.rating is not None) != (self.status == "estimated") or (
            self.status in {"estimated", "indistinct"}
            and (self.sampled != min(SAMPLES, self.eligible or 0) or self.sampled < MINIMUM)
        ):
            msg = "棋力参考与样本不符"
            raise ValueError(msg)
        return self


class StrengthSnapshot(Wire):
    from_disk: bool = False
    memory_only: bool = False
    file: str
    record_version: str
    analysis_revision: str
    basis: str | None
    model_key: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    job_id: str | None
    seq: Count
    state: Literal["idle", "blocked", "queued", "running", "done", "cancelled", "error"]
    scale: StrengthScale
    completed: Count
    total: Count = Field(le=2 * QUERIES)
    scope: Scope | None
    sides: list[StrengthSide] = Field(min_length=2, max_length=2)
    error: ErrPayload | None
    eta: Count | None = None

    @model_validator(mode="after")
    def consistent(self):
        colors = COLORS[self.scope] if self.scope else ()
        if (
            [s.color for s in self.sides] != [1, 2]
            or self.completed > self.total
            or self.total
            != sum(min(SAMPLES, s.eligible or 0) for s in self.sides if s.color in colors)
            * len(PROFILES)
            or (self.state == "blocked") != (not colors)
            or bool(colors) != bool(self.basis)
            or bool(colors) != bool(self.model_key)
            or bool(self.job_id) != (self.state not in {"idle", "blocked"})
            or (self.state == "done" and self.completed != self.total)
        ):
            msg = "棋力估算状态不一致"
            raise ValueError(msg)
        expected = {
            "done": {"estimated", "indistinct"},
            "running": {"pending"},
            "queued": {"pending"},
        }.get(self.state, {"ready"})
        for side in self.sides:
            targeted = side.color in colors
            if (
                (targeted and side.status not in expected)
                or (not targeted and side.status == "pending")
                or (
                    self.state in {"idle", "blocked"} and side.status in {"estimated", "indistinct"}
                )
                or (side.status in {"ready", "pending"} and (side.eligible or 0) < MINIMUM)
                or (side.status not in {"estimated", "indistinct", "pending"} and side.sampled)
            ):
                msg = "棋力估算范围与棋色不符"
                raise ValueError(msg)
        return self


class StrengthEvent(Wire):
    """仅发布进度。档位结果需要读取核验过的完整快照。"""

    type: Literal["strength_progress"]
    file: str = Field(min_length=1)
    record_version: str = Field(min_length=1)
    analysis_revision: str = Field(min_length=1)
    basis: str = Field(min_length=1)
    job_id: str = Field(min_length=1)
    scope: Scope
    scale: StrengthScale
    state: Literal["queued", "running", "done", "cancelled", "error", "invalidated"]
    seq: Count
    completed: Count
    total: Count = Field(ge=MINIMUM * len(PROFILES), le=2 * QUERIES)
    eta: Count | None


class FoxSide(Wire):
    color: Literal[1, 2]
    status: Literal["ai", "unsupported", "short", "ok"]
    low: str | None = None
    high: str | None = None
    rating: StrengthBand | None = None
    moves: int


class FoxReference(Wire):
    record_version: str
    sides: list[FoxSide]
