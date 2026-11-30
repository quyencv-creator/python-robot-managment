"""End-to-end over MQTT: simulator ↔ Fleet State ↔ scheduler ↔ Postgres (P4-02, P4-03)."""

import asyncio
import random

import sqlalchemy as sa

from fleet.domain.grid import generate
from fleet.storage.repo import NewTask
from fleet.storage.schema import assignments

from .e2e import stack


def jobs(n: int, seed: int) -> list[NewTask]:
    wh, rng = generate(60, 40), random.Random(seed)
    return [NewTask(tuple(rng.choice(wh.pick_cells)), tuple(rng.choice(wh.stations))) for _ in range(n)]  # type: ignore[arg-type]


async def wait_for(pred, limit: float) -> None:  # type: ignore[no-untyped-def]
    for _ in range(int(limit * 10)):
        if await pred():
            return
        await asyncio.sleep(0.1)
    raise TimeoutError


async def test_all_tasks_complete(capsys) -> None:  # type: ignore[no-untyped-def]
    async with stack(40, seed=21) as st:
        await st.repo.create_tasks(jobs(160, 1))
        took = await st.wait_tasks_done(160, 120)
        c = await st.counts()
        async with st.repo.engine.connect() as conn:
            done = (
                await conn.execute(
                    sa.select(sa.func.count()).select_from(assignments).where(assignments.c.ended_reason == "completed")
                )
            ).scalar()
        with capsys.disabled():
            print(f"\n160 tasks / 40 robots done in {took:.1f}s: {c}; completed leases={done}")
        assert c == {"COMPLETED": 160} and done == 160  # exactly one completing lease per task


async def test_robot_dies_mid_task_task_reassigned_and_fenced_on_return(capsys) -> None:  # type: ignore[no-untyped-def]
    async with stack(12, seed=22) as st:
        await wait_for(lambda: _n_online(st, 12), 10)
        ids = await st.repo.create_tasks(jobs(6, 2))

        async def busy() -> bool:
            return len([lz for lz in await st.repo.active_leases() if lz.acked]) >= 3

        await wait_for(busy, 20)
        victims = {lz.robot_id: lz for lz in (await st.repo.active_leases()) if lz.acked}
        victim_id, lease = next(iter(victims.items()))
        runner = next(r for r in st.runners if r.brain.robot_id == victim_id)
        runner.power_off(14)  # > OFFLINE threshold: the task must move on without it
        took = await st.wait_tasks_done(6, 90)
        t = await st.repo.get_task(lease.task_id)
        assert t and t["status"] == "COMPLETED" and t["attempt"] >= 2 and t["robot_id"] != victim_id
        # victim comes back still holding the task with its old epoch → told to abort, never completes it
        await wait_for(lambda: _brain_idle(runner), 30)
        ev = [e["kind"] for e in await st.repo.recent_events(victim_id, 200)]
        with capsys.disabled():
            print(
                f"\nvictim {victim_id} task {lease.task_id} attempt={t['attempt']} all done in {took:.1f}s; "
                f"victim events: {sorted(set(ev))}"
            )
        assert "robot_offline" in ev and "task_released" in ev
        assert runner.brain.task is None
        c = await st.counts()
        assert c == {"COMPLETED": 6}, (c, ids)


async def _n_online(st, n: int) -> bool:  # type: ignore[no-untyped-def]
    return sum(r.liveness.value == "ONLINE" for r in st.fs.registry.robots.values()) >= n


async def _brain_idle(runner) -> bool:  # type: ignore[no-untyped-def]
    return runner.connected.is_set() and runner.brain.task is None
