"""Virtual robot logic, free of I/O (ARCHITECTURE §7.1, §7.4, D-07).

``RobotBrain`` is a deterministic state machine driven by ``step(now)`` and ``handle(cmd, now)``. Both return the
messages the robot wants to send; the async runner (``fleet.sim.runner``) does the MQTT part. This split lets the
robot be tested with a fake clock and no broker.
"""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from fleet.domain.geometry import Cell, manhattan
from fleet.domain.grid import Warehouse, astar
from fleet.domain.robot import RobotEvent, RobotState, next_robot_state
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, TaskSpec, Telemetry

Outgoing = Telemetry | Ack


class Leg(StrEnum):
    NONE = "none"
    TO_PICKUP = "to_pickup"
    TO_DROPOFF = "to_dropoff"
    TO_CHARGER = "to_charger"
    GOTO = "goto"


@dataclass(slots=True)
class RobotParams:
    speed_cells_s: float = 2.0
    drain_per_cell: float = 0.05
    drain_idle_s: float = 0.002
    charge_per_s: float = 1.0
    charge_below: float = 20.0
    charged_above: float = 90.0
    heartbeat_s: float = 1.0
    idle_heartbeat_s: float = 1.0  # adaptive rate for robots with nothing to do (PS-12); 1.0 = off


