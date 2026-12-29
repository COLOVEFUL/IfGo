from typing import Literal

from pydantic import Field

from ifgo.wire.common import Count, Side, Wire


class Names(Wire):
    black: str
    white: str


class PausedGame(Wire):
    id: str = Field(min_length=1)
    saved_at: str
    size: int
    move_count: Count
    status: Literal["playing", "scoring"]
    mode: Literal["pvp", "ai"]
    names: Names
    to_play: Side


class TrialSummary(Wire):
    id: str = Field(min_length=1)
    file: str
    source_move: Count
    size: int
    names: Names
    move_count: Count
    last_move: Count | None
    status: Literal["playing", "scoring", "ended"]


class SavedRecord(Wire):
    file: str
    record_version: str


class SessionInfo(Wire):
    saved_record: SavedRecord | None = None
    revision: str = Field(min_length=1)
    paused: PausedGame | None
    recovered: bool
    finishing: bool
    error: str | None
    trials: list[TrialSummary]
    trial_error: str | None


class LineMove(Wire):
    color: Side
    point: Count | None
    captured: list[Count]


class MoveInfo(LineMove):
    n: Count
    clock_left: float


class ClockView(Wire):
    main: float
    byo_periods: int
    byo_left: float
    in_byo: bool
    unlimited: bool
    display: float


class Timing(Wire):
    main: int
    byo: int
    periods: int


class Captures(Wire):
    black: int
    white: int


class Source(Wire):
    file: str
    moves: Count
    version: str | None


class ScorePreview(Wire):
    black_area: float
    white_area: float
    winner: int
    margin: float
    ownership: list[int]


class Result(Wire):
    winner: int | None
    reason: str
    margin: float
    sgf_result: str


class Lesson(Wire):
    played: int
    best: int | None = None
    loss: float | None = None
    win_loss: float | None = None
    model: str | None = None
    visits: int | None = None


class GameState(Wire):
    teaching: bool = False
    assisted: bool = False
    lesson: Lesson | None = None
    position_id: str = Field(min_length=1)
    id: str = Field(min_length=1)
    mode: Literal["pvp", "ai"]
    difficulty: str
    ai_style: Literal["rank", "human"]
    human_color: int
    ai_color: Side | None
    komi: float
    takeover: bool
    review_source: Source | None
    time: Timing
    names: Names
    status: Literal["playing", "scoring", "ended"]
    to_play: Side
    board: list[int]
    size: int
    moves: list[MoveInfo]
    captures: Captures
    last_move: Count | None
    clocks: dict[str, ClockView]
    result: Result | None
    dead_stones: list[int]
    score_preview: ScorePreview | None
    ai_thinking: bool
    saved_file: str | None


class StateStamp(Wire):
    instance_id: str = Field(min_length=1)
    state_seq: Count


class ClocksEvent(StateStamp):
    type: Literal["clocks"]
    revision: str = Field(min_length=1)
    clocks: dict[str, ClockView]
    to_play: Side
    status: Literal["playing", "scoring", "ended"]


class SessionView(StateStamp):
    game: GameState | None
    session: SessionInfo


class GameReply(GameState, StateStamp):
    session: SessionInfo


class Ack(Wire):
    ok: bool


class UndoReply(Ack):
    undid: Count


class ScoreReply(Ack):
    score_preview: ScorePreview | None


class ResultReply(Ack):
    result: Result


class StateEvent(SessionView):
    type: Literal["state"]
