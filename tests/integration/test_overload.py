"""10x telemetry burst: commands still flow fast, idle telemetry is shed, liveness stays correct (P5-02, PS-05)."""

import asyncio
import random

from prometheus_client import REGISTRY

from fleet.domain.grid import generate
from fleet.sim.chaos import Scenario
from fleet.storage.repo import NewTask

from .e2e import stack


def hist(name: str) -> dict[float, float]:
    out = {}
    for metric in REGISTRY.collect():
        for smp in metric.samples:
            if smp.name == f"{name}_bucket":
                out[float(smp.labels["le"])] = smp.value
    return out


def p95(before: dict[float, float], after: dict[float, float]) -> float:
    d = {k: after[k] - before.get(k, 0) for k in after}
    total = d[float("inf")]
    for le in sorted(d):
        if d[le] >= 0.95 * total:
            return le
    return float("inf")


def counter(name: str) -> float:
    return sum(s.value for m in REGISTRY.collect() for s in m.samples if s.name == name)


async def test_burst_keeps_commands_fast_and_sheds_idle(capsys) -> None:  # type: ignore[no-untyped-def]
    sc = Scenario.model_validate(
        {
            "name": "burst",
            "seed": 1,
            "steps": [
                {"at": 6, "action": "burst", "select": {"fraction": 1.0}, "duration": 20, "params": {"factor": 10}}
            ],
        }
    )
    async with stack(300, seed=61, scenario=sc, ingest_high_water=50) as st:
        await asyncio.sleep(6.5)  # ramp + burst starts
        ack0, shed0, msgs0 = (
            hist("sched_cmd_ack_seconds"),
            counter("fleet_telemetry_shed_total"),
            counter("fleet_telemetry_msgs_total"),
        )
        wh, rng = generate(60, 40), random.Random(9)
        await st.repo.create_tasks(
            [
                NewTask((*rng.choice(wh.pick_cells),), (*rng.choice(wh.stations),))  # type: ignore[arg-type]
                for _ in range(400)
            ]
        )
        await asyncio.sleep(15)
        ack1, shed1, msgs1 = (
            hist("sched_cmd_ack_seconds"),
            counter("fleet_telemetry_shed_total"),
            counter("fleet_telemetry_msgs_total"),
        )
        n_acks = ack1[float("inf")] - ack0.get(float("inf"), 0)
        offline = [e for e in await st.repo.recent_events(limit=2000) if e["kind"] == "robot_offline"]
        with capsys.disabled():
            print(
                f"\nburst 15 s: processed {(msgs1 - msgs0) / 15:.0f} msg/s, shed {(shed1 - shed0) / 15:.0f} msg/s, "
                f"acks={n_acks:.0f}, cmd→ack p95 ≤ {p95(ack0, ack1)} s, false OFFLINE={len(offline)}"
            )
        assert n_acks > 50
        assert p95(ack0, ack1) <= 0.5
        assert shed1 > shed0
        assert offline == []
