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
    """Leave out unknown libcsp and empty legacyNodes, so plain-lab output is unchanged."""

    @model_serializer(mode="wrap")
    def _omit_unknown_libcsp(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            if data.get("libcsp", ...) is None:
                del data["libcsp"]
            if data.get("legacyNodes", ...) == []:
                del data["legacyNodes"]
        return data


class LabState(OmitUnknownLibcsp):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    libcsp: LibcspBuild | None = None
    legacy_nodes: list[int] = Field(default_factory=list, alias="legacyNodes")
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


class TopologyResult(OmitUnknownLibcsp):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    nodes: list[int]
    probe_address: int = Field(alias="probeAddress")
    transport: Literal["ZMQ"]
    legacy_nodes: list[int] = Field(default_factory=list, alias="legacyNodes")


class DiagnoseResult(OmitUnknownLibcsp):
    protocol: Protocol
    libcsp_version: str = Field(alias="libcspVersion")
    healthy: bool
    nodes: list[PingResult]
    image_ids: dict[int, str] = Field(default_factory=dict, alias="imageIds")
    libcsp: LibcspBuild | None = None
    legacy_nodes: list[int] = Field(default_factory=list, alias="legacyNodes")


class InterfaceStats(LabModel):
    """libcsp interface counters, as the node reports them over CMP IF_STATS."""

    name: str
    tx: int
    rx: int
    tx_error: int = Field(alias="txError")
    rx_error: int = Field(alias="rxError")
    drop: int
    autherr: int
    frame: int
    tx_bytes: int = Field(alias="txBytes")
    rx_bytes: int = Field(alias="rxBytes")


class StatsResult(LabModel):
    target: int
    buffers_free: int = Field(alias="buffersFree")
    interface: InterfaceStats


class SendResult(LabModel):
    target: int
    port: int
    replied: StrictBool
    reply: str | None


class SoakErrors(LabModel):
    """Increase of each error counter on the node during the soak."""

    tx_error: int = Field(alias="txError")
    rx_error: int = Field(alias="rxError")
    drop: int
    frame: int


class SoakResult(LabModel):
    target: int
    count: int
    size: int
    sent: int
    received: int
    mismatched: int
    lost: int
    buffers_lost: int | None = Field(alias="buffersLost")
    errors: SoakErrors | None
    healthy: bool
    before: StatsResult
    after: StatsResult | None


class Invariant(LabModel):
    """One condition a fault scenario checks, and what was observed."""

    name: str
    held: StrictBool
    detail: str


class FaultResult(LabModel):
    scenario: Literal["node-kill", "hub-restart"]
    nodes: list[int]
    held: StrictBool
    recovery_ms: int | None = Field(alias="recoveryMs")
    invariants: list[Invariant]
