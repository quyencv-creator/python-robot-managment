"""SchedulerCore against real Postgres with hand-made snapshots: deterministic, no MQTT (P4-02, P4-03)."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from fleet.config import Settings
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, EventKind, FleetEvent
from fleet.scheduler.core import SchedulerCore
from fleet.storage.repo import NewTask, Repo

from .pgfixture import private_repo

Row = list[Any]


def row(
    rid: str,
    x: int = 0,
    y: int = 0,
    battery: float = 90,
    state: str = "IDLE",
    live: str = "ONLINE",
    task: str | None = None,
    epoch: int = 0,
    stuck: bool = False,
) -> Row:
    return [rid, x, y, battery, state, live, task, epoch, stuck]


class Harness:
    def __init__(self, repo: Repo, **kw: Any) -> None:
        self.sent: list[Command] = []
        self.repo = repo
        self.core = SchedulerCore(Settings(**kw), repo, self._send)

    async def _send(self, c: Command) -> None:
        self.sent.append(c)

    def take(self, kind: CommandKind) -> list[Command]:
        out = [c for c in self.sent if c.kind is kind]
        self.sent = [c for c in self.sent if c.kind is not kind]
        return out

    async def status(self, tid: str) -> str:
        t = await self.repo.get_task(tid)
        assert t is not None
        return str(t["status"])

    async def accept(self, c: Command) -> None:
        assert c.task is not None
        await self.core.on_ack(
            Ack(
                cmd_id=c.cmd_id,
                robot_id=c.robot_id,
                epoch=c.epoch,
                result=AckResult.ACCEPTED,
                task_id=c.task.task_id,
                ts=0,
            )
        )


@pytest.fixture
async def h() -> AsyncIterator[Harness]:
    async with private_repo() as repo:
        yield Harness(repo, ack_timeout_s=0.3, lease_s=0.6)


async def test_assigns_nearest_eligible_robot_only(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((10, 10), (0, 0))])
    snap = [
        row("near_low_batt", 10, 11, battery=25),  # PS-10
        row("near_suspect", 10, 10, live="SUSPECT"),
        row("near_stuck", 11, 10, stuck=True),
        row("near_busy", 10, 9, state="BUSY", task="other"),
        row("ok_far", 30, 30),
        row("ok_mid", 15, 10),
        row("paused", 10, 12),
    ]
    await h.repo.ensure_robots([r[0] for r in snap])
    await h.repo.set_robot_flag("paused", paused=True)
    await h.core.tick(snap)
    [cmd] = h.take(CommandKind.ASSIGN)
    assert cmd.robot_id == "ok_mid" and cmd.epoch == 1 and cmd.task and cmd.task.task_id == tid
    assert await h.status(tid) == "ASSIGNED"


async def test_ack_complete_and_stale_completion(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((1, 1), (2, 2))])
    await h.core.tick([row("r1")])
    [cmd] = h.take(CommandKind.ASSIGN)
    await h.accept(cmd)
    assert await h.status(tid) == "IN_PROGRESS"
    stale = Ack(cmd_id=cmd.cmd_id, robot_id="r1", epoch=cmd.epoch - 1, result=AckResult.COMPLETED, task_id=tid, ts=0)
    await h.core.on_ack(stale)
    assert await h.status(tid) == "IN_PROGRESS"
    await h.core.on_ack(stale.model_copy(update={"epoch": cmd.epoch}))
    assert await h.status(tid) == "COMPLETED"


async def test_offline_robot_task_reassigned_and_returning_robot_fenced(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5), row("B", 40, 40)])
    [a] = h.take(CommandKind.ASSIGN)
    assert a.robot_id == "A"
    await h.accept(a)
    # A goes dark → Fleet State says OFFLINE
    await h.core.on_event(FleetEvent(kind=EventKind.OFFLINE, robot_id="A", ts=0, task_id=tid, epoch=a.epoch))
    assert await h.status(tid) == "PENDING"
    await h.core.tick([row("A", 5, 5, live="OFFLINE", state="BUSY", task=tid, epoch=a.epoch), row("B", 40, 40)])
    [b] = h.take(CommandKind.ASSIGN)
    assert b.robot_id == "B" and b.task and b.task.task_id == tid
    await h.accept(b)
    # A's partition heals: it still believes it owns the task with its old epoch → fenced
    await h.core.tick(
        [row("A", 6, 5, state="BUSY", task=tid, epoch=a.epoch), row("B", 39, 40, state="BUSY", task=tid, epoch=b.epoch)]
    )
    [abort] = h.take(CommandKind.ABORT)
    assert abort.robot_id == "A" and abort.task and abort.task.task_id == tid and abort.epoch >= a.epoch
    # A's late completion is ignored; B's counts
    await h.core.on_ack(
        Ack(cmd_id=a.cmd_id, robot_id="A", epoch=a.epoch, result=AckResult.COMPLETED, task_id=tid, ts=0)
    )
    assert await h.status(tid) == "IN_PROGRESS"
    await h.core.on_ack(
        Ack(cmd_id=b.cmd_id, robot_id="B", epoch=b.epoch, result=AckResult.COMPLETED, task_id=tid, ts=0)
    )
    assert await h.status(tid) == "COMPLETED"
    t = await h.repo.get_task(tid)
    assert t and t["attempt"] == 2


async def test_ack_timeout_reassigns(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [_a] = h.take(CommandKind.ASSIGN)
    await asyncio.sleep(0.4)  # ack never arrives (cmd lost)
    await h.core.tick([row("A", 5, 5), row("B", 9, 9)])
    [abort] = h.take(CommandKind.ABORT)
    assert abort.robot_id == "A"
    [b] = h.take(CommandKind.ASSIGN)
    assert b.task and b.task.task_id == tid
    rel = [e for e in await h.repo.recent_events() if e["kind"] == "task_released"]
    assert rel and rel[0]["payload"]["reason"] == "ack_timeout"


async def test_heartbeat_renews_lease_until_robot_goes_silent(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [a] = h.take(CommandKind.ASSIGN)
    await h.accept(a)
    busy = row("A", 5, 5, state="BUSY", task=tid, epoch=a.epoch)
    for _ in range(4):  # 1.2 s > lease 0.6 s, but renewed every tick
        await asyncio.sleep(0.3)
        await h.core.tick([busy])
    assert await h.status(tid) == "IN_PROGRESS"
    silent = row("A", 5, 5, state="BUSY", task=tid, epoch=a.epoch, live="SUSPECT")
    await asyncio.sleep(0.7)
    await h.core.tick([silent])  # SUSPECT is not renewed → lease expired → backstop release
    assert await h.status(tid) == "PENDING"


async def test_max_attempts_then_failed(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))], max_attempts=2)
    for robot in ("A", "B"):
        await h.core.tick([row(robot, 5, 5)])
        [c] = h.take(CommandKind.ASSIGN)
        await h.accept(c)
        await h.core.on_event(FleetEvent(kind=EventKind.FAULTED, robot_id=robot, ts=0, task_id=tid, epoch=c.epoch))
    assert await h.status(tid) == "FAILED"
    await h.core.tick([row("C", 5, 5)])
    assert h.take(CommandKind.ASSIGN) == []


async def test_rejected_assign_released(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [a] = h.take(CommandKind.ASSIGN)
    await h.core.on_ack(
        Ack(
            cmd_id=a.cmd_id,
            robot_id="A",
            epoch=a.epoch,
            result=AckResult.REJECTED,
            task_id=tid,
            reason="not_idle:CHARGING",
            ts=0,
        )
    )
    assert await h.status(tid) == "PENDING"


async def test_stuck_robot_released_and_held_in_maintenance(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [a] = h.take(CommandKind.ASSIGN)
    await h.accept(a)
    await h.core.on_event(FleetEvent(kind=EventKind.STUCK, robot_id="A", ts=0, task_id=tid, epoch=a.epoch))
    [abort] = h.take(CommandKind.ABORT)
    assert abort.robot_id == "A" and await h.status(tid) == "PENDING"
    assert (await h.repo.robot_flags())["A"]["maintenance"] is True
    await h.core.tick([row("A", 5, 5)])  # robot IDLE again after abort, but held out
    assert h.take(CommandKind.ASSIGN) == []


async def test_matching_strategy_end_to_end(h: Harness) -> None:
    h.core.strategy = __import__("fleet.scheduler.strategy", fromlist=["matching"]).matching
    ids = await h.repo.create_tasks([NewTask((5, 0), (0, 0)), NewTask((0, 0), (9, 0))])
    await h.core.tick([row("a", 1, 0), row("b", 9, 0)])
    got = {c.task.task_id: c.robot_id for c in h.take(CommandKind.ASSIGN) if c.task}
    assert got == {ids[0]: "b", ids[1]: "a"}


async def test_degraded_mode_freezes_reassignment(h: Harness) -> None:
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [a] = h.take(CommandKind.ASSIGN)
    await h.accept(a)
    await h.core.on_event(FleetEvent(kind=EventKind.DEGRADED, robot_id=None, ts=0, info="silent=90%"))
    await h.core.on_event(FleetEvent(kind=EventKind.OFFLINE, robot_id="A", ts=0, task_id=tid, epoch=a.epoch))
    assert await h.status(tid) == "IN_PROGRESS"  # OFFLINE ignored
    await h.repo.create_tasks([NewTask((6, 6), (0, 0))])
    await asyncio.sleep(0.8)  # lease (0.6 s) would have expired
    stats = await h.core.tick([row("A", live="OFFLINE", state="BUSY", task=tid, epoch=a.epoch), row("B", 6, 6)])
    assert stats["expired"] == 0 and stats["assigned"] == 0 and stats["held"] >= 1
    assert await h.status(tid) == "IN_PROGRESS"
    # recovery via snapshot flag; A never returns → after the reclaim grace (D-18a) its task is reassigned
    h.core.s.reap_grace_s = 0.3
    await asyncio.sleep(0.7)
    await h.core.tick([row("B", 6, 6)], degraded=False)
    assert await h.status(tid) == "IN_PROGRESS"  # grace: A might still be reconnecting
    await asyncio.sleep(0.7)  # grace over, and the lease extended during the grace has run out too
    await h.core.tick([row("B", 6, 6)])
    assert await h.status(tid) in ("PENDING", "ASSIGNED")
    assert h.take(CommandKind.ASSIGN)


async def test_reaping_held_after_recovery_and_on_new_leadership(h: Harness) -> None:
    h.core.s.reap_grace_s = 0.8
    [tid] = await h.repo.create_tasks([NewTask((5, 5), (0, 0))])
    await h.core.tick([row("A", 5, 5)])
    [a] = h.take(CommandKind.ASSIGN)
    await h.accept(a)
    await h.core.on_event(FleetEvent(kind=EventKind.DEGRADED, robot_id=None, ts=0))
    await asyncio.sleep(0.7)  # lease (0.6 s) runs out during the outage
    await h.core.on_event(FleetEvent(kind=EventKind.RECOVERED, robot_id=None, ts=0))
    straggler = row("A", 5, 5, live="OFFLINE", state="BUSY", task=tid, epoch=a.epoch)
    stats = await h.core.tick([straggler])  # just recovered: A still reconnecting → must not lose its task
    assert stats["expired"] == 0 and await h.status(tid) == "IN_PROGRESS"
    await h.core.tick([row("A", 5, 5, state="BUSY", task=tid, epoch=a.epoch)])  # A is back and renews
    await asyncio.sleep(0.9)  # grace over; renewed lease still valid
    await h.core.tick([row("A", 5, 5, state="BUSY", task=tid, epoch=a.epoch)])
    assert await h.status(tid) == "IN_PROGRESS"
    # new leadership: same protection
    h.core.hold_reaping("leadership_acquired")
    await asyncio.sleep(0.7)
    assert (await h.core.tick([straggler]))["expired"] == 0
    await asyncio.sleep(0.9)
    assert (await h.core.tick([straggler]))["expired"] == 1  # really gone → reclaimed after the grace
