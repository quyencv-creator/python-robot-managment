"""Full in-process stack for end-to-end tests: Fleet State (+HTTP), scheduler(s), simulated robots."""

import asyncio
import contextlib
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import uvicorn

from fleet.config import Settings
from fleet.fleet_state.service import FleetStateService
from fleet.scheduler.service import SchedulerService
from fleet.sim.chaos import Scenario
from fleet.sim.fleet import SimConfig, run_shard
from fleet.sim.runner import RobotRunner
from fleet.storage.repo import Repo

from .conftest import MQTT_HOST, MQTT_PORT, MQTT_PROXY_PORT, TOXIPROXY_API
from .pgfixture import private_repo

PROXY_PORTS = (MQTT_PROXY_PORT, MQTT_PROXY_PORT + 1, MQTT_PROXY_PORT + 2)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class Stack:
    s: Settings
    repo: Repo
    fs: FleetStateService
    schedulers: list[SchedulerService]
    runners: list[RobotRunner] = field(default_factory=list)
    tasks: dict[str, asyncio.Task[Any]] = field(default_factory=dict)

    async def counts(self) -> dict[str, int]:
        return await self.repo.task_counts()

    async def wait_tasks_done(self, total: int, limit: float) -> float:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        while True:
            c = await self.counts()
            if c.get("COMPLETED", 0) + c.get("FAILED", 0) + c.get("CANCELLED", 0) >= total:
                return loop.time() - t0
            if loop.time() - t0 > limit:
                raise TimeoutError(f"not done after {limit}s: {c}")
            await asyncio.sleep(0.5)


@contextlib.asynccontextmanager
async def stack(
    n_robots: int,
    seed: int,
    n_schedulers: int = 1,
    zones: int = 1,
    scenario: Scenario | None = None,
    sim: dict[str, Any] | None = None,
    **overrides: Any,
) -> AsyncIterator[Stack]:
    base = seed * 10_000
    ids = range(base, base + n_robots)
    async with httpx.AsyncClient() as c:
        await c.post(f"{TOXIPROXY_API}/reset")  # clean network: no toxics left by an earlier interrupted run
    async with private_repo() as repo:
        s = Settings(
            mqtt_host=MQTT_HOST,
            mqtt_port=MQTT_PORT,
            fleet_state_http_port=free_port(),
            map_width=60,
            map_height=40,
            **overrides,
        )
        fs = FleetStateService(s)
        server = uvicorn.Server(
            uvicorn.Config(fs.http_app(), host="127.0.0.1", port=s.fleet_state_http_port, log_level="warning")
        )
        scheds = [SchedulerService(s, repo.engine, name=f"sched-{seed}-{k}") for k in range(n_schedulers)]
        st = Stack(s, repo, fs, scheds)
        st.tasks["fs_mqtt"] = asyncio.create_task(fs.run_mqtt())
        st.tasks["fs_live"] = asyncio.create_task(fs.run_liveness())
        st.tasks["fs_http"] = asyncio.create_task(server.serve())
        await asyncio.wait_for(fs.ready.wait(), 5)
        for k, sc in enumerate(scheds):
            st.tasks[f"sched{k}"] = asyncio.create_task(sc.run())
        stop = asyncio.Event()
        sim_kw: dict[str, Any] = {"ramp_s": 0.5, "speed_cells_s": 8, "tick_s": 0.1, **(sim or {})}
        cfg = SimConfig(
            ids=ids,
            seed=seed,
            host=MQTT_HOST,
            port=MQTT_PROXY_PORT,
            width=60,
            height=40,
            ports=PROXY_PORTS[:zones],
            scenario=scenario,
            toxiproxy_url=TOXIPROXY_API,
            **sim_kw,
        )
        st.tasks["sim"] = asyncio.create_task(run_shard(cfg, stop, st.runners))
        try:
            yield st
        finally:
            stop.set()
            server.should_exit = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(st.tasks.pop("sim"), 10)
            for t in st.tasks.values():
                t.cancel()
            await asyncio.gather(*st.tasks.values(), return_exceptions=True)
