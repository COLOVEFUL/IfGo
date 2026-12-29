"""学习库的题面、传输投影与作答记录。"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from ifgo.errors import OperationError
from ifgo.rules import Board, IllegalMove

Id = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Point = Annotated[int, Field(strict=True, ge=0, le=360)]
Side = Annotated[int, Field(strict=True, ge=1, le=2)]
Grade = Literal["preferred", "good", "normal", "slow", "doubtful", "bad"]
Stamp = Annotated[int, Field(strict=True, ge=0, le=253402300799)]
Revision = Annotated[int, Field(ge=0, le=2147483647)]
DAY = 86400


def require(condition, code="study.conflict", *, reason="conflict"):
    if not condition:
        raise OperationError(reason=reason, code=code)


def digest(data) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Evaluation(Strict):
    winrate_black: float = Field(ge=0, le=1)
    score_lead_black: FiniteFloat


class StudyStone(Strict):
    color: Side
    point: Point


class Ply(Strict):
    color: Side
    point: Point | None


class Diagram(Strict):
    size: int = Field(ge=2, le=19)
    komi: FiniteFloat
    initial_player: Side
    initial_stones: list[StudyStone] = Field(max_length=361)
    moves: list[Ply]
    color: Side

    def board(self) -> Board:
        stones = tuple((s.color, s.point) for s in self.initial_stones)
        if len({p for _, p in stones}) != len(stones) or any(p >= self.size**2 for _, p in stones):
            raise ValueError
        board = Board(
            self.size, self.komi, initial_stones=stones, initial_player=self.initial_player
        )
        for move in self.moves:
            board.play(move.color, move.point)
        return board


class Snapshot(Strict):
    schema_version: Literal[1] = 1
    grading_version: Literal[1] = 1
    rules: Literal["chinese"] = "chinese"
    diagram: Diagram
    record_version: Digest
    played: Point | None
    best: Point | None
    before: Evaluation
    top: Evaluation
    after: Evaluation
    model: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\:]+$")
    backend: str = Field(pattern="^(eigen|opencl|tensorrt)$")
    visits: int = Field(ge=1, le=100000)
    fingerprint: Digest
    pick_version: Literal[2] = 2

    def validate_board(self):
        d = self.diagram
        board = d.board()
        first = d.moves[0].color if d.moves else d.color
        if first != d.initial_player:
            raise ValueError
        for p in (self.played, self.best):
            if p is not None and not board.legal(d.color, p):
                raise ValueError

    def identity(self):
        return digest([self.record_version, self.diagram.model_dump(), self.played])


class AttemptRequest(Strict):
    edition: Id
    revision: Revision
    request_id: Id
    action: Literal["play", "pass", "reveal"]
    point: Point | None

    @model_validator(mode="after")
    def valid_action(self):
        if (self.action == "play") != (self.point is not None):
            raise ValueError
        return self


class Attempt(AttemptRequest):
    at: Stamp
    status: Literal["pending", "revealed", "unscored", "interrupted", "scored"]
    estimate: Evaluation | None = None
    grade: Grade | None = None
    loss: float | None = None
    advanced: bool = False
    advanced_at: Stamp | None = None


def verify_move(d: Diagram, req: AttemptRequest):
    if req.action != "reveal":
        try:
            d.board().play(d.color, req.point)
        except IllegalMove as exc:
            raise OperationError(reason="invalid", code=exc.code, params=exc.params) from exc


def grade(s: Snapshot, attempt: Attempt, estimate: Evaluation | None):
    if attempt.action == "reveal":
        attempt.status = "revealed"
        return
    if estimate is None:
        attempt.status = "unscored"
        return
    attempt.status = "scored"
    attempt.estimate = estimate
    if attempt.point == s.best:
        attempt.grade, attempt.loss = "preferred", 0.0
        return
    sign = 1 if s.diagram.color == 1 else -1
    delta = sign * (s.top.winrate_black - estimate.winrate_black) * 100
    loss = max(0.0, sign * (s.top.score_lead_black - estimate.score_lead_black))
    attempt.loss = loss
    limits: list[tuple[float, float, Grade]] = [
        (15, 5, "bad"),
        (8, 2, "doubtful"),
        (3, 1, "slow"),
        (1, 0.5, "normal"),
    ]
    for win, point, label in limits:
        if delta >= win or loss >= point:
            attempt.grade = label
            return
    attempt.grade = "good"


class Card(Strict):
    exercise: Id
    edition: Id
    number: int
    active: bool
    archived: bool
    due: Stamp
    stage: int
    revision: Revision
    n: int
    color: Side
    size: int
    attempts: int
    created: Stamp


class DueSummary(Strict):
    count: int = Field(ge=0)
    now: Stamp
    upcoming: Stamp | None


class StudyCatalog(Strict):
    cards: list[Card]
    now: Stamp


class Question(Strict):
    card: Card
    diagram: Diagram
    grid: list[int]


class Comparison(Strict):
    card: Card
    answer: Snapshot
    history: list[Attempt]


class Manage(Strict):
    edition: Id
    action: Literal["activate", "archive", "restore", "delete", "reanalyze"]
    confirm: bool = False


class Retry(Strict):
    request_id: Id


class StudyExport(Strict):
    format: Literal[1]
    body: str
    checksum: Digest


class WeekEntry(Strict):
    edition: Id
    at: Stamp
    grade: Grade | None
    loss: FiniteFloat | None


class WeeklyLog(Strict):
    now: Stamp
    entries: list[WeekEntry]
