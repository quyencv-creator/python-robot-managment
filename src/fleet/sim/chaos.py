"""Chaos scenarios (ARCHITECTURE §7.5, PS-14): seeded, reproducible fault injection.

A scenario is YAML::

    name: zone-partition
    seed: 7
    steps:
      - {at: 20, action: partition, zone: mqtt_b, duration: 20}
      - {at: 30, action: power_off, select: {fraction: 0.05}, duration: 15}

``plan()`` turns it into concrete steps (which robots, when) using only the seed and the full robot id list, so
every simulator shard computes the same plan and applies the part that concerns its own robots. Network actions
(Toxiproxy) are applied by one shard only.
"""

import asyncio
import contextlib
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

from fleet.observability.logging import get_logger
from fleet.sim.runner import RobotRunner

log = get_logger("chaos")

NETWORK = ("latency", "partition", "bandwidth")
ROBOT = ("power_off", "mute", "stuck", "fault", "battery", "burst")
Action = Literal[
    "latency", "partition", "bandwidth", "power_off", "mute", "stuck", "fault", "battery", "burst", "task_flood"
]


class Select(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fraction: float | None = Field(None, gt=0, le=1)
    count: int | None = Field(None, ge=1)
    ids: list[str] | None = None
    zone: str | None = None


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: float = Field(ge=0)
    action: Action
    duration: float | None = Field(None, gt=0)
    zone: str = "mqtt"  # network actions: which Toxiproxy proxy
    select: Select = Field(default_factory=Select)
    params: dict[str, Any] = Field(default_factory=dict)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    seed: int = 0
    steps: list[Step]

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        return cls.model_validate(yaml.safe_load(Path(path).read_text()))


@dataclass(frozen=True, slots=True)
class Planned:
    at: float
    action: str
    robots: tuple[str, ...]
    zone: str
    duration: float | None
    params: dict[str, Any] = field(default_factory=dict, hash=False, compare=True)


ZONES = ("mqtt", "mqtt_b", "mqtt_c")


def zone_of(index: int, n_zones: int) -> str:
    return ZONES[index % n_zones]


def plan(sc: Scenario, robot_ids: Sequence[str], n_zones: int = 1) -> list[Planned]:
    rng = random.Random(sc.seed)
    out = []
    for st in sorted(sc.steps, key=lambda s: s.at):
        robots: tuple[str, ...] = ()
        if st.action in ROBOT:
            pool = list(robot_ids)
            if st.select.zone:
                pool = [r for i, r in enumerate(robot_ids) if zone_of(i, n_zones) == st.select.zone]
            if st.select.ids:
                pool = [r for r in pool if r in set(st.select.ids)]
            k = len(pool)
            if st.select.fraction:
                k = max(1, round(len(pool) * st.select.fraction))
            if st.select.count:
                k = min(len(pool), st.select.count)
            robots = tuple(sorted(rng.sample(pool, k)))
        out.append(Planned(st.at, st.action, robots, st.zone, st.duration, dict(st.params)))
    return out


class ChaosRunner:
    def __init__(
        self,
        steps: Sequence[Planned],
        runners: Sequence[RobotRunner],
        toxiproxy_url: str | None,
        api_url: str | None = None,
        network_owner: bool = True,
    ) -> None:
        self.steps, self.toxi, self.api = list(steps), toxiproxy_url, api_url
        self.by_id = {r.brain.robot_id: r for r in runners}
        self.network_owner = network_owner
        self.timeline: list[tuple[float, str, int, str]] = []
        self._reverts: list[asyncio.Task[None]] = []
        self._active_toxics: dict[tuple[str, str], None] = {}  # (zone, name) still installed

    async def run(self) -> None:
        t0 = time.monotonic()
        try:
            for st in self.steps:
                await asyncio.sleep(max(0.0, st.at - (time.monotonic() - t0)))
                mine = [self.by_id[r] for r in st.robots if r in self.by_id]
                await self._apply(st, mine)
                self.timeline.append((round(time.monotonic() - t0, 1), st.action, len(mine), st.zone))
                log.info("chaos_step", action=st.action, robots=len(mine), zone=st.zone, duration=st.duration)
            await asyncio.gather(*self._reverts)
        finally:
            for t in self._reverts:
                t.cancel()
            # never leave the network broken behind us (a cancelled run used to strand toxics)
            for zone, name in list(self._active_toxics):
                with contextlib.suppress(httpx.HTTPError):
                    await self._toxic_off(zone, [name])

    def _later(self, delay: float | None, fn: Any) -> None:
        if delay is None:
            return

        async def go() -> None:
            await asyncio.sleep(delay)
            await fn()

        self._reverts.append(asyncio.create_task(go()))

    async def _apply(self, st: Planned, mine: list[RobotRunner]) -> None:
        now = time.time()
        match st.action:
            case "latency" | "partition" | "bandwidth":
                if self.network_owner and self.toxi:
                    names = await self._toxic_on(st)
                    self._later(st.duration, lambda: self._toxic_off(st.zone, names))
            case "power_off":
                for r in mine:
                    r.power_off(st.duration or 3600)
            case "mute":
                for r in mine:
                    r.mute = True

                async def unmute() -> None:
                    for r in mine:
                        r.mute = False

                self._later(st.duration, unmute)
            case "stuck":
                for r in mine:
                    r.brain.stuck = True

                async def unstick() -> None:
                    for r in mine:
                        r.brain.stuck = False

                self._later(st.duration, unstick)
            case "fault":
                for r in mine:
                    if r.brain.state.value not in ("FAULTED", "MAINTENANCE"):
                        r.outbox.extend(r.brain.inject_fault(str(st.params.get("reason", "chaos_fault")), now))
            case "battery":
                for r in mine:
                    r.brain.battery = float(st.params.get("level", 5))
            case "burst":
                factor = float(st.params.get("factor", 10))
                for r in mine:
                    r.brain.params.heartbeat_s /= factor
                    r.brain.params.idle_heartbeat_s /= factor

                async def calm() -> None:
                    for r in mine:
                        r.brain.params.heartbeat_s *= factor
                        r.brain.params.idle_heartbeat_s *= factor

                self._later(st.duration, calm)
            case "task_flood":
                if self.network_owner and self.api:
                    async with httpx.AsyncClient(timeout=30) as c:
                        await c.post(
                            f"{self.api}/api/tasks/generate",
                            json={"count": int(st.params.get("count", 1000)), "seed": st.params.get("seed")},
                        )

    async def _toxic_on(self, st: Planned) -> list[str]:
        p = st.params
        specs: list[dict[str, Any]]
        if st.action == "latency":
            specs = [
                {
                    "type": "latency",
                    "stream": "downstream",
                    "attributes": {"latency": int(p.get("ms", 1000)), "jitter": int(p.get("jitter", 0))},
                }
            ]
        elif st.action == "bandwidth":
            specs = [
                {"type": "bandwidth", "stream": s, "attributes": {"rate": int(p.get("kbps", 64))}}
                for s in ("upstream", "downstream")
            ]
        else:  # partition: blackhole without closing TCP, like a dead link
            specs = [{"type": "timeout", "stream": s, "attributes": {"timeout": 0}} for s in ("upstream", "downstream")]
        names = []
        async with httpx.AsyncClient(base_url=str(self.toxi)) as c:
            for i, spec in enumerate(specs):
                name = f"chaos-{st.action}-{i}-{int(st.at)}"
                r = await c.post(f"/proxies/{st.zone}/toxics", json={"name": name, **spec})
                r.raise_for_status()
                names.append(name)
                self._active_toxics[(st.zone, name)] = None
        return names

    async def _toxic_off(self, zone: str, names: list[str]) -> None:
        async with httpx.AsyncClient(base_url=str(self.toxi)) as c:
            for n in names:
                await c.delete(f"/proxies/{zone}/toxics/{n}")
                self._active_toxics.pop((zone, n), None)
