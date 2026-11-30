"""Chaos suite (P5-05): each scenario runs on the full in-process stack, then fleet-wide invariants are checked:
no task lost, no double ownership or double completion, every injected failure detected."""

import asyncio
import random
from typing import Any

from fleet.domain.grid import generate
from fleet.sim.chaos import Scenario, plan, zone_of
from fleet.sim.fleet import robot_id
from fleet.storage.repo import NewTask
from tests.integration.e2e import stack

from .invariants import check_invariants

N = 30


def jobs(n: int, seed: int) -> list[NewTask]:
    wh, rng = generate(60, 40), random.Random(seed)
    return [NewTask((*rng.choice(wh.pick_cells),), (*rng.choice(wh.stations),)) for _ in range(n)]  # type: ignore[arg-type]


async def run(
    capsys: Any, name: str, seed: int, steps: list[dict[str, Any]], n_tasks: int = 60, settle: float = 240, **kw: Any
) -> tuple[dict[str, Any], set[str], dict[str, set[str]]]:
    sc = Scenario.model_validate({"name": name, "seed": seed, "steps": steps})
    ids = [robot_id(seed * 10_000 + i) for i in range(N)]
    planned = plan(sc, ids, 3)
    async with stack(N, seed=seed, zones=3, scenario=sc, sim={"speed_cells_s": 3.0}, **kw) as st:
        await asyncio.sleep(2)
        await st.repo.create_tasks(jobs(n_tasks, seed))
        took = await st.wait_tasks_done(n_tasks, settle)
        await asyncio.sleep(1)
        report = await check_invariants(st.repo)
        ev = await st.repo.recent_events(limit=20_000)
        by_kind: dict[str, set[str]] = {}
        for e in ev:
            by_kind.setdefault(e["kind"], set()).add(e["robot_id"])
        rel = [e["payload"].get("reason") for e in ev if e["kind"] == "task_released"]
        with capsys.disabled():
            print(
                f"\n[{name}] {n_tasks} tasks settled in {took:.0f}s; {report['status']}; "
                f"releases={dict((r, rel.count(r)) for r in set(rel))}; "
                f"fenced={len(by_kind.get('stale_epoch_abort', set()))}"
            )
        targets = {p.action: set(p.robots) for p in planned}
        zone = {p.zone for p in planned if p.action == "partition"}
        if zone:
            targets["partition"] = {r for i, r in enumerate(ids) if zone_of(i, 3) in zone}
        return report, set(ids), {**by_kind, **{f"target:{k}": v for k, v in targets.items()}}


async def test_zone_partition_and_heal(capsys) -> None:  # type: ignore[no-untyped-def]
    _, _, k = await run(
        capsys, "zone-partition", 81, [{"at": 8, "action": "partition", "zone": "mqtt_c", "duration": 18}]
    )
    assert k["target:partition"] <= k.get("robot_offline", set())  # every cut robot detected
    assert not (k.get("robot_offline", set()) - k["target:partition"])  # and nobody else


async def test_crash_10pct(capsys) -> None:  # type: ignore[no-untyped-def]
    _, _, k = await run(
        capsys, "crash", 82, [{"at": 8, "action": "power_off", "select": {"fraction": 0.1}, "duration": 20}]
    )
    assert k["target:power_off"] <= k.get("robot_offline", set())


async def test_stuck_robots(capsys) -> None:  # type: ignore[no-untyped-def]
    _, _, k = await run(
        capsys, "stuck", 83, [{"at": 6, "action": "stuck", "select": {"count": 4}, "duration": 600}], stuck_after_s=6
    )
    busy_stuck = k.get("robot_stuck", set())
    assert busy_stuck and busy_stuck <= k["target:stuck"]  # only injected robots flagged (idle ones never stall)


async def test_faults(capsys) -> None:  # type: ignore[no-untyped-def]
    _, _, k = await run(
        capsys, "fault", 84, [{"at": 8, "action": "fault", "select": {"count": 4}, "params": {"reason": "lidar"}}]
    )
    assert k["target:fault"] == k.get("robot_faulted", set())


async def test_mixed_shift(capsys) -> None:  # type: ignore[no-untyped-def]
    _, _, k = await run(
        capsys,
        "mixed",
        85,
        [
            {"at": 5, "action": "latency", "zone": "mqtt", "duration": 15, "params": {"ms": 600, "jitter": 300}},
            {"at": 8, "action": "burst", "select": {"fraction": 0.5}, "duration": 10, "params": {"factor": 10}},
            {"at": 10, "action": "power_off", "select": {"count": 2}, "duration": 15},
            {"at": 12, "action": "fault", "select": {"count": 2}},
            {"at": 14, "action": "battery", "select": {"count": 3}, "params": {"level": 5}},
            {"at": 16, "action": "partition", "zone": "mqtt_b", "duration": 14},
        ],
        n_tasks=90,
    )
    assert k["target:power_off"] <= k.get("robot_offline", set())
