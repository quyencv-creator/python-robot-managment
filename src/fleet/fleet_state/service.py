"""Fleet State service: MQTT ingest → registry → events; HTTP snapshot for the scheduler and dashboard."""

import asyncio
import contextlib
import time
from datetime import UTC, datetime
from typing import Any

import aiomqtt
import uvicorn
from fastapi import FastAPI, HTTPException

from fleet.config import Settings, get_settings
from fleet.fleet_state.registry import Registry, Thresholds
from fleet.messaging import topics
from fleet.messaging.auth import service_credentials
from fleet.messaging.schemas import EventKind, FleetEvent, Status, Telemetry
from fleet.observability import metrics as m
from fleet.observability.logging import configure_logging, get_logger
from fleet.storage.db import make_engine
from fleet.storage.repo import Repo

log = get_logger("fleet_state")


class FleetStateService:
    def __init__(self, s: Settings, repo: Repo | None = None) -> None:
        self.s, self.repo = s, repo
        self.registry = Registry(
            Thresholds(s.suspect_after_s, s.offline_after_s, s.stuck_after_s, degraded_ratio=s.degraded_silent_ratio)
        )
        self.events_out: asyncio.Queue[FleetEvent] = asyncio.Queue(maxsize=10_000)
        self.ready = asyncio.Event()
        self.ingest_depth = 0
        self._creds = service_credentials(s.mqtt_username, s.mqtt_password, s.service_secret)

    def _emit(self, events: list[FleetEvent]) -> None:
        for e in events:
            m.ROBOT_EVENTS.labels(e.kind.value).inc()
            # per-robot online/suspect lines would cost more than ingest itself at 10k robots: debug only
            lvl = log.debug if e.kind in (EventKind.ONLINE, EventKind.SUSPECT) else log.info
            lvl("robot_event", kind=e.kind.value, robot_id=e.robot_id, task_id=e.task_id, info=e.info)
            try:
                self.events_out.put_nowait(e)
            except asyncio.QueueFull:
                m.ROBOT_EVENTS_DROPPED.inc()  # alertable; never crash the ingest loop
                log.error("event_queue_full", kind=e.kind.value, robot_id=e.robot_id)

    def admit(self, topic: str, depth: int, now: float) -> bool:
        """Overload policy (PS-05, ARCHITECTURE §7.6): above the high-water mark, drop telemetry from robots that
        have nothing to do and were heard from recently. Status/Last-Will, robots with tasks, and anything not heard
        from for ``shed_keep_s`` always get through, so liveness and task tracking stay correct."""
        if depth < self.s.ingest_high_water or not topic.endswith("/telemetry"):
            return True
        r = self.registry.robots.get(topics.robot_id_of(topic))
        if r is None or r.task_id is not None or r.state.value not in ("IDLE", "CHARGING"):
            return True
        if now - r.last_seen >= self.s.shed_keep_s:
            return True
        m.TELEMETRY_SHED.inc()
        return False

    def on_message(self, topic: str, payload: bytes, now: float) -> None:
        if topic.endswith("/telemetry"):
            try:
                t = Telemetry.model_validate_json(payload)
            except ValueError:
                m.TELEMETRY_DROPPED.labels("invalid").inc()
                return
            m.TELEMETRY_MSGS.inc()
            m.INGEST_LAG.observe(max(0.0, time.time() - t.ts))
            before = self.registry.dropped_stale
            self._emit(self.registry.apply(t, now))
            if self.registry.dropped_stale != before:
                m.TELEMETRY_DROPPED.labels("stale_seq").inc()
        elif topic.endswith("/status"):
            with contextlib.suppress(ValueError):
                self._emit(self.registry.apply_status(Status.model_validate_json(payload), now))

    async def run_mqtt(self) -> None:
        while True:
            try:
                async with aiomqtt.Client(
                    self.s.mqtt_host,
                    self.s.mqtt_port,
                    identifier="fleet-state",
                    username=self._creds[0],
                    password=self._creds[1],
                    # MQTT 3.1.1 on purpose: paho's v5 property decoding cost ~5x per message (P5-03 profile, D-21)
                    max_queued_incoming_messages=self.s.ingest_queue_max,  # hard bound on memory
                ) as c:
                    await c.subscribe(topics.shared("ingest", topics.TELEMETRY_ALL), qos=0)
                    await c.subscribe(topics.shared("ingest", topics.STATUS_ALL), qos=1)
                    pub = asyncio.create_task(self._publish_events(c))
                    self.ready.set()
                    try:
                        n = 0
                        async for msg in c.messages:
                            now = time.monotonic()
                            topic = str(msg.topic)
                            self.ingest_depth = len(c.messages)
                            if self.admit(topic, self.ingest_depth, now):
                                self.on_message(topic, msg.payload, now)
                            n += 1
                            if n % 200 == 0:
                                m.INGEST_QUEUE.set(len(c.messages))
                                await asyncio.sleep(0)  # a backlog never yields on its own: let publishers run
                    finally:
                        pub.cancel()
            except aiomqtt.MqttError as e:
                self.ready.clear()
                log.warning("mqtt_reconnect", error=str(e))
                await asyncio.sleep(1)

    async def _publish_events(self, c: aiomqtt.Client) -> None:
        while True:
            e = await self.events_out.get()
            await c.publish(topics.EVENTS, e.encode(), qos=1)

    async def run_liveness(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            if self.ingest_depth >= self.s.ingest_high_water:
                # We are the slow party: silence we observe may be our own backlog. Judging now would turn our
                # overload into SUSPECT/ONLINE storms that overload us further (metastable spiral seen in P5-03).
                m.LIVENESS_HELD.inc()
                continue
            self._emit(self.registry.check(time.monotonic()))
            m.ROBOTS_BY_STATE.clear()
            for k, v in self.registry.counts().items():
                m.ROBOTS_BY_STATE.labels(k).set(v)

    async def run_snapshots(self) -> None:
        """Persist one row per robot every ``snapshot_every_s`` (ARCHITECTURE §8) — history at a fixed, cheap rate
        instead of storing raw telemetry (PS-12)."""
        if self.repo is None:
            return
        while True:
            await asyncio.sleep(self.s.snapshot_every_s)
            ts = datetime.now(UTC)
            rows = [
                {
                    "robot_id": r.robot_id,
                    "ts": ts,
                    "x": r.x,
                    "y": r.y,
                    "battery": r.battery,
                    "state": r.state.value,
                    "liveness": r.liveness.value,
                }
                for r in self.registry.robots.values()
            ]
            try:
                for i in range(0, len(rows), 2000):
                    await self.repo.insert_snapshots(rows[i : i + 2000])
            except Exception as e:
                log.warning("snapshot_write_failed", error=str(e)[:200])

    def http_app(self) -> FastAPI:
        app = FastAPI(title="fleet-state")

        @app.get("/healthz")
        def healthz() -> dict[str, Any]:
            return {"ok": self.ready.is_set(), "robots": len(self.registry.robots)}

        @app.get("/robots")
        def robots() -> list[dict[str, object]]:
            return [r.to_dict() for r in self.registry.robots.values()]

        @app.get("/robots/{robot_id}")
        def robot(robot_id: str) -> dict[str, object]:
            r = self.registry.robots.get(robot_id)
            if r is None:
                raise HTTPException(404)
            return r.to_dict()

        @app.get("/snapshot")
        def snapshot() -> dict[str, Any]:
            """Compact columnar view for 5 Hz polling (dashboard, scheduler)."""
            rs = list(self.registry.robots.values())
            return {
                "ts": time.time(),
                "counts": self.registry.counts(),
                "degraded": self.registry.degraded,
                "robots": [
                    [
                        r.robot_id,
                        r.x,
                        r.y,
                        round(r.battery),
                        r.state.value,
                        r.liveness.value,
                        r.task_id,
                        r.epoch,
                        r.stuck,
                        r.goal,
                        round(time.monotonic() - r.last_seen, 1),
                    ]
                    for r in rs
                ],
            }

        return app


async def serve(s: Settings) -> None:
    svc = FleetStateService(s, Repo(make_engine(s.pg_dsn, pool_size=2)) if s.persist_snapshots else None)
    m.start_metrics_server(s.metrics_port_base)
    server = uvicorn.Server(
        uvicorn.Config(svc.http_app(), host="0.0.0.0", port=s.fleet_state_http_port, log_level="warning")
    )
    await asyncio.gather(svc.run_mqtt(), svc.run_liveness(), svc.run_snapshots(), server.serve())


def main() -> None:
    s = get_settings()
    configure_logging("fleet_state", s.log_level, s.log_json)
    asyncio.run(serve(s))
