from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Count = Annotated[int, Field(ge=0, strict=True)]
Rate = Annotated[float, Field(ge=0, le=1)]
Side = Literal[1, 2]


class Wire(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class StorageLocation(Wire):
    records_dir: str


class ErrPayload(Wire):
    code: str
    args: dict[str, Any]


class Failure(Wire):
    error: ErrPayload


PackageId = Literal["cpu", "gpu", "transformer", "tensorrt"]
Backend = Literal["eigen", "opencl", "tensorrt"]
Ownership = list[Annotated[float, Field(ge=-1, le=1)]]


class Problem(Wire):
    detail: ErrPayload


ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": Problem} for status in (400, 403, 404, 409, 413, 503)
}
