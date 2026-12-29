"""成长档案只存用户确认的版本引用。"""

from typing import Literal

from pydantic import Field

from ifgo.wire.common import Side, Wire


class GrowthEntry(Wire):
    file: str = Field(min_length=1, max_length=1024)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    analysis: str = Field(pattern=r"^[a-f0-9]{64}$")
    side: Side
    opponent: Literal["human", "ai"]
    rank: str = Field(max_length=100)
    mode: Literal["ordinary", "teaching", "assisted"]


class GrowthBook(Wire):
    format: Literal[1]
    revision: str
    entries: list[GrowthEntry]


class GrowthChange(Wire):
    revision: str
    action: Literal["add", "remove", "clear"]
    entries: list[GrowthEntry] = Field(max_length=10000)
