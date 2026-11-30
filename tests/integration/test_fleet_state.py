"""Fleet State against a real broker + simulated robots (P3-01, P3-02)."""

import asyncio
import contextlib
import time
import uuid
from collections.abc import AsyncIterator

import aiomqtt
import httpx

from fleet.config import Settings
from fleet.fleet_state.service import FleetStateService
from fleet.messaging import topics
from fleet.messaging.schemas import EventKind, FleetEvent
from fleet.sim.fleet import SimConfig, run_shard

from .conftest import MQTT_HOST, MQTT_PORT, MQTT_PROXY_PORT, TOXIPROXY_API


@contextlib.asynccontextmanager
async def stack(n: int, seed: int) -> AsyncIterator[tuple[FleetStateService, list[FleetEvent], asyncio.Event]]:
    s = Settings(mqtt_host=MQTT_HOST, mqtt_port=MQTT_PORT)
    svc = FleetStateService(s)
    events: list[FleetEvent] = []
    stop = asyncio.Event()
    base = seed * 10_000

    async def watch() -> None:
        async with aiomqtt.Client(MQTT_HOST, MQTT_PORT) as c:
            await c.subscribe(topics.EVENTS, qos=1)
            async for msg in c.messages:
                events.append(FleetEvent.model_validate_json(msg.payload))  # type: ignore[arg-type]

    tasks = [asyncio.create_task(x) for x in (svc.run_mqtt(), svc.run_liveness(), watch())]
    await asyncio.wait_for(svc.ready.wait(), 5)
    sim = asyncio.create_task(
        run_shard(
            SimConfig(ids=range(base, base + n), seed=seed, host=MQTT_HOST, port=MQTT_PROXY_PORT, ramp_s=0.5), stop
        )
    )
    try:
        yield svc, events, stop
    finally:
        stop.set()
        await asyncio.wait_for(sim, 10)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def wait_until(pred, limit: float) -> float:  # type: ignore[no-untyped-def]
    t0 = time.monotonic()
    while not pred():
        if time.monotonic() - t0 > limit:
            raise TimeoutError
        await asyncio.sleep(0.1)
    return time.monotonic() - t0


async def test_ingest_and_snapshot() -> None:
    async with stack(30, seed=11) as (svc, _events, _stop):
        await wait_until(lambda: len(svc.registry.robots) == 30, 10)
        await asyncio.sleep(2)
        app = svc.http_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            snap = (await c.get("/snapshot")).json()
        assert len(snap["robots"]) == 30
        assert sum(snap["counts"].values()) == 30
        assert svc.registry.dropped_stale == 0


async def test_partition_detected_and_no_false_offline_under_latency() -> None:
    async with httpx.AsyncClient(base_url=TOXIPROXY_API) as tp, stack(20, seed=13) as (svc, events, _stop):
        await wait_until(lambda: len(svc.registry.robots) == 20, 10)
        # 1) heavy latency + jitter on the robot link for 15 s: no robot may be declared OFFLINE
        await tp.post(
            "/proxies/mqtt/toxics",
            json={
                "name": "lat",
                "type": "latency",
                "stream": "downstream",
                "attributes": {"latency": 1500, "jitter": 1000},
            },
        )
        try:
            await asyncio.sleep(15)
        finally:
            await tp.delete("/proxies/mqtt/toxics/lat")
        assert not [e for e in events if e.kind is EventKind.OFFLINE], events
        # 2) partition: blackhole both directions without closing TCP (like a dead Wi-Fi link).
        #    Detection comes from telemetry silence or the broker's keepalive Last-Will, whichever is first.
        for stream in ("upstream", "downstream"):
            await tp.post(
                "/proxies/mqtt/toxics",
                json={"name": f"cut-{stream}", "type": "timeout", "stream": stream, "attributes": {"timeout": 0}},
            )
        try:
            dt = await wait_until(lambda: len({e.robot_id for e in events if e.kind is EventKind.OFFLINE}) == 20, 15)
        finally:
            for stream in ("upstream", "downstream"):
                await tp.delete(f"/proxies/mqtt/toxics/cut-{stream}")
        infos = sorted({e.info or "" for e in events if e.kind is EventKind.OFFLINE})
        print(f"all 20 OFFLINE after {dt:.2f}s via {infos}")
        assert dt <= 10.5
        # 3) heal: robots reconnect (backoff) and come back ONLINE
        await wait_until(lambda: all(r.liveness.value == "ONLINE" for r in svc.registry.robots.values()), 40)


async def test_last_will_offline_fast() -> None:
    rid_base = 140_000
    async with stack(1, seed=14) as (svc, events, _stop):
        rid = f"r{rid_base:05d}"
        await wait_until(lambda: rid in svc.registry.robots, 10)
        # a different client publishing the robot's Will for its *current* session simulates broker LWT delivery
        sess = svc.registry.robots[rid].session_id
        t0 = time.monotonic()
        async with aiomqtt.Client(MQTT_HOST, MQTT_PORT, identifier=f"lwt-{uuid.uuid4().hex[:4]}") as c:
            from fleet.messaging.schemas import Status

            await c.publish(topics.status(rid), Status(robot_id=rid, online=False, session_id=sess).encode(), qos=1)
        dt = await wait_until(lambda: any(e.kind is EventKind.OFFLINE and e.info == "last_will" for e in events), 5)
        assert dt < 2, t0
