"""Chaos engine against the real stack (P5-01): zone partition hits exactly one zone; robot faults land."""

import asyncio

from fleet.sim.chaos import Scenario, zone_of

from .e2e import stack

SCENARIO = Scenario.model_validate(
    {
        "name": "t",
        "seed": 5,
        "steps": [
            {"at": 2, "action": "partition", "zone": "mqtt_b", "duration": 14},
            {"at": 3, "action": "fault", "select": {"zone": "mqtt", "count": 2}, "params": {"reason": "chaos"}},
            {"at": 3, "action": "battery", "select": {"zone": "mqtt_c", "count": 2}, "params": {"level": 4}},
        ],
    }
)


async def test_zone_partition_hits_only_that_zone_and_heals(capsys) -> None:  # type: ignore[no-untyped-def]
    base = 51 * 10_000
    ids = [f"r{base + i:05d}" for i in range(15)]
    zone_b = {r for i, r in enumerate(ids) if zone_of(i, 3) == "mqtt_b"}
    async with stack(15, seed=51, zones=3, scenario=SCENARIO) as st:
        await asyncio.sleep(16)
        events = await st.repo.recent_events(limit=500)
        offline = {e["robot_id"] for e in events if e["kind"] == "robot_offline"}
        faulted = {e["robot_id"] for e in events if e["kind"] == "robot_faulted"}
        charging = {r.brain.robot_id for r in st.runners if r.brain.state.value == "CHARGING"}
        for _ in range(300):  # heal + reconnect backoff
            back = {r.robot_id for r in st.fs.registry.robots.values() if r.liveness.value == "ONLINE"}
            if zone_b <= back:
                break
            await asyncio.sleep(0.1)
        with capsys.disabled():
            print(f"\nzone_b={len(zone_b)} offline={len(offline)} faulted={len(faulted)} charging={len(charging)}")
        assert offline == zone_b  # exactly the partitioned zone, nobody else
        assert len(faulted) == 2 and all(ids.index(r) % 3 == 0 for r in faulted)
        assert len(charging) >= 2
        assert zone_b <= back
