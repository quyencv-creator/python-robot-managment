"""Repositories: every state change is one transaction with a compare-and-set guard (ARCHITECTURE §5.2, §8)."""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from fleet.storage.schema import assignments, events, operator_commands, robot_snapshots, robots, tasks


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class NewTask:
    pickup: tuple[int, int]
    dropoff: tuple[int, int]
    priority: int = 0
    kind: str = "move"
    id: str | None = None


@dataclass(frozen=True, slots=True)
class Assigned:
    task_id: str
    robot_id: str
    epoch: int
    cmd_id: str
    attempt: int


@dataclass(frozen=True, slots=True)
class Lease:
    task_id: str
    robot_id: str
    epoch: int
    cmd_id: str
    acked: bool
    expires_at: datetime


class Repo:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    # ---- robots -------------------------------------------------------------------------------------------
    async def ensure_robots(self, ids: Iterable[str]) -> None:
        rows = [{"id": i} for i in ids]
        if rows:
            async with self.engine.begin() as c:
                await c.execute(pg_insert(robots).values(rows).on_conflict_do_nothing())

    async def robot_flags(self) -> dict[str, dict[str, Any]]:
        async with self.engine.connect() as c:
            res = await c.execute(select(robots.c.id, robots.c.epoch, robots.c.maintenance, robots.c.paused))
            return {r.id: {"epoch": r.epoch, "maintenance": r.maintenance, "paused": r.paused} for r in res}

    async def set_robot_flag(self, robot_id: str, **flags: bool) -> None:
        async with self.engine.begin() as c:
            await c.execute(update(robots).where(robots.c.id == robot_id).values(**flags))

    async def bump_epoch(self, c: AsyncConnection, robot_id: str) -> int:
        res = await c.execute(
            update(robots).where(robots.c.id == robot_id).values(epoch=robots.c.epoch + 1).returning(robots.c.epoch)
        )
        return int(res.scalar_one())

    # ---- tasks --------------------------------------------------------------------------------------------
    async def create_tasks(self, new: Sequence[NewTask], max_attempts: int = 3) -> list[str]:
        rows = [
            {
                "id": t.id or f"t-{uuid.uuid4().hex[:12]}",
                "kind": t.kind,
                "pickup_x": t.pickup[0],
                "pickup_y": t.pickup[1],
                "dropoff_x": t.dropoff[0],
                "dropoff_y": t.dropoff[1],
                "priority": t.priority,
                "max_attempts": max_attempts,
            }
            for t in new
        ]
        if not rows:
            return []
        async with self.engine.begin() as c:
            await c.execute(insert(tasks), rows)
            await c.execute(insert(events), [{"kind": "task_created", "task_id": r["id"]} for r in rows])
        return [str(r["id"]) for r in rows]

    async def get_task(self, task_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as c:
            r = (await c.execute(select(tasks).where(tasks.c.id == task_id))).mappings().first()
            return dict(r) if r else None

    async def list_tasks(
        self, status: str | None = None, robot_id: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        q = select(tasks).order_by(tasks.c.created_at.desc()).limit(limit).offset(offset)
        if status:
            q = q.where(tasks.c.status == status)
        if robot_id:
            q = q.where(tasks.c.robot_id == robot_id)
        async with self.engine.connect() as c:
            return [dict(r) for r in (await c.execute(q)).mappings()]

    async def task_counts(self) -> dict[str, int]:
        async with self.engine.connect() as c:
            res = await c.execute(select(tasks.c.status, func.count()).group_by(tasks.c.status))
            return {s: int(n) for s, n in res.all()}

    async def pending_tasks(self, limit: int) -> list[dict[str, Any]]:
        q = (
            select(tasks)
            .where(tasks.c.status == "PENDING")
            .order_by(tasks.c.priority.desc(), tasks.c.created_at)
            .limit(limit)
        )
        async with self.engine.connect() as c:
            return [dict(r) for r in (await c.execute(q)).mappings()]

    # ---- assignment lifecycle ---------------------------------------------------------------------------------
    async def assign(self, task_id: str, robot_id: str, ack_timeout_s: float) -> Assigned | None:
        """PENDING → ASSIGNED + new ACTIVE lease with a fresh epoch. ``None`` if anything changed under us."""
        cmd_id = uuid.uuid4().hex
        try:
            async with self.engine.begin() as c:
                res = await c.execute(
                    update(tasks)
                    .where(tasks.c.id == task_id, tasks.c.status == "PENDING", tasks.c.attempt < tasks.c.max_attempts)
                    .values(status="ASSIGNED", attempt=tasks.c.attempt + 1, robot_id=robot_id, assigned_at=utcnow())
                    .returning(tasks.c.attempt)
                )
                attempt = res.scalar_one_or_none()
                if attempt is None:
                    await c.rollback()
                    return None
                epoch = await self.bump_epoch(c, robot_id)
                await c.execute(
                    insert(assignments).values(
                        task_id=task_id,
                        robot_id=robot_id,
                        epoch=epoch,
                        cmd_id=cmd_id,
                        expires_at=utcnow() + timedelta(seconds=ack_timeout_s),
                    )
                )
                await c.execute(
                    insert(events).values(
                        kind="task_assigned",
                        task_id=task_id,
                        robot_id=robot_id,
                        payload={"epoch": epoch, "attempt": attempt},
                    )
                )
        except IntegrityError:
            return None  # robot (or task) already has an ACTIVE lease — the DB is the referee
        return Assigned(task_id, robot_id, epoch, cmd_id, int(attempt))

    async def mark_started(self, task_id: str, robot_id: str, epoch: int, lease_s: float) -> bool:
        async with self.engine.begin() as c:
            res = await c.execute(
                update(assignments)
                .where(
                    assignments.c.task_id == task_id,
                    assignments.c.robot_id == robot_id,
                    assignments.c.epoch == epoch,
                    assignments.c.active,
                )
                .values(acked_at=utcnow(), expires_at=utcnow() + timedelta(seconds=lease_s))
            )
            if res.rowcount == 0:
                return False
            await c.execute(
                update(tasks)
                .where(tasks.c.id == task_id, tasks.c.status == "ASSIGNED")
                .values(status="IN_PROGRESS", started_at=utcnow())
            )
            return True

    async def renew(self, leases: Sequence[tuple[str, str, int]], lease_s: float) -> int:
        """Heartbeat renewal for (robot_id, task_id, epoch) of acked leases. Returns rows renewed."""
        if not leases:
            return 0
        n = 0
        exp = utcnow() + timedelta(seconds=lease_s)
        async with self.engine.begin() as c:
            for robot_id, task_id, epoch in leases:
                res = await c.execute(
                    update(assignments)
                    .where(
                        assignments.c.robot_id == robot_id,
                        assignments.c.task_id == task_id,
                        assignments.c.epoch == epoch,
                        assignments.c.active,
                        assignments.c.acked_at.is_not(None),
                    )
                    .values(expires_at=exp)
                )
                n += res.rowcount
        return n

    async def extend_all(self, lease_s: float) -> int:
        """DEGRADED mode: push every active lease's expiry to at least now + lease_s."""
        exp = utcnow() + timedelta(seconds=lease_s)
        async with self.engine.begin() as c:
            res = await c.execute(
                update(assignments).where(assignments.c.active, assignments.c.expires_at < exp).values(expires_at=exp)
            )
            return int(res.rowcount)

    async def complete(self, task_id: str, robot_id: str, epoch: int) -> bool:
        async with self.engine.begin() as c:
            res = await c.execute(
                update(assignments)
                .where(
                    assignments.c.task_id == task_id,
                    assignments.c.robot_id == robot_id,
                    assignments.c.epoch == epoch,
                    assignments.c.active,
                )
                .values(active=False, ended_at=utcnow(), ended_reason="completed")
                .returning(assignments.c.robot_id)
            )
            robot_id = res.scalar_one_or_none()
            if robot_id is None:
                return False
            await c.execute(update(tasks).where(tasks.c.id == task_id).values(status="COMPLETED", finished_at=utcnow()))
            await c.execute(
                insert(events).values(
                    kind="task_completed", task_id=task_id, robot_id=robot_id, payload={"epoch": epoch}
                )
            )
            return True

    async def release(
        self, task_id: str, reason: str, robot_id: str | None = None, epoch: int | None = None
    ) -> str | None:
        """End the ACTIVE lease and requeue (or fail after max attempts). Returns the new task status.

        Fencing token is (robot_id, epoch): epochs are per robot, so both must match when given."""
        async with self.engine.begin() as c:
            cond = [assignments.c.task_id == task_id, assignments.c.active]
            if robot_id is not None:
                cond.append(assignments.c.robot_id == robot_id)
            if epoch is not None:
                cond.append(assignments.c.epoch == epoch)
            res = await c.execute(
                update(assignments)
                .where(and_(*cond))
                .values(active=False, ended_at=utcnow(), ended_reason=reason[:32])
                .returning(assignments.c.robot_id, assignments.c.epoch)
            )
            row = res.first()
            if row is None:
                return None
            new_status = case((tasks.c.attempt >= tasks.c.max_attempts, "FAILED"), else_="PENDING")
            res2 = await c.execute(
                update(tasks)
                .where(tasks.c.id == task_id, tasks.c.status.in_(("ASSIGNED", "IN_PROGRESS")))
                .values(
                    status=new_status,
                    robot_id=None,
                    last_error=reason,
                    finished_at=case((tasks.c.attempt >= tasks.c.max_attempts, utcnow()), else_=None),
                )
                .returning(tasks.c.status)
            )
            status: str | None = res2.scalar_one_or_none()
            await c.execute(
                insert(events).values(
                    kind="task_released",
                    task_id=task_id,
                    robot_id=row.robot_id,
                    payload={"epoch": row.epoch, "reason": reason, "status": status},
                )
            )
            return status

    async def cancel(self, task_id: str, actor: str = "operator") -> tuple[bool, Lease | None]:
        """Cancel a non-terminal task; returns (cancelled, lease that was active so the caller can abort it)."""
        async with self.engine.begin() as c:
            res = await c.execute(
                update(tasks)
                .where(tasks.c.id == task_id, tasks.c.status.in_(("PENDING", "ASSIGNED", "IN_PROGRESS")))
                .values(status="CANCELLED", finished_at=utcnow())
                .returning(tasks.c.id)
            )
            if res.scalar_one_or_none() is None:
                return False, None
            res = await c.execute(
                update(assignments)
                .where(assignments.c.task_id == task_id, assignments.c.active)
                .values(active=False, ended_at=utcnow(), ended_reason="cancelled")
                .returning(assignments)
            )
            a = res.mappings().first()
            await c.execute(insert(events).values(kind="task_cancelled", task_id=task_id, actor=actor))
            lease = (
                Lease(a["task_id"], a["robot_id"], a["epoch"], a["cmd_id"], a["acked_at"] is not None, a["expires_at"])
                if a
                else None
            )
            return True, lease

    async def active_leases(self) -> list[Lease]:
        async with self.engine.connect() as c:
            res = await c.execute(select(assignments).where(assignments.c.active))
            return [Lease(r.task_id, r.robot_id, r.epoch, r.cmd_id, r.acked_at is not None, r.expires_at) for r in res]

    async def expired_leases(self) -> list[Lease]:
        async with self.engine.connect() as c:
            res = await c.execute(select(assignments).where(assignments.c.active, assignments.c.expires_at < utcnow()))
            return [Lease(r.task_id, r.robot_id, r.epoch, r.cmd_id, r.acked_at is not None, r.expires_at) for r in res]

    # ---- events / snapshots ---------------------------------------------------------------------------------
    async def append_events(self, rows: Sequence[dict[str, Any]]) -> None:
        if rows:
            async with self.engine.begin() as c:
                await c.execute(insert(events), list(rows))

    async def recent_events(self, robot_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        q = select(events).order_by(events.c.id.desc()).limit(limit)
        if robot_id:
            q = q.where(events.c.robot_id == robot_id)
        async with self.engine.connect() as c:
            return [dict(r) for r in (await c.execute(q)).mappings()]

    async def insert_snapshots(self, rows: Sequence[dict[str, Any]]) -> None:
        if rows:
            async with self.engine.begin() as c:
                await c.execute(pg_insert(robot_snapshots).on_conflict_do_nothing(), list(rows))

    # ---- operator commands ----------------------------------------------------------------------------------
    async def add_operator_command(self, robot_id: str, kind: str, args: dict[str, Any], actor: str) -> int:
        async with self.engine.begin() as c:
            res = await c.execute(
                insert(operator_commands)
                .values(robot_id=robot_id, kind=kind, args=args, created_by=actor)
                .returning(operator_commands.c.id)
            )
            cid = int(res.scalar_one())
            await c.execute(
                insert(events).values(
                    kind=f"operator_{kind}", robot_id=robot_id, actor=actor, payload={"command_id": cid, **args}
                )
            )
            return cid

    async def pending_operator_commands(self, limit: int = 100) -> list[dict[str, Any]]:
        q = (
            select(operator_commands)
            .where(operator_commands.c.status == "PENDING")
            .order_by(operator_commands.c.id)
            .limit(limit)
        )
        async with self.engine.connect() as c:
            return [dict(r) for r in (await c.execute(q)).mappings()]

    async def update_operator_command(
        self, cid: int, status: str, reason: str | None = None, cmd_id: str | None = None
    ) -> None:
        async with self.engine.begin() as c:
            await c.execute(
                update(operator_commands)
                .where(operator_commands.c.id == cid)
                .values(status=status, reason=reason, cmd_id=cmd_id, applied_at=utcnow())
            )

    async def get_operator_command(self, cid: int) -> dict[str, Any] | None:
        async with self.engine.connect() as c:
            r = (await c.execute(select(operator_commands).where(operator_commands.c.id == cid))).mappings().first()
            return dict(r) if r else None

    async def operator_command_by_cmd_id(self, cmd_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as c:
            q = select(operator_commands).where(operator_commands.c.cmd_id == cmd_id)
            r = (await c.execute(q)).mappings().first()
            return dict(r) if r else None
