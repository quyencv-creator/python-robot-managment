"""P6-03: per-robot MQTT credentials + ACL on the secure listener; API bearer tokens; audited actor."""

import asyncio
import contextlib
import subprocess
import sys
import uuid

import aiomqtt
import httpx
import pytest
from fastapi.testclient import TestClient

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.config import Settings
from fleet.messaging.auth import robot_password, service_password

from .conftest import MQTT_HOST
from .pgfixture import private_repo

SECURE_PORT = 11886
S = Settings()


async def _drain(c: aiomqtt.Client, seconds: float) -> list[str]:
    got: list[str] = []
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            async for m in c.messages:
                if not m.retain:  # retained status messages left by other tests are not what we are testing
                    got.append(str(m.topic))
    return got


@pytest.fixture(scope="module")
def robots() -> tuple[str, str]:
    a, b = f"sec-{uuid.uuid4().hex[:6]}", f"sec-{uuid.uuid4().hex[:6]}"
    subprocess.run(
        [sys.executable, "scripts/gen_mqtt_auth.py", "--append", "--extra", a, b], check=True, capture_output=True
    )
    return a, b


def ops() -> aiomqtt.Client:
    return aiomqtt.Client(
        MQTT_HOST, SECURE_PORT, username="svc-ops", password=service_password(S.service_secret, "svc-ops")
    )


def robot(rid: str, password: str | None = None) -> aiomqtt.Client:
    return aiomqtt.Client(
        MQTT_HOST,
        SECURE_PORT,
        username=rid,
        password=password if password is not None else robot_password(S.robot_secret, rid),
    )


async def test_robot_can_only_publish_its_own_topics(robots: tuple[str, str]) -> None:
    a, b = robots
    async with ops() as watcher:
        await watcher.subscribe("fleet/#", qos=1)
        async with robot(a) as ra:
            await ra.publish(f"fleet/{a}/telemetry", b"mine", qos=1)
            await ra.publish(f"fleet/{b}/telemetry", b"spoof", qos=1)  # broker accepts the PUBACK but drops it
            await ra.publish(f"fleet/{b}/cmd", b"hijack", qos=1)
            await ra.publish("fleet/_events", b"fake", qos=1)
        got = await _drain(watcher, 1.5)
    assert got == [f"fleet/{a}/telemetry"]


async def test_robot_cannot_read_other_robots_commands(robots: tuple[str, str]) -> None:
    a, b = robots
    async with robot(a) as ra:
        await ra.subscribe(f"fleet/{b}/cmd", qos=1)
        await ra.subscribe(f"fleet/{a}/cmd", qos=1)
        async with ops() as o:
            await o.publish(f"fleet/{b}/cmd", b"for-b", qos=1)
            await o.publish(f"fleet/{a}/cmd", b"for-a", qos=1)
        got = await _drain(ra, 1.5)
    assert got == [f"fleet/{a}/cmd"]


@pytest.mark.parametrize("user,pw", [("sec-unknown", "x"), (None, None), ("svc-ops", "wrong")])
async def test_bad_credentials_rejected(user: str | None, pw: str | None) -> None:
    with pytest.raises(aiomqtt.MqttError):
        async with aiomqtt.Client(MQTT_HOST, SECURE_PORT, username=user, password=pw, timeout=3):
            pass


async def test_stolen_password_of_a_does_not_work_for_b(robots: tuple[str, str]) -> None:
    a, b = robots
    with pytest.raises(aiomqtt.MqttError):
        async with robot(b, password=robot_password(S.robot_secret, a)):
            pass


def test_api_requires_token_http_and_websocket() -> None:
    app = create_app(
        Settings(api_tokens="alice:tok-a,bob:tok-b", map_width=60, map_height=40),
        hub=SnapshotHub("http://x"),
        start_hub=False,
        repo=object(),
    )  # type: ignore[arg-type]
    with TestClient(app) as c:
        assert c.get("/").status_code == 200  # page itself is public; it asks for a token
        assert c.get("/api/map").status_code == 401
        assert c.get("/api/map", headers={"authorization": "Bearer nope"}).status_code == 401
        assert c.get("/api/map", headers={"authorization": "Bearer tok-a"}).status_code == 200
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect), c.websocket_connect("/ws/snapshot") as ws:
            ws.receive_json()
        with c.websocket_connect("/ws/snapshot?token=tok-b"):
            pass


async def test_audit_records_authenticated_actor_not_claimed_one() -> None:
    async with private_repo(["r1"]) as repo:
        hub = SnapshotHub("http://x")
        app = create_app(
            Settings(api_tokens="alice:tok-a", map_width=60, map_height=40), hub=hub, start_hub=False, repo=repo
        )
        await hub.publish({"robots": [["r1", 1, 1, 90, "IDLE", "ONLINE", None, 0, False, None, 0.1]]})
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"authorization": "Bearer tok-a"}
        ) as c:
            r = await c.post("/api/robots/r1/commands", json={"kind": "pause", "actor": "mallory"})
            assert r.status_code == 202
            cmd = (await c.get(f"/api/commands/{r.json()['command_id']}")).json()
        assert cmd["created_by"] == "alice"
        ev = [e for e in await repo.recent_events("r1") if e["kind"] == "operator_pause"]
        assert ev and ev[0]["actor"] == "alice"


async def test_fleet_state_and_robot_work_on_secure_listener(robots: tuple[str, str]) -> None:
    """Real services with service accounts: shared-subscription ingest + events through the ACL."""
    from fleet.domain.geometry import Cell
    from fleet.domain.grid import from_ascii
    from fleet.fleet_state.service import FleetStateService
    from fleet.sim.brain import RobotBrain
    from fleet.sim.runner import RobotRunner

    a, _ = robots
    s = Settings(mqtt_host=MQTT_HOST, mqtt_port=SECURE_PORT, mqtt_username="svc-fleet-state")
    fs = FleetStateService(s)
    tasks = [asyncio.create_task(fs.run_mqtt())]
    await asyncio.wait_for(fs.ready.wait(), 5)
    runner = RobotRunner(
        RobotBrain(a, from_ascii(["...."]), Cell(0, 0)),
        MQTT_HOST,
        SECURE_PORT,
        tick_s=0.1,
        password=robot_password(S.robot_secret, a),
    )
    tasks.append(asyncio.create_task(runner.run()))
    try:
        async with ops() as watcher:
            await watcher.subscribe("fleet/_events", qos=1)
            for _ in range(50):
                if a in fs.registry.robots:
                    break
                await asyncio.sleep(0.1)
            got = await _drain(watcher, 1.0)
        assert a in fs.registry.robots and runner.connected.is_set()
        assert got  # fleet-state's ONLINE event made it through the ACL
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
