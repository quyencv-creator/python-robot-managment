"""Run many virtual robots: one asyncio loop per process, robots sharded across processes (PS-13)."""

import argparse
import asyncio
import multiprocessing as mp
import os
import random
import resource
import signal
import time
from dataclasses import dataclass

from fleet.config import get_settings
from fleet.domain.grid import Warehouse, generate, random_free
from fleet.messaging.auth import robot_password
from fleet.observability.logging import configure_logging, get_logger
from fleet.sim.brain import RobotBrain, RobotParams
from fleet.sim.chaos import ChaosRunner, Scenario, plan
from fleet.sim.runner import RobotRunner


def robot_id(i: int) -> str:
    return f"r{i:05d}"


def parse_range(spec: str) -> range:
    lo, _, hi = spec.partition("-")
    return range(int(lo), int(hi or lo) + 1)


@dataclass(slots=True)
class SimConfig:
    ids: range
    seed: int = 42
    host: str = "127.0.0.1"
    port: int = 21883
    tick_s: float = 0.25
    width: int = 200
    height: int = 100
    ramp_s: float = 5.0  # spread initial connects to avoid a connect storm
    speed_cells_s: float = 2.0
    ports: tuple[int, ...] = ()  # one Toxiproxy port per network zone; robot k of all_ids → ports[k % n]
    all_ids: range | None = None  # the whole fleet (for zones and chaos plans); defaults to ids
    scenario: Scenario | None = None
    toxiproxy_url: str | None = None
    api_url: str | None = None
    network_owner: bool = True  # exactly one shard applies network-level chaos
    idle_heartbeat_s: float = 1.0
    robot_secret: str | None = None  # set → robots authenticate on the secure listener (D-20)


def build_robots(cfg: SimConfig, wh: Warehouse) -> list[RobotBrain]:
    out = []
    for i in cfg.ids:
        rng = random.Random(cfg.seed * 1_000_003 + i)  # per-robot determinism, independent of sharding
        out.append(
            RobotBrain(
                robot_id(i),
                wh,
                random_free(wh, rng),
                battery=rng.uniform(40, 100),
                params=RobotParams(speed_cells_s=cfg.speed_cells_s, idle_heartbeat_s=cfg.idle_heartbeat_s),
            )
        )
    return out


async def run_shard(
    cfg: SimConfig, stop: asyncio.Event | None = None, runners_out: list[RobotRunner] | None = None
) -> list[RobotRunner]:
    wh = generate(cfg.width, cfg.height)
    all_ids = cfg.all_ids or cfg.ids
    ports = cfg.ports or (cfg.port,)
    first = all_ids.start

    def port_of(rid: str) -> int:
        return ports[(int(rid[1:]) - first) % len(ports)]

    runners = [
        RobotRunner(
            b,
            cfg.host,
            port_of(b.robot_id),
            tick_s=cfg.tick_s,
            rng=random.Random(cfg.seed + k),
            password=robot_password(cfg.robot_secret, b.robot_id) if cfg.robot_secret else None,
        )
        for k, b in enumerate(build_robots(cfg, wh))
    ]
    if runners_out is not None:
        runners_out.extend(runners)
    log = get_logger("sim")
    rng = random.Random(cfg.seed)

    async def start(r: RobotRunner) -> None:
        await asyncio.sleep(rng.uniform(0, cfg.ramp_s))
        await r.run()

    tasks = [asyncio.create_task(start(r)) for r in runners]
    if cfg.scenario is not None:
        steps = plan(cfg.scenario, [robot_id(i) for i in all_ids], len(ports))
        chaos = ChaosRunner(steps, runners, cfg.toxiproxy_url, cfg.api_url, cfg.network_owner)

        async def run_chaos() -> None:
            await asyncio.sleep(cfg.ramp_s)
            await chaos.run()

        tasks.append(asyncio.create_task(run_chaos()))
    stop = stop or asyncio.Event()
    t0 = time.time()
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), 10)
        except TimeoutError:
            ru = resource.getrusage(resource.RUSAGE_SELF)
            log.info(
                "sim_stats",
                robots=len(runners),
                connected=sum(r.connected.is_set() for r in runners),
                cpu_s=round(ru.ru_utime + ru.ru_stime, 1),
                wall_s=round(time.time() - t0, 1),
                rss_mb=round(ru.ru_maxrss / 1024, 1),
            )
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    return runners


def _proc_main(cfg: SimConfig, parent_pid: int) -> None:
    configure_logging("sim", json=True)
    stop = asyncio.Event()

    async def orphan_watch() -> None:
        # if the parent dies without cleaning up (SIGKILL), shards must not live on as duplicate robots (PS-15)
        while os.getppid() == parent_pid:  # noqa: ASYNC110 — polling the OS, no event to wait on
            await asyncio.sleep(1)
        stop.set()

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        watch = asyncio.create_task(orphan_watch())
        await run_shard(cfg, stop)
        watch.cancel()

    asyncio.run(main())


def main(argv: list[str] | None = None) -> None:
    s = get_settings()
    p = argparse.ArgumentParser("fleet-sim", description="Run N virtual warehouse robots")
    p.add_argument("--robots", default="0-999", help="id range, e.g. 0-999")
    p.add_argument("--procs", type=int, default=max(1, min(4, mp.cpu_count())))
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--host", default=s.mqtt_host)
    p.add_argument("--port", type=int, default=s.mqtt_robot_port)
    p.add_argument("--speed", type=float, default=2.0, help="cells per second")
    p.add_argument("--ports", default=None, help="comma-separated Toxiproxy ports = network zones (default: --port)")
    p.add_argument("--idle-heartbeat", type=float, default=1.0, help="heartbeat interval for idle robots (s)")
    p.add_argument("--scenario", default=None, help="chaos scenario YAML")
    p.add_argument("--secure", action="store_true", help="authenticate on the secure listener (FLEET_ROBOT_SECRET)")
    p.add_argument("--api", default=f"http://127.0.0.1:{s.api_port}")
    a = p.parse_args(argv)
    ids = parse_range(a.robots)
    n = a.procs
    shards = [ids[k::n] for k in range(n)]
    ports = tuple(int(x) for x in a.ports.split(",")) if a.ports else (a.port,)
    scenario = Scenario.load(a.scenario) if a.scenario else None
    cfgs = [
        SimConfig(
            ids=sh,
            seed=a.seed,
            host=a.host,
            port=a.port,
            speed_cells_s=a.speed,
            ports=ports,
            all_ids=ids,
            scenario=scenario,
            toxiproxy_url=s.toxiproxy_api,
            api_url=a.api,
            network_owner=(k == 0),
            idle_heartbeat_s=a.idle_heartbeat,
            robot_secret=s.robot_secret if a.secure else None,
        )
        for k, sh in enumerate(shards)
        if len(sh)
    ]
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_proc_main, args=(c, os.getpid()), name=f"sim-{k}") for k, c in enumerate(cfgs)]

    def shutdown(signum: int, _frame: object) -> None:
        for pr in procs:
            if pr.is_alive():
                pr.terminate()  # SIGTERM → shard sets stop and closes its robots

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    for pr in procs:
        pr.start()
    for pr in procs:
        pr.join()
