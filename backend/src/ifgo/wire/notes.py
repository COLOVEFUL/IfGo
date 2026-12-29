"""棋谱旁注。个人记录与原谱、缓存和活动棋分开保存。"""

from typing import Literal

from pydantic import Field

from ifgo.wire.common import Count, Wire
from ifgo.wire.review import RecordMove


class Branch(Wire):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    n: Count
    text: str = Field(min_length=1, max_length=240)
    moves: list[RecordMove] = Field(min_length=1)


class Notebook(Wire):
    version: str
    marks: list[Count]
    branches: list[Branch]


class MarkRequest(Wire):
    revision: str
    position_id: str
    version: str
    n: int = Field(ge=1, strict=True)
    enabled: bool = Field(strict=True)


class BranchRequest(Wire):
    revision: str
    position_id: str
    text: str = Field(min_length=1, max_length=240)


class EditNote(Wire):
    file: str
    record_version: str
    version: str
    id: str
    action: Literal["edit", "delete"]
    confirm: bool = Field(default=False, strict=True)
    text: str = Field(default="", max_length=240)
