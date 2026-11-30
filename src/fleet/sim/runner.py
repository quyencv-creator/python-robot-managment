"""Async MQTT shell around ``RobotBrain`` (ARCHITECTURE §7.2)."""

import asyncio
import contextlib
import random
import socket
import time
import uuid
from collections import deque

import aiomqtt

from fleet.messaging import topics
from fleet.messaging.schemas import Ack, Command, Status, Telemetry
from fleet.sim.backoff import full_jitter
from fleet.sim.brain import Outgoing, RobotBrain


class RobotRunner:
    """Keeps one robot connected; publishes what the brain emits; feeds it commands.

    Chaos hooks: ``power_off()`` silences the robot for a while, ``mute`` drops outbound telemetry only.
    """

    def __init__(
        self,
        brain: RobotBrain,
        host: str,
        port: int,
        tick_s: float = 0.25,
        keepalive: int = 5,
        rng: random.Random | None = None,
        password: str | None = None,
    ) -> None:
        self.brain, self.host, self.port, self.tick_s, self.keepalive = brain, host, port, tick_s, keepalive
        self.password = password  # secure listener: username = robot id (ACL pattern %u)
        self.rng = rng or random.Random()
        self.outbox: deque[Outgoing] = deque(maxlen=200)  # acks survive short disconnects; bounded
        self.connected = asyncio.Event()
        self.mute = False
        self.down_until = 0.0  # chaos: stay disconnected until this wall time
        self.reconnects = 0
        self.connected_at: list[float] = []  # wall time of every successful session (herd analysis, PS-08)
        self._conn_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        attempt = 0
        while True:
            wait = self.down_until - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                self._conn_task = asyncio.current_task()
                await self._session()
                attempt = 0
            except aiomqtt.MqttError:
                pass
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if self.down_until > time.time() and task is not None:
                    task.uncancel()
                    continue  # chaos power-off: loop back and stay silent
                raise
            finally:
                self.connected.clear()
            self.reconnects += 1
            await asyncio.sleep(full_jitter(attempt, rng=self.rng))
            attempt = min(attempt + 1, 10)

    async def _session(self) -> None:
        b = self.brain
        b.session_id = uuid.uuid4().hex[:8]
        will = aiomqtt.Will(
            topics.status(b.robot_id),
            Status(robot_id=b.robot_id, online=False, session_id=b.session_id).encode(),
            qos=1,
            retain=True,
        )
        async with aiomqtt.Client(
            self.host,
            self.port,
            identifier=f"{b.robot_id}-{b.session_id}",
            keepalive=self.keepalive,
            will=will,
            timeout=3,  # fail a hung CONNECT fast so backoff (not a 10 s default) paces reconnects (PS-08)
            username=b.robot_id if self.password else None,
            password=self.password,
        ) as client:
            await client.publish(
                topics.status(b.robot_id),
                Status(robot_id=b.robot_id, online=True, session_id=b.session_id).encode(),
                qos=1,
                retain=True,
            )
            await client.subscribe(topics.cmd(b.robot_id), qos=1)
            self.connected.set()
            self.connected_at.append(time.time())
            reader = asyncio.create_task(self._read(client))
            try:
                while True:
                    self.outbox.extend(b.step(time.time()))
                    await self._flush(client)
                    if reader.done():
                        reader.result()
                    await asyncio.sleep(self.tick_s)
            finally:
                reader.cancel()
                if self.down_until > time.time():
                    _drop_socket(client)

    async def _read(self, client: aiomqtt.Client) -> None:
        async for msg in client.messages:
            try:
                cmd = Command.model_validate_json(msg.payload)
            except ValueError:
                continue
            self.outbox.extend(self.brain.handle(cmd, time.time()))

    async def _flush(self, client: aiomqtt.Client) -> None:
        rid = self.brain.robot_id
        while self.outbox:
            m = self.outbox[0]
            if isinstance(m, Telemetry):
                if not self.mute:
                    await client.publish(topics.telemetry(rid), m.encode(), qos=0)
            elif isinstance(m, Ack):
                await client.publish(topics.ack(rid), m.encode(), qos=1)
            self.outbox.popleft()

    def power_off(self, down_s: float) -> None:
        """Robot goes silent for ``down_s`` seconds (session torn down, then reconnects with a new session).

        Network-level faults where the broker never sees a DISCONNECT are injected with Toxiproxy (P5-01)."""
        self.down_until = time.time() + down_s
        if self._conn_task:
            self._conn_task.cancel()


def _drop_socket(client: aiomqtt.Client) -> None:
    """Close the TCP socket without an MQTT DISCONNECT so the broker publishes the Last-Will, like a real power loss."""
    sock = client._client.socket()  # paho client underneath aiomqtt
    if isinstance(sock, socket.socket):
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