@dataclass(slots=True)
class RobotBrain:
    robot_id: str
    wh: Warehouse
    pos: Cell
    battery: float = 100.0
    params: RobotParams = field(default_factory=RobotParams)
    state: RobotState = RobotState.IDLE
    epoch: int = 0
    task: TaskSpec | None = None
    task_cmd_id: str | None = None
    leg: Leg = Leg.NONE
    path: list[Cell] = field(default_factory=list)
    paused: bool = False
    stuck: bool = False  # chaos: alive and reporting, but never moves
    fault: str | None = None
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    seq: int = 0
    _last_step: float | None = None
    _next_tel: float | None = None
    _move_credit: float = 0.0

    # ---- inbound -------------------------------------------------------------------------------------------
    def handle(self, cmd: Command, now: float) -> list[Outgoing]:
        def ack(result: AckResult, reason: str | None = None, task_id: str | None = None) -> list[Outgoing]:
            return [
                Ack(
                    cmd_id=cmd.cmd_id,
                    robot_id=self.robot_id,
                    epoch=cmd.epoch,
                    result=result,
                    task_id=task_id or (cmd.task.task_id if cmd.task else None),
                    reason=reason,
                    ts=now,
                )
            ]

        if cmd.epoch < self.epoch:
            return ack(AckResult.REJECTED, "stale_epoch")
        K = CommandKind
        match cmd.kind:
            case K.ASSIGN:
                assert cmd.task is not None
                if self.task and self.task.task_id == cmd.task.task_id and self.epoch == cmd.epoch:
                    return ack(AckResult.ACCEPTED, "duplicate")  # QoS 1 redelivery: idempotent
                if self.state is not RobotState.IDLE or self.paused:
                    return ack(AckResult.REJECTED, f"not_idle:{self.state}{':paused' if self.paused else ''}")
                self.epoch = cmd.epoch
                self.state = next_robot_state(self.state, RobotEvent.ASSIGN)
                self.task, self.task_cmd_id = cmd.task, cmd.cmd_id
                self._route(Cell(*cmd.task.pickup), Leg.TO_PICKUP)
                self.state = next_robot_state(self.state, RobotEvent.START)
                return ack(AckResult.ACCEPTED)
            case K.ABORT:
                if self.task and (cmd.task is None or cmd.task.task_id == self.task.task_id):
                    tid = self.task.task_id
                    self._drop_task()
                    self.epoch = max(self.epoch, cmd.epoch)
                    return ack(AckResult.ACCEPTED, task_id=tid)
                self.epoch = max(self.epoch, cmd.epoch)
                return ack(AckResult.ACCEPTED, "no_task")
            case K.GOTO | K.CHARGE:
                if self.state is not RobotState.IDLE:
                    return ack(AckResult.REJECTED, f"not_idle:{self.state}")
                if cmd.kind is K.CHARGE:
                    self.state = next_robot_state(self.state, RobotEvent.LOW_BATTERY)
                    self._route(self._nearest_charger(), Leg.TO_CHARGER)
                else:
                    if cmd.target is None or not self._route(Cell(*cmd.target), Leg.GOTO):
                        return ack(AckResult.REJECTED, "unreachable")
                return ack(AckResult.ACCEPTED)
            case K.PAUSE:
                self.paused = True
                return ack(AckResult.ACCEPTED)
            case K.RESUME:
                self.paused = False
                return ack(AckResult.ACCEPTED)
            case K.MAINTENANCE:
                if self.state not in (RobotState.IDLE, RobotState.CHARGING, RobotState.FAULTED):
                    return ack(AckResult.REJECTED, f"not_allowed:{self.state}")
                self.state = next_robot_state(self.state, RobotEvent.MAINTENANCE)
                self.path, self.leg = [], Leg.NONE
                return ack(AckResult.ACCEPTED)
            case K.RETURN_TO_SERVICE:
                if self.state not in (RobotState.FAULTED, RobotState.MAINTENANCE):
                    return ack(AckResult.REJECTED, f"not_allowed:{self.state}")
                self.state = next_robot_state(self.state, RobotEvent.RETURN_TO_SERVICE)
                self.fault, self.stuck = None, False
                self._drop_task()
                self.battery = max(self.battery, 50.0)
                return ack(AckResult.ACCEPTED)
        return ack(AckResult.REJECTED, "unknown")  # pragma: no cover

    # ---- time --------------------------------------------------------------------------------------------
    def step(self, now: float) -> list[Outgoing]:
        dt = 0.0 if self._last_step is None else max(0.0, now - self._last_step)
        self._last_step = now
        out: list[Outgoing] = []
        if self.state not in (RobotState.FAULTED, RobotState.MAINTENANCE):
            out += self._advance(dt, now)
        hb = self.current_heartbeat()
        if self._next_tel is not None and self._next_tel - now > hb:
            self._next_tel = now  # just got work: switch to the fast rate immediately
        if self._next_tel is None or now >= self._next_tel - 1e-6:
            out.append(self.telemetry(now))
            # fixed-rate schedule (no drift from tick granularity); resync if we fell more than a beat behind
            due = now if self._next_tel is None else self._next_tel
            self._next_tel = due + hb if now - due < hb else now + hb
        return out

    def _advance(self, dt: float, now: float) -> list[Outgoing]:
        p = self.params
        self.battery = max(0.0, self.battery - p.drain_idle_s * dt)
        if not self.paused and not self.stuck and self.path:
            self._move_credit += p.speed_cells_s * dt
            while self._move_credit >= 1 and self.path:
                self._move_credit -= 1
                self.pos = self.path.pop(0)
                self.battery = max(0.0, self.battery - p.drain_per_cell)
            if not self.path:
                self._move_credit = 0.0
        if self.battery <= 0:
            return self.inject_fault("battery_dead", now)
        out: list[Outgoing] = []
        if not self.path:
            out += self._arrived(now)
        if self.state is RobotState.CHARGING and self.leg is Leg.NONE:
            self.battery = min(100.0, self.battery + p.charge_per_s * dt)
            if self.battery >= p.charged_above:
                self.state = next_robot_state(self.state, RobotEvent.CHARGED)
        if self.state is RobotState.IDLE and self.battery < p.charge_below and not self.paused:
            self.state = next_robot_state(self.state, RobotEvent.LOW_BATTERY)
            self._route(self._nearest_charger(), Leg.TO_CHARGER)
        return out

    def _arrived(self, now: float) -> list[Outgoing]:
        match self.leg:
            case Leg.TO_PICKUP:
                assert self.task is not None
                self._route(Cell(*self.task.dropoff), Leg.TO_DROPOFF)
            case Leg.TO_DROPOFF:
                assert self.task is not None and self.task_cmd_id is not None
                done = Ack(
                    cmd_id=self.task_cmd_id,
                    robot_id=self.robot_id,
                    epoch=self.epoch,
                    result=AckResult.COMPLETED,
                    task_id=self.task.task_id,
                    ts=now,
                )
                self.state = next_robot_state(self.state, RobotEvent.COMPLETE)
                self.task, self.task_cmd_id, self.leg = None, None, Leg.NONE
                return [done, self.telemetry(now)]
            case Leg.TO_CHARGER | Leg.GOTO:
                self.leg = Leg.NONE
            case Leg.NONE:
                pass
        return []

    # ---- chaos hooks -------------------------------------------------------------------------------------
    def inject_fault(self, reason: str, now: float) -> list[Outgoing]:
        self.fault = reason
        self.state = next_robot_state(self.state, RobotEvent.FAULT)
        self.path, self.leg = [], Leg.NONE
        return [self.telemetry(now)]  # task_id still reported so the backend knows what was lost

    # ---- helpers -----------------------------------------------------------------------------------------
    def current_heartbeat(self) -> float:
        idle = self.task is None and not self.path and self.state in (RobotState.IDLE, RobotState.CHARGING)
        return self.params.idle_heartbeat_s if idle else self.params.heartbeat_s

    def telemetry(self, now: float) -> Telemetry:
        self.seq += 1
        return Telemetry(
            robot_id=self.robot_id,
            session_id=self.session_id,
            seq=self.seq,
            ts=now,
            x=self.pos.x,
            y=self.pos.y,
            battery=round(self.battery, 2),
            state=self.state,
            task_id=self.task.task_id if self.task else None,
            epoch=self.epoch,
            fault=self.fault,
            hb=self.current_heartbeat(),
            goal=(self.path[-1].x, self.path[-1].y) if self.path else None,
        )

    def _route(self, goal: Cell, leg: Leg) -> bool:
        path = astar(self.wh, self.pos, goal)
        if path is None:
            return False
        self.path, self.leg = path[1:], leg
        return True

    def _drop_task(self) -> None:
        self.task, self.task_cmd_id, self.path, self.leg = None, None, [], Leg.NONE
        if self.state in (RobotState.ASSIGNED, RobotState.BUSY):
            self.state = next_robot_state(self.state, RobotEvent.ABORT)

    def _nearest_charger(self) -> Cell:
        return min(self.wh.chargers, key=lambda c: manhattan(c, self.pos))
