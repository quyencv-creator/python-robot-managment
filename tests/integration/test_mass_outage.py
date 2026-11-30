"""Mass outage → DEGRADED, zero reassignments, spread-out reconnects, everything completes (P5-04, PS-07, PS-08)."""

import asyncio
import random
import subprocess

from fleet.domain.grid import generate
from fleet.sim.chaos import Scenario
from fleet.storage.repo import NewTask

from .e2e import stack

BAD_RELEASES = ("robot_offline", "lease_expired", "ack_timeout")


def jobs(n: int) -> list[NewTask]:
    wh, rng = generate(60, 40), random.Random(5)
    return [NewTask((*rng.choice(wh.pick_cells),), (*rng.choice(wh.stations),)) for _ in range(n)]  # type: ignore[arg-type]


async def outage_report(st, t_heal: float) -> tuple[list[str], list[str], float]:  # type: ignore[no-untyped-def]
    ev = await st.repo.recent_events(limit=5000)
    kinds = [e["kind"] for e in ev]
    bad = [
        e["payload"].get("reason")
        for e in ev
        if e["kind"] == "task_released" and e["payload"].get("reason") in BAD_RELEASES
    ]
    back = sorted(e["ts"].timestamp() for e in ev if e["kind"] == "robot_online" and e["ts"].timestamp() > t_heal)
    spread = (back[int(len(back) * 0.9)] - back[int(len(back) * 0.1)]) if len(back) > 10 else 0.0
    return kinds, bad, spread


async def test_network_wide_partition_degraded_no_storm(capsys) -> None:  # type: ignore[no-untyped-def]
    sc = Scenario.load("scenarios/broker-outage.yaml")  # all three zones blackholed 25 s from t=15
    async with stack(30, seed=71, zones=3, scenario=sc, sim={"speed_cells_s": 1.0}) as st:
        await asyncio.sleep(3)
        await st.repo.create_tasks(jobs(30))
        await asyncio.sleep(13 + 25)  # through the outage
        import time as _t

        heal_wall = _t.time()
        took = await st.wait_tasks_done(30, 180)
        kinds, bad, spread = await outage_report(st, heal_wall)
        with capsys.disabled():
            print(
                f"\npartition: degraded={kinds.count('robot_degraded')} recovered={kinds.count('robot_recovered')} "
                f"bad releases={bad} reconnect p10-p90 spread={spread:.1f}s, all done {took:.0f}s after heal"
            )
        assert kinds.count("robot_degraded") >= 1 and kinds.count("robot_recovered") >= 1
        assert bad == []
        assert await st.counts() == {"COMPLETED": 30}


async def test_broker_restart_no_reassignment(capsys) -> None:  # type: ignore[no-untyped-def]
    async with stack(30, seed=72, zones=3, sim={"speed_cells_s": 1.0}) as st:
        await asyncio.sleep(3)
        await st.repo.create_tasks(jobs(30))
        await asyncio.sleep(8)
        await asyncio.to_thread(subprocess.run, ["docker", "stop", "-t", "0", "fleet-mosquitto-1"], check=True)
        await asyncio.sleep(20)
        import time as _t

        heal_wall = _t.time()
        await asyncio.to_thread(subprocess.run, ["docker", "start", "fleet-mosquitto-1"], check=True)
        took = await st.wait_tasks_done(30, 240)
        kinds, bad, spread = await outage_report(st, heal_wall)
        with capsys.disabled():
            print(
                f"\nbroker restart: degraded={kinds.count('robot_degraded')} bad releases={bad} "
                f"reconnect p10-p90 spread={spread:.1f}s, all done {took:.0f}s after restart"
            )
        assert bad == []
        assert await st.counts() == {"COMPLETED": 30}
        assert spread >= 2.0  # robots did not reconnect as one herd
