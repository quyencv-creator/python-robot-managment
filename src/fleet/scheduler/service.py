"""Scheduler service: leader election + MQTT + tick loop around ``SchedulerCore`` (ARCHITECTURE §7.4, PS-06).

Only the leader (holder of a Postgres advisory lock) subscribes to acks/events and sends commands. A standby
blocks on the lock; when the leader's DB session dies, Postgres releases the lock and the standby takes over,
rebuilding everything it needs from the DB and the next snapshot.
"""

import asyncio
import contextlib
import os
import time

import aiomqtt
import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from fleet.config import Settings, get_settings
from fleet.messaging import topics
from fleet.messaging.auth import service_credentials
from fleet.messaging.schemas import Ack, Command, FleetEvent
from fleet.observability import metrics as m
from fleet.observability.logging import configure_logging, get_logger
from fleet.scheduler.core import SchedulerCore
from fleet.storage.db import make_engine
from fleet.storage.repo import Repo

log = get_logger("scheduler")
LOCK_KEY = 0x464C454554  # "FLEET"


class SchedulerService:
    def __init__(self, s: Settings, engine: AsyncEngine, name: str | None = None) -> None:
        self.s, self.engine = s, engine
        self.name = name or f"sched-{os.getpid()}"
        self.repo = Repo(engine)
        self.is_leader = asyncio.Event()
        self._creds = service_credentials(s.mqtt_username, s.mqtt_password, s.service_secret)
        self.ticks = 0
        self._client: aiomqtt.Client | None = None
        self.core = SchedulerCore(s, self.repo, self._send)

    async def _send(self, cmd: Command) -> None:
        if self._client is None:
            raise RuntimeError("not connected")
        await self._client.publish(topics.cmd(cmd.robot_id), cmd.encode(), qos=1)

    async def run(self) -> None:
        while True:
            try:
                async with self.engine.connect() as lock_conn:
                    got = await self._acquire(lock_conn)
                    if not got:
                        continue
                    log.info("leader_acquired", name=self.name)
                    m.SCHED_LEADER.set(1)
                    self.is_leader.set()
                    self.core.hold_reaping("leadership_acquired")
                    try:
                        await self._lead(lock_conn)
                    finally:
                        self.is_leader.clear()
                        m.SCHED_LEADER.set(0)
                        log.warning("leader_lost", name=self.name)
                        # Close the session instead of returning it to the pool: a pooled connection would keep
                        # the session-level advisory lock and block the standby forever (found in P4-05).
                        with contextlib.suppress(Exception):
                            await lock_conn.invalidate()
            except (OSError, sa.exc.DBAPIError, aiomqtt.MqttError) as e:
                log.warning("scheduler_retry", error=str(e)[:200])
                await asyncio.sleep(1)

    async def _acquire(self, conn: AsyncConnection) -> bool:
        while True:
            ok = (await conn.execute(sa.text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY})).scalar()
            await conn.commit()
            if ok:
                return True
            await asyncio.sleep(1)

    async def _lead(self, lock_conn: AsyncConnection) -> None:
        async with aiomqtt.Client(
            self.s.mqtt_host,
            self.s.mqtt_port,
            identifier=self.name,
            username=self._creds[0],
            password=self._creds[1],
        ) as client:
            self._client = client
            await client.subscribe(topics.ACK_ALL, qos=1)
            await client.subscribe(topics.EVENTS, qos=1)
            tasks = [
                asyncio.create_task(self._consume(client)),
                asyncio.create_task(self._ticker()),
                asyncio.create_task(self._hold(lock_conn)),
            ]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
                for t in done:
                    t.result()
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._client = None

    async def _hold(self, conn: AsyncConnection) -> None:
        """Leadership lives exactly as long as this DB session; probe it so a dead session stops us fast."""
        while True:
            await asyncio.sleep(1)
            await conn.execute(sa.text("select 1"))
            await conn.commit()

    async def _consume(self, client: aiomqtt.Client) -> None:
        async for msg in client.messages:
            topic = str(msg.topic)
            try:
                if topic == topics.EVENTS:
                    await self.core.on_event(FleetEvent.model_validate_json(msg.payload))
                elif topic.endswith("/ack"):
                    await self.core.on_ack(Ack.model_validate_json(msg.payload))
            except ValueError as e:
                log.warning("bad_message", topic=topic, error=str(e)[:200])

    async def _ticker(self) -> None:
        url = f"http://{self.s.fleet_state_host}:{self.s.fleet_state_http_port}/snapshot"
        async with httpx.AsyncClient(timeout=2) as http:
            while True:
                t0 = time.monotonic()
                try:
                    snap = (await http.get(url)).json()
                    stats = await self.core.tick(snap["robots"], snap.get("degraded"))
                    self.ticks += 1
                    if any(stats.values()):
                        log.info("tick", **stats)
                except httpx.HTTPError as e:
                    log.warning("snapshot_unavailable", error=str(e))
                await asyncio.sleep(max(0.0, self.s.scheduler_tick_s - (time.monotonic() - t0)))


def main() -> None:
    s = get_settings()
    configure_logging("scheduler", s.log_level, s.log_json)
    with contextlib.suppress(OSError):  # a standby on the same host shares the port; metrics from the leader
        m.start_metrics_server(s.metrics_port_base + 1)
    asyncio.run(SchedulerService(s, make_engine(s.pg_dsn)).run())
