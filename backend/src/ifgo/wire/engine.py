from typing import Literal

from pydantic import Field

from ifgo.wire.common import Backend, Count, PackageId, Wire


class EngineDescription(Wire):
    fingerprint: str | None = None
    engine_id: str = Field(min_length=1, pattern=r"\S")
    exe: str
    model: str
    backend: Backend
    version: str | None
    gpu: bool
    human_model: str | None


class DownloadItem(Wire):
    id: str = Field(min_length=1)
    size_mb: float


class EnginePackageInfo(Wire):
    id: PackageId
    backend: Backend
    gpu: bool
    model: str
    installed: bool
    active: bool
    missing: list[DownloadItem]
    size_mb: float


class HumanModel(Wire):
    model: str
    installed: bool
    loaded: bool
    size_mb: float


class Difficulty(Wire):
    id: str = Field(min_length=1)
    strategy: Literal["human", "best"]
    visits: Count
    cpu_visits: Count
    quick: bool


class EngineStatus(Wire):
    available: bool
    starting: bool
    default_ai_style: Literal["rank", "human"]
    engine: EngineDescription | None
    human_sl: HumanModel
    difficulties: list[Difficulty]
    selected: PackageId
    packages: list[EnginePackageInfo]


class EngineReply(EngineStatus):
    downloading: bool
    installed: dict[str, bool]


class BuildIdentity(Wire):
    app: Literal["IfGo"]
    build: str
    protocol: int


class ExitReply(Wire):
    exiting: Literal[True]


class DiagnosticSample(Wire):
    event: Literal[
        "enqueue",
        "queue",
        "first",
        "finish",
        "late",
        "timeout",
        "error",
        "cancel",
        "busy",
        "accepted",
        "paint",
    ]
    kind: Literal["play", "hint", "query", "review"]
    ms: float = Field(ge=0)
    backend: Backend | None = None
    id: str | None = Field(default=None, pattern="^[0-9a-f]{12}$")


class DiagnosticView(Wire):
    remaining: Count
    counts: dict[str, Count]
    recent: list[DiagnosticSample]
    samples: list[DiagnosticSample]


class DiagnosticRequest(Wire):
    seconds: int = Field(strict=True, ge=0, le=600)


class BrowserSample(Wire):
    id: str = Field(pattern="^[0-9a-f]{12}$")
    accepted: float = Field(strict=True, ge=0, le=120000)
    paint: float = Field(strict=True, ge=0, le=120000)
