"""Scheduler core (ARCHITECTURE §7.4, §9): assignment, leases, fencing, reassignment.

``SchedulerCore`` is transport-agnostic: it reads a Fleet State snapshot and the DB, and emits ``Command`` objects
through an injected async ``send``. The service wraps it with MQTT, HTTP polling and leader election.

Every decision is reconciled each tick from the authoritative sources (DB leases + robot-reported telemetry), so a
lost MQTT event never leaves a task stranded: the lease expiry is the backstop (PS-02), and robots reporting a task
they no longer hold a lease for are told to abort (PS-03).
"""

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fleet.config import Settings
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, EventKind, FleetEvent, TaskSpec
from fleet.observability import metrics as m
from fleet.observability.logging import get_logger
from fleet.scheduler.strategy import STRATEGIES, Candidate, Job
from fleet.storage.repo import Lease, Repo

log = get_logger("scheduler")
Send = Callable[[Command], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class RobotView:
    """One row of the Fleet State ``/snapshot`` (columnar for size)."""

    robot_id: str
    x: int
    y: int
    battery: float
    state: str
    liveness: str
    task_id: str | None
    epoch: int
    stuck: bool

    @classmethod
    def parse(cls, row: Sequence[Any]) -> "RobotView":
        return cls(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8])


@dataclass(slots=True)
class PendingCmd:
    kind: str  # "assign" | "op"
    task_id: str | None = None
    op_id: int | None = None
    sent_at: float = field(default_factory=time.monotonic)


RELEASE_ON = {EventKind.OFFLINE: "robot_offline", EventKind.FAULTED: "robot_faulted", EventKind.STUCK: "robot_stuck"}


