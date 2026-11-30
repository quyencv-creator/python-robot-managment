"""Repository + schema invariants against real Postgres (P3-04)."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from fleet.storage.db import make_engine
from fleet.storage.repo import NewTask, Repo
from fleet.storage.schema import assignments, metadata

DSN = "postgresql+asyncpg://fleet:fleet@127.0.0.1:15432/fleet"


@pytest.fixture
async def repo() -> AsyncIterator[Repo]:
    """Fresh schema per test in a private Postgres schema, so tests never touch each other's rows."""
    schema = f"t_{uuid.uuid4().hex[:8]}"
    eng = make_engine(DSN)
    async with eng.begin() as c:
        await c.execute(sa.text(f"create schema {schema}"))
    eng2 = make_engine(DSN).execution_options(schema_translate_map={None: schema})
    async with eng2.begin() as c:
        await c.run_sync(metadata.create_all)
    r = Repo(eng2)
    await r.ensure_robots([f"r{i}" for i in range(5)])
    yield r
    await eng2.dispose()
    async with eng.begin() as c:
        await c.execute(sa.text(f"drop schema {schema} cascade"))
    await eng.dispose()


async def test_task_lifecycle(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))])
    a = await repo.assign(tid, "r0", 5)
    assert a is not None and a.epoch == 1 and a.attempt == 1
    assert (await repo.get_task(tid))["status"] == "ASSIGNED"  # type: ignore[index]
    assert await repo.mark_started(tid, "r0", a.epoch, 60)
    assert (await repo.get_task(tid))["status"] == "IN_PROGRESS"  # type: ignore[index]
    assert not await repo.complete(tid, "r0", a.epoch - 1)  # stale epoch cannot complete
    assert await repo.complete(tid, "r0", a.epoch)
    assert (await repo.get_task(tid))["status"] == "COMPLETED"  # type: ignore[index]
    assert not await repo.complete(tid, "r0", a.epoch)  # idempotent


async def test_db_rejects_two_active_leases(repo: Repo) -> None:
    t1, t2 = await repo.create_tasks([NewTask((1, 1), (2, 2)), NewTask((3, 3), (4, 4))])
    assert await repo.assign(t1, "r1", 5) is not None
    assert await repo.assign(t2, "r1", 5) is None  # robot busy → unique index
    # direct insert bypassing the repo also fails: the invariant lives in the database
    with pytest.raises(IntegrityError):
        async with repo.engine.begin() as c:
            await c.execute(
                sa.insert(assignments).values(task_id=t1, robot_id="r2", epoch=9, cmd_id="x", expires_at=sa.func.now())
            )


async def test_concurrent_assign_same_task_exactly_one_wins(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))])
    results = await asyncio.gather(*(repo.assign(tid, f"r{i}", 5) for i in range(5)))
    assert sum(r is not None for r in results) == 1


async def test_release_requeues_then_fails(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))], max_attempts=2)
    a1 = await repo.assign(tid, "r0", 5)
    assert a1 and await repo.release(tid, "robot_offline", "r0", a1.epoch) == "PENDING"
    assert await repo.release(tid, "again") is None  # nothing active any more
    a2 = await repo.assign(tid, "r1", 5)
    assert a2 and a2.attempt == 2 and a2.epoch == 1  # epochs are per robot
    assert await repo.release(tid, "robot_faulted") == "FAILED"
    assert await repo.assign(tid, "r2", 5) is None


async def test_stale_release_does_not_touch_new_lease(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))])
    a1 = await repo.assign(tid, "r0", 5)
    assert a1 and await repo.release(tid, "offline", "r0", a1.epoch) == "PENDING"
    a2 = await repo.assign(tid, "r1", 5)
    assert a2
    assert await repo.release(tid, "late_event", "r0", a1.epoch) is None  # old (robot, epoch): ignored
    assert (await repo.get_task(tid))["status"] == "ASSIGNED"  # type: ignore[index]


async def test_expired_and_renew(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))])
    a = await repo.assign(tid, "r0", 0.0)
    assert a
    await asyncio.sleep(0.05)
    assert [lease.task_id for lease in await repo.expired_leases()] == [tid]
    assert await repo.renew([("r0", tid, a.epoch)], 30) == 0  # not acked → heartbeat must not renew
    await repo.mark_started(tid, "r0", a.epoch, 30)
    assert await repo.expired_leases() == []
    assert await repo.renew([("r0", tid, a.epoch)], 30) == 1


async def test_cancel_returns_lease_and_audits(repo: Repo) -> None:
    [tid] = await repo.create_tasks([NewTask((1, 1), (2, 2))])
    a = await repo.assign(tid, "r3", 5)
    ok, lease = await repo.cancel(tid)
    assert ok and lease and lease.robot_id == "r3" and lease.epoch == a.epoch  # type: ignore[union-attr]
    assert (await repo.cancel(tid)) == (False, None)
    kinds = [e["kind"] for e in await repo.recent_events()]
    assert {"task_created", "task_assigned", "task_cancelled"} <= set(kinds)
