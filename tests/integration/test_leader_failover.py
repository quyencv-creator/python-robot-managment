"""Two schedulers, one advisory lock: never two leaders; standby takes over (P4-05, PS-06)."""

import asyncio
import random

from fleet.domain.grid import generate
from fleet.storage.repo import NewTask

from .e2e import stack


async def test_failover_and_single_leader(capsys) -> None:  # type: ignore[no-untyped-def]
    async with stack(10, seed=31, n_schedulers=2) as st:
        a, b = st.schedulers
        samples: list[int] = []

        async def sample() -> None:
            while True:
                samples.append(a.is_leader.is_set() + b.is_leader.is_set())
                await asyncio.sleep(0.05)

        sampler = asyncio.create_task(sample())
        await asyncio.wait_for(
            asyncio.wait(
                [asyncio.create_task(a.is_leader.wait()), asyncio.create_task(b.is_leader.wait())],
                return_when=asyncio.FIRST_COMPLETED,
            ),
            10,
        )
        leader, standby = (a, b) if a.is_leader.is_set() else (b, a)
        leader_key = next(k for k, s in enumerate(st.schedulers) if s is leader)
        wh, rng = generate(60, 40), random.Random(3)

        def mk(n: int) -> list[NewTask]:
            return [NewTask((*rng.choice(wh.pick_cells),), (*rng.choice(wh.stations),)) for _ in range(n)]  # type: ignore[arg-type]

        await st.repo.create_tasks(mk(20))
        await asyncio.sleep(3)
        # kill the leader process (its DB session dies → Postgres frees the lock)
        loop = asyncio.get_running_loop()
        t_kill = loop.time()
        st.tasks[f"sched{leader_key}"].cancel()
        await asyncio.wait_for(standby.is_leader.wait(), 10)
        takeover = loop.time() - t_kill
        await st.repo.create_tasks(mk(20))
        took = await st.wait_tasks_done(40, 90)
        sampler.cancel()
        with capsys.disabled():
            print(
                f"\nstandby took over in {takeover:.2f}s; 40 tasks done {took:.1f}s after; "
                f"max simultaneous leaders={max(samples)} over {len(samples)} samples"
            )
        assert takeover <= 5
        assert max(samples) == 1
        assert await st.counts() == {"COMPLETED": 40}
