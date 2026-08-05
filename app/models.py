from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SUPPORTED_FPS = {"23.976", "24", "25", "29.97", "30"}


class SessionState(StrEnum):
    IDLE = "IDLE"
    PREPARED = "PREPARED"
    ARMED = "ARMED"
    PREROLL = "PREROLL"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    FINISHED = "FINISHED"
    ERROR = "ERROR"


class ClockState(StrEnum):
    UNLOCKED = "UNLOCKED"
    SYNCING = "SYNCING"
    LOCKED = "LOCKED"
    HOLDOVER = "HOLDOVER"
    LOST = "LOST"


class OutputState(StrEnum):
    NOT_READY = "NOT_READY"
    READY = "READY"
    ACTIVE = "ACTIVE"
    ERROR = "ERROR"


class StrictMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthMessage(StrictMessage):
    type: Literal["auth"]
    token: str = Field(min_length=16, max_length=512)
    device_id: str = Field(min_length=1, max_length=64)
    protocol_version: int = Field(default=1, ge=1, le=1)

    @field_validator("device_id")
    @classmethod
    def validate_device_id(cls, value: str) -> str:
        if not DEVICE_ID_RE.fullmatch(value):
            raise ValueError("Invalid device_id")
        return value


class SequencedMessage(StrictMessage):
    sequence: int = Field(ge=1)
    run_id: str = Field(min_length=1, max_length=64)

    @field_validator("run_id")
    @classmethod
    def validate_run_id(cls, value: str) -> str:
        if not RUN_ID_RE.fullmatch(value):
            raise ValueError("Invalid run_id")
        return value


class PrepareRun(SequencedMessage):
    type: Literal["prepare_run"]
    fps: str
    drop_frame: bool = False
    music_offset_frames: int = Field(ge=0)
    preroll_frames: int = Field(ge=0)
    duration_frames: int = Field(gt=0)
    required_nodes: list[str] = Field(default_factory=list, max_length=32)
    audio_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")

    @field_validator("fps")
    @classmethod
    def validate_fps(cls, value: str) -> str:
        if value not in SUPPORTED_FPS:
            raise ValueError(f"Unsupported fps: {value}")
        return value

    @field_validator("required_nodes")
    @classmethod
    def validate_required_nodes(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for node_id in value:
            if not DEVICE_ID_RE.fullmatch(node_id):
                raise ValueError(f"Invalid node id: {node_id}")
            if node_id not in seen:
                seen.add(node_id)
                result.append(node_id)
        return result

    @model_validator(mode="after")
    def validate_drop_frame(self) -> "PrepareRun":
        if self.drop_frame and self.fps != "29.97":
            raise ValueError("drop_frame is only valid with 29.97 fps")
        return self


class ArmRun(SequencedMessage):
    type: Literal["arm"]


class StartRun(SequencedMessage):
    type: Literal["start_run"]
    music_t0_unix_ms: int = Field(gt=0)
    expires_at_unix_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_expiry(self) -> "StartRun":
        if self.expires_at_unix_ms <= self.music_t0_unix_ms:
            raise ValueError("expires_at_unix_ms must be after music_t0_unix_ms")
        return self


class ClockAnchor(SequencedMessage):
    type: Literal["clock_anchor"]
    absolute_frame: int = Field(ge=0)
    source_unix_ms: int = Field(gt=0)
    running: bool
    state: SessionState


class PauseRun(SequencedMessage):
    type: Literal["pause"]
    absolute_frame: int = Field(ge=0)
    effective_at_unix_ms: int = Field(gt=0)


class ResumeRun(SequencedMessage):
    type: Literal["resume"]
    absolute_frame: int = Field(ge=0)
    effective_at_unix_ms: int = Field(gt=0)


class StopRun(SequencedMessage):
    type: Literal["stop"]
    absolute_frame: int = Field(ge=0)
    reason: str = Field(default="operator_stop", min_length=1, max_length=128)


class FinishRun(SequencedMessage):
    type: Literal["finished"]
    final_frame: int = Field(ge=0)


class MasterHeartbeat(SequencedMessage):
    type: Literal["master_heartbeat"]
    absolute_frame: int = Field(ge=0)
    source_unix_ms: int = Field(gt=0)
    state: SessionState


class NodeReady(SequencedMessage):
    type: Literal["node_ready"]
    clock_state: ClockState
    output_state: OutputState
    fps: str
    details: str = Field(default="", max_length=256)

    @field_validator("fps")
    @classmethod
    def validate_fps(cls, value: str) -> str:
        if value not in SUPPORTED_FPS:
            raise ValueError(f"Unsupported fps: {value}")
        return value


class NodeStatus(SequencedMessage):
    type: Literal["node_status"]
    local_frame: int = Field(ge=0)
    clock_state: ClockState
    output_state: OutputState
    network_state: Literal["ONLINE", "DEGRADED", "OFFLINE"]
    measured_drift_frames: float = Field(ge=-100000, le=100000)
    local_unix_ms: int = Field(gt=0)


class NodeAck(SequencedMessage):
    type: Literal["node_ack"]
    command_sequence: int = Field(ge=1)
    accepted: bool
    detail: str = Field(default="", max_length=256)


class ClientPing(StrictMessage):
    type: Literal["clock_ping"]
    request_id: str = Field(min_length=1, max_length=64)
    client_unix_ms: int = Field(gt=0)


MasterInbound = Annotated[
    PrepareRun
    | ArmRun
    | StartRun
    | ClockAnchor
    | PauseRun
    | ResumeRun
    | StopRun
    | FinishRun
    | MasterHeartbeat
    | ClientPing,
    Field(discriminator="type"),
]

NodeInbound = Annotated[
    NodeReady | NodeStatus | NodeAck | ClientPing,
    Field(discriminator="type"),
]

ViewerInbound = Annotated[ClientPing, Field(discriminator="type")]