class SchedulerCore:
    def __init__(self, s: Settings, repo: Repo, send: Send) -> None:
        self.s, self.repo, self.send = s, repo, send
        self.strategy = STRATEGIES[s.scheduler_strategy]
        self.pending: dict[str, PendingCmd] = {}
        self.known_robots: set[str] = set()
        self._last_abort: dict[str, float] = {}
        self.degraded = False
        self.reap_hold_until = 0.0

    # ---- tick -----------------------------------------------------------------------------------------------
    async def tick(self, snapshot_rows: Sequence[Sequence[Any]], degraded: bool | None = None) -> dict[str, int]:
        t0 = time.perf_counter()
        if degraded is not None and degraded != self.degraded:
            self._set_degraded(degraded, "snapshot")
        robots = {r.robot_id: r for r in map(RobotView.parse, snapshot_rows)}
        new = set(robots) - self.known_robots
        if new:
            await self.repo.ensure_robots(new)
            self.known_robots |= new
        flags = await self.repo.robot_flags()
        leases = await self.repo.active_leases()
        stats = {"renewed": await self._renew(robots, leases)}
        stats["fenced"] = await self._fence(robots, leases, flags)
        if self.degraded or time.monotonic() < self.reap_hold_until:
            # freeze: nobody is reassigned because the network is sick (or we just came back and have not yet seen
            # the robots' renewals); keep every lease alive meanwhile
            stats["expired"] = 0
            stats["held"] = await self.repo.extend_all(self.s.lease_s)
        else:
            stats["expired"] = await self._reap()
        stats["ops"] = await self.process_operator_commands(robots, flags)
        stats["assigned"] = await self._assign(robots, flags, leases)
        cutoff = time.monotonic() - 60  # commands never acked (lost/offline robot): forget, the lease logic covers it
        for k in [k for k, p in self.pending.items() if p.sent_at < cutoff]:
            del self.pending[k]
        m.SCHED_TICK.observe(time.perf_counter() - t0)
        return stats

    async def _renew(self, robots: dict[str, RobotView], leases: list[Lease]) -> int:
        live = [
            (lz.robot_id, lz.task_id, lz.epoch)
            for lz in leases
            if lz.acked
            and (r := robots.get(lz.robot_id)) is not None
            and r.liveness == "ONLINE"
            and r.task_id == lz.task_id
            and r.epoch == lz.epoch
            and not r.stuck
        ]
        return await self.repo.renew(live, self.s.lease_s)

    async def _fence(self, robots: dict[str, RobotView], leases: list[Lease], flags: dict[str, dict[str, Any]]) -> int:
        """Robot claims a task it has no lease for (healed partition, lost cancel) → abort it (PS-03)."""
        held = {(lz.robot_id, lz.task_id, lz.epoch) for lz in leases}
        n, now = 0, time.monotonic()
        for r in robots.values():
            if r.task_id is None or r.liveness != "ONLINE" or r.state not in ("ASSIGNED", "BUSY"):
                continue
            if (r.robot_id, r.task_id, r.epoch) in held:
                continue
            if now - self._last_abort.get(r.robot_id, -1e9) < self.s.abort_resend_s:
                continue
            self._last_abort[r.robot_id] = now
            epoch = int(flags.get(r.robot_id, {}).get("epoch", r.epoch))
            await self.send(
                Command(robot_id=r.robot_id, kind=CommandKind.ABORT, epoch=max(epoch, r.epoch), task=_spec(r.task_id))
            )
            await self.repo.append_events(
                [
                    {
                        "kind": "stale_epoch_abort",
                        "robot_id": r.robot_id,
                        "task_id": r.task_id,
                        "payload": {"robot_epoch": r.epoch},
                    }
                ]
            )
            log.warning("fenced_stale_robot", robot_id=r.robot_id, task_id=r.task_id, epoch=r.epoch)
            m.ROBOT_EVENTS.labels("stale_epoch").inc()
            n += 1
        return n

    async def _reap(self) -> int:
        n = 0
        for lz in await self.repo.expired_leases():
            reason = "lease_expired" if lz.acked else "ack_timeout"
            status = await self.repo.release(lz.task_id, reason, lz.robot_id, lz.epoch)
            if status is not None:
                n += 1
                self._count_release(reason, status)
                await self.send(
                    Command(robot_id=lz.robot_id, kind=CommandKind.ABORT, epoch=lz.epoch, task=_spec(lz.task_id))
                )
        return n

    async def _assign(self, robots: dict[str, RobotView], flags: dict[str, dict[str, Any]], leases: list[Lease]) -> int:
        if self.degraded:
            return 0
        busy = {lz.robot_id for lz in leases}
        cands = [
            Candidate(r.robot_id, r.x, r.y, r.battery)
            for r in robots.values()
            if r.liveness == "ONLINE"
            and r.state == "IDLE"
            and not r.stuck
            and r.task_id is None
            and r.battery >= self.s.min_battery_assign
            and r.robot_id not in busy
            and not flags.get(r.robot_id, {}).get("paused")
            and not flags.get(r.robot_id, {}).get("maintenance")
        ]
        if not cands:
            return 0
        pending = await self.repo.pending_tasks(min(self.s.max_assign_per_tick, len(cands) * 2))
        if not pending:
            return 0
        by_id = {t["id"]: t for t in pending}
        jobs = [Job(t["id"], t["pickup_x"], t["pickup_y"], t["priority"]) for t in pending]
        n = 0
        for task_id, robot_id in self.strategy(jobs, cands, self.s.max_assign_per_tick):
            a = await self.repo.assign(task_id, robot_id, self.s.ack_timeout_s)
            if a is None:
                continue
            t = by_id[task_id]
            self.pending[a.cmd_id] = PendingCmd("assign", task_id=task_id)
            await self.send(
                Command(
                    cmd_id=a.cmd_id,
                    robot_id=robot_id,
                    kind=CommandKind.ASSIGN,
                    epoch=a.epoch,
                    task=TaskSpec(
                        task_id=task_id, pickup=(t["pickup_x"], t["pickup_y"]), dropoff=(t["dropoff_x"], t["dropoff_y"])
                    ),
                )
            )
            m.ASSIGN_LATENCY.observe(max(0.0, (datetime.now(UTC) - t["created_at"]).total_seconds()))
            n += 1
        return n

    # ---- inbound ----------------------------------------------------------------------------------------------
    async def on_ack(self, ack: Ack) -> None:
        p = self.pending.pop(ack.cmd_id, None)
        if p is not None and ack.result is not AckResult.COMPLETED:
            m.CMD_ACK.observe(time.monotonic() - p.sent_at)
        if p is not None and p.kind == "op" and p.op_id is not None:
            status = "ACKED" if ack.result is AckResult.ACCEPTED else "REJECTED"
            await self.repo.update_operator_command(p.op_id, status, ack.reason, ack.cmd_id)
            return
        if ack.task_id is None:
            return
        match ack.result:
            case AckResult.ACCEPTED if ack.reason != "no_task":
                # works after failover too (no in-memory state needed): CAS on (task, robot, epoch)
                await self.repo.mark_started(ack.task_id, ack.robot_id, ack.epoch, self.s.lease_s)
            case AckResult.COMPLETED:
                t = await self.repo.get_task(ack.task_id)
                if await self.repo.complete(ack.task_id, ack.robot_id, ack.epoch):
                    m.TASKS.labels("COMPLETED").inc()
                    if t is not None:
                        m.TASK_E2E.observe((datetime.now(UTC) - t["created_at"]).total_seconds())
                else:
                    log.warning("stale_completion_ignored", robot_id=ack.robot_id, task_id=ack.task_id, epoch=ack.epoch)
            case AckResult.REJECTED if p is not None and p.kind == "assign":
                rel = await self.repo.release(ack.task_id, f"rejected:{ack.reason}"[:32], ack.robot_id, ack.epoch)
                if rel:
                    self._count_release("rejected", rel)
            case _:
                pass

    async def on_event(self, ev: FleetEvent) -> None:
        await self.repo.append_events(
            [
                {
                    "kind": f"robot_{ev.kind.value}",
                    "robot_id": ev.robot_id,
                    "task_id": ev.task_id,
                    "payload": {"info": ev.info, "epoch": ev.epoch},
                }
            ]
        )
        if ev.kind in (EventKind.DEGRADED, EventKind.RECOVERED):
            self._set_degraded(ev.kind is EventKind.DEGRADED, ev.info or "")
            return
        reason = RELEASE_ON.get(ev.kind)
        if reason is None or ev.robot_id is None:
            return
        if self.degraded and ev.kind is EventKind.OFFLINE:
            m.REASSIGNMENTS_SUPPRESSED.inc()
            return  # mass outage: an OFFLINE now says nothing about this robot
        for lz in await self.repo.active_leases():
            if lz.robot_id != ev.robot_id:
                continue
            status = await self.repo.release(lz.task_id, reason, lz.robot_id, lz.epoch)
            if status is None:
                continue
            self._count_release(reason, status)
            log.info("task_released", task_id=lz.task_id, robot_id=lz.robot_id, reason=reason, status=status)
            if ev.kind is not EventKind.OFFLINE:  # an offline robot is fenced when it comes back
                await self.send(
                    Command(robot_id=lz.robot_id, kind=CommandKind.ABORT, epoch=lz.epoch, task=_spec(lz.task_id))
                )
        if ev.kind is EventKind.STUCK:
            await self.repo.set_robot_flag(ev.robot_id, maintenance=True)  # keep it out until someone looks

    # ---- operator commands (P4-06) ------------------------------------------------------------------------------
    async def process_operator_commands(self, robots: dict[str, RobotView], flags: dict[str, dict[str, Any]]) -> int:
        n = 0
        for op in await self.repo.pending_operator_commands():
            await self._apply_op(op, robots.get(op["robot_id"]), flags.get(op["robot_id"], {}))
            n += 1
        return n

    async def _apply_op(self, op: dict[str, Any], r: RobotView | None, flag: dict[str, Any]) -> None:
        kind, args, rid = op["kind"], op["args"], op["robot_id"]
        epoch = int(args.get("epoch", flag.get("epoch", 0)))
        flag_change = {
            "pause": {"paused": True},
            "resume": {"paused": False},
            "maintenance": {"maintenance": True},
            "return_to_service": {"maintenance": False},
        }.get(kind)
        if flag_change:
            await self.repo.set_robot_flag(rid, **flag_change)
        if r is None or r.liveness == "OFFLINE":
            # flags still apply (robot is held out of scheduling); the command itself cannot be delivered
            await self.repo.update_operator_command(
                op["id"], "FAILED" if not flag_change else "APPLIED", "robot_offline"
            )
            return
        cmd_kind = {
            "pause": CommandKind.PAUSE,
            "resume": CommandKind.RESUME,
            "maintenance": CommandKind.MAINTENANCE,
            "return_to_service": CommandKind.RETURN_TO_SERVICE,
            "charge": CommandKind.CHARGE,
            "goto": CommandKind.GOTO,
            "abort": CommandKind.ABORT,
        }[kind]
        task = _spec(args["task_id"]) if kind == "abort" and args.get("task_id") else None
        target = (int(args["target"][0]), int(args["target"][1])) if kind == "goto" else None
        cmd = Command(robot_id=rid, kind=cmd_kind, epoch=epoch, task=task, target=target)
        self.pending[cmd.cmd_id] = PendingCmd("op", op_id=op["id"])
        await self.repo.update_operator_command(op["id"], "SENT", None, cmd.cmd_id)
        await self.send(cmd)

    def hold_reaping(self, why: str) -> None:
        """Grace period before leases may be reclaimed (D-18a): after an outage clears, or when this scheduler
        (re)gains leadership, leases may look expired only because nobody could renew them. Robots that are alive
        reconnect (with backoff) and renew within the grace; the rest are reclaimed when it ends."""
        self.reap_hold_until = time.monotonic() + self.s.reap_grace_s
        log.info("reaping_held", why=why, seconds=self.s.reap_grace_s)

    def _set_degraded(self, on: bool, why: str) -> None:
        if self.degraded and not on:
            self.hold_reaping("recovered")
        self.degraded = on
        m.SCHED_DEGRADED.set(1 if on else 0)
        log.warning("degraded_mode" if on else "degraded_mode_cleared", why=why)

    # ---- helpers ----------------------------------------------------------------------------------------------
    @staticmethod
    def _count_release(reason: str, status: str) -> None:
        m.REASSIGNMENTS.labels(reason.split(":")[0]).inc()
        if status == "FAILED":
            m.TASKS.labels("FAILED").inc()


def _spec(task_id: str) -> TaskSpec:
    """Abort only needs the id; coordinates are irrelevant."""
    return TaskSpec(task_id=task_id, pickup=(0, 0), dropoff=(0, 0))
