"""Live robot registry + liveness/stuck detection (ARCHITECTURE §7.3, PS-01, PS-04, PS-09, PS-11).

Pure logic: callers pass ``now`` (local monotonic receive time — robot clocks are not trusted for liveness).
Liveness uses a min-heap of deadlines with lazy invalidation, so a check costs O(expired · log n) instead of
scanning every robot.
"""

import heapq
from dataclasses import asdict, dataclass

from fleet.domain.robot import Liveness, RobotState
from fleet.messaging.schemas import EventKind, FleetEvent, Status, Telemetry


@dataclass(slots=True)
class RobotRecord:
    robot_id: str
    session_id: str
    seq: int
    ts: float
    x: int
    y: int
    battery: float
    state: RobotState
    task_id: str | None
    epoch: int
    fault: str | None
    last_seen: float
    liveness: Liveness = Liveness.ONLINE
    progress_at: float = 0.0  # last time a BUSY robot moved (or was not BUSY)
    stuck: bool = False
    hb: float = 1.0  # robot-announced heartbeat interval
    goal: tuple[int, int] | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class Thresholds:
    suspect_after: float = 3.0
    offline_after: float = 10.0
    stuck_after: float = 30.0
    degraded_ratio: float = 0.5  # enter DEGRADED when more than this share of the active fleet is silent
    recover_ratio: float = 0.2  # leave it when below this (hysteresis)
    degraded_min_fleet: int = 10
    active_window: float = 300.0  # robots silent longer than this no longer count as fleet


class Registry:
    def __init__(self, th: Thresholds | None = None) -> None:
        self.th = th or Thresholds()
        self.robots: dict[str, RobotRecord] = {}
        self._heap: list[tuple[float, str, float]] = []  # (deadline, robot_id, last_seen when pushed)
        self.dropped_stale = 0
        self.degraded = False

    # ---- inputs ---------------------------------------------------------------------------------------------
    def apply(self, t: Telemetry, now: float) -> list[FleetEvent]:
        r = self.robots.get(t.robot_id)
        ev: list[FleetEvent] = []
        if r is not None and r.session_id == t.session_id and t.seq <= r.seq:
            self.dropped_stale += 1  # duplicate or reordered (QoS 0 over a flaky link)
            return ev
        if r is None:
            r = RobotRecord(
                t.robot_id,
                t.session_id,
                t.seq,
                t.ts,
                t.x,
                t.y,
                t.battery,
                t.state,
                t.task_id,
                t.epoch,
                t.fault,
                now,
                progress_at=now,
            )
            self.robots[t.robot_id] = r
            ev.append(self._event(EventKind.ONLINE, r, now, "first_seen"))
        else:
            if r.liveness is not Liveness.ONLINE or r.session_id != t.session_id:
                info = "new_session" if r.session_id != t.session_id else f"recovered_from_{r.liveness}"
                r.liveness = Liveness.ONLINE
                ev.append(self._event(EventKind.ONLINE, r, now, info))
            moved = (t.x, t.y) != (r.x, r.y)
            if moved or t.state is not RobotState.BUSY or t.task_id != r.task_id:
                r.progress_at, r.stuck = now, False
            if t.fault and not r.fault:
                ev.append(
                    FleetEvent(
                        kind=EventKind.FAULTED,
                        robot_id=r.robot_id,
                        ts=now,
                        task_id=t.task_id,
                        epoch=t.epoch,
                        info=t.fault,
                    )
                )
            r.session_id, r.seq, r.ts, r.x, r.y = t.session_id, t.seq, t.ts, t.x, t.y
            r.battery, r.state, r.task_id, r.epoch, r.fault = t.battery, t.state, t.task_id, t.epoch, t.fault
            r.last_seen = now
        r.hb, r.goal = t.hb, t.goal
        heapq.heappush(self._heap, (now + self.suspect_after(r), r.robot_id, now))
        return ev

    def apply_status(self, s: Status, now: float) -> list[FleetEvent]:
        """MQTT Last-Will (online=False) for the *current* session → OFFLINE immediately."""
        r = self.robots.get(s.robot_id)
        if s.online or r is None or r.session_id != s.session_id or r.liveness is Liveness.OFFLINE:
            return []
        r.liveness = Liveness.OFFLINE
        return [self._event(EventKind.OFFLINE, r, now, "last_will")]

    # ---- time -----------------------------------------------------------------------------------------------
    def check(self, now: float) -> list[FleetEvent]:
        ev: list[FleetEvent] = []
        th = self.th
        while self._heap and self._heap[0][0] <= now:
            _, rid, seen = heapq.heappop(self._heap)
            r = self.robots.get(rid)
            if r is None or r.last_seen != seen or r.liveness is Liveness.OFFLINE:
                continue  # superseded by newer telemetry
            if r.liveness is Liveness.ONLINE:
                r.liveness = Liveness.SUSPECT
                ev.append(self._event(EventKind.SUSPECT, r, now))
                heapq.heappush(self._heap, (seen + self.offline_after(r), rid, seen))
            else:
                r.liveness = Liveness.OFFLINE
                ev.append(self._event(EventKind.OFFLINE, r, now, "silent"))
        ev += self._check_degraded(now)
        for r in self.robots.values():
            if (
                r.state is RobotState.BUSY
                and not r.stuck
                and r.liveness is Liveness.ONLINE
                and now - r.progress_at > th.stuck_after
            ):
                r.stuck = True
                ev.append(self._event(EventKind.STUCK, r, now, f"no_progress_{th.stuck_after:.0f}s"))
        return ev

    # Adaptive heartbeat (D-20): thresholds scale with the robot's announced interval, never below the defaults.
    def suspect_after(self, r: RobotRecord) -> float:
        return max(self.th.suspect_after, 3 * r.hb)

    def offline_after(self, r: RobotRecord) -> float:
        return max(self.th.offline_after, 6 * r.hb)

    def silent_ratio(self, now: float) -> tuple[float, int]:
        active = [r for r in self.robots.values() if now - r.last_seen < self.th.active_window]
        if not active:
            return 0.0, 0
        silent = sum(r.liveness is not Liveness.ONLINE for r in active)
        return silent / len(active), len(active)

    def _check_degraded(self, now: float) -> list[FleetEvent]:
        """Mass silence is a network/broker problem, not N robot failures (PS-07). Say so before OFFLINE storms."""
        ratio, n = self.silent_ratio(now)
        if not self.degraded and n >= self.th.degraded_min_fleet and ratio > self.th.degraded_ratio:
            self.degraded = True
            return [FleetEvent(kind=EventKind.DEGRADED, robot_id=None, ts=now, info=f"silent={ratio:.0%} of {n}")]
        if self.degraded and ratio < self.th.recover_ratio:
            self.degraded = False
            return [FleetEvent(kind=EventKind.RECOVERED, robot_id=None, ts=now, info=f"silent={ratio:.0%} of {n}")]
        return []

    # ---- queries --------------------------------------------------------------------------------------------
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.robots.values():
            key = r.liveness.value if r.liveness is not Liveness.ONLINE else r.state.value
            out[key] = out.get(key, 0) + 1
        return out

    @staticmethod
    def _event(kind: EventKind, r: RobotRecord, now: float, info: str | None = None) -> FleetEvent:
        return FleetEvent(kind=kind, robot_id=r.robot_id, ts=now, task_id=r.task_id, epoch=r.epoch, info=info)
