"""Wire messages (ARCHITECTURE §7.2). JSON-encoded pydantic models (D-06)."""

import uuid
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from fleet.domain.robot import RobotState


class _Msg(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    def encode(self) -> bytes:
        return self.model_dump_json().encode()


class Telemetry(_Msg):
    robot_id: str
    session_id: str
    seq: int = Field(ge=0)
    ts: float
    x: int
    y: int
    battery: float = Field(ge=0, le=100)
    state: RobotState
    task_id: str | None = None
    epoch: int = 0
    fault: str | None = None
    hb: float = Field(1.0, gt=0, le=60)  # robot's current heartbeat interval; liveness scales with it
    goal: tuple[int, int] | None = None  # where the robot is heading (operator console path, P6-01)


class TaskSpec(_Msg):
    task_id: str
    pickup: tuple[int, int]
    dropoff: tuple[int, int]


class CommandKind(StrEnum):
    ASSIGN = "assign"
    ABORT = "abort"
    GOTO = "goto"
    CHARGE = "charge"
    PAUSE = "pause"
    RESUME = "resume"
    MAINTENANCE = "maintenance"
    RETURN_TO_SERVICE = "return_to_service"


class Command(_Msg):
    cmd_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    robot_id: str
    kind: CommandKind
    epoch: int
    task: TaskSpec | None = None
    target: tuple[int, int] | None = None


class AckResult(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    COMPLETED = "completed"
    FAILED = "failed"


class Ack(_Msg):
    cmd_id: str
    robot_id: str
    epoch: int
    result: AckResult
    task_id: str | None = None
    reason: str | None = None
    ts: float


class Status(_Msg):
    """Online flag; the offline variant is the MQTT Last-Will."""

    robot_id: str
    online: bool
    session_id: str


class EventKind(StrEnum):
    ONLINE = "online"
    SUSPECT = "suspect"
    OFFLINE = "offline"
    FAULTED = "faulted"
    STUCK = "stuck"
    STALE_EPOCH = "stale_epoch"
    DEGRADED = "degraded"
    RECOVERED = "recovered"


class FleetEvent(_Msg):
    kind: EventKind
    robot_id: str | None
    ts: float
    task_id: str | None = None
    epoch: int | None = None
    info: str | None = None


Message = Telemetry | Command | Ack | Status | FleetEvent
Kind = Literal["telemetry", "cmd", "ack", "status"]
