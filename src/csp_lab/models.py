"""Validated data returned by the CLI and MCP server."""

from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    model_serializer,
)

Protocol = Literal[1, 2]


class LabModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    def as_json(self) -> dict[str, object]:
        return self.model_dump(by_alias=True)


class LibcspBuild(LabModel):
    """Where the running image's libcsp came from, as recorded at build time."""

    source: Literal["pinned", "local"]
    path: str | None = None
    version: str
    revision: str | None = None
    lab_patch: Literal["applied", "skipped"] = Field(alias="labPatch")


class OmitUnknownLibcsp(LabModel):
    """Leave out libcsp when unknown, so output for prebuilt images is unchanged."""

    @model_serializer(mode="wrap")
    def _omit_unknown_libcsp(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict) and data.get("libcsp", ...) is None:
            del data["libcsp"]
        return data


class LabState(OmitUnknownLibcsp):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    libcsp: LibcspBuild | None = None
    build: bool = Field(default=False, exclude=True)
    image: str | None = Field(default=None, exclude=True)
    project: str | None = Field(default=None, exclude=True)
    legacy_root: Path | None = Field(default=None, exclude=True)


class PingResult(LabModel):
    target: int
    reachable: StrictBool
    rtt_ms: int = Field(alias="rttMs")


class StatusResult(LabModel):
    running: bool
    state: LabState | None


class TopologyResult(LabModel):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    nodes: list[int]
    probe_address: int = Field(alias="probeAddress")
    transport: Literal["ZMQ"]


class DiagnoseResult(OmitUnknownLibcsp):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    healthy: bool
    nodes: list[PingResult]
    image_ids: dict[int, str] = Field(default_factory=dict, alias="imageIds")
    libcsp: LibcspBuild | None = None
