import asyncio

from fastapi.testclient import TestClient

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.api.ratelimit import TokenBucket
from fleet.config import Settings
from fleet.domain.robot import RobotState
from fleet.fleet_state.service import FleetStateService
from fleet.messaging.schemas import Telemetry


def tel(rid: str, seq: int, state: RobotState = RobotState.IDLE, task: str | None = None) -> bytes:
    return Telemetry(
        robot_id=rid, session_id="s", seq=seq, ts=0, x=0, y=0, battery=50, state=state, task_id=task
    ).encode()


def test_admission_policy() -> None:
    async def go() -> None:
        svc = FleetStateService(Settings(ingest_high_water=100, shed_keep_s=2.0))
        svc.on_message("fleet/idle/telemetry", tel("idle", 1), 0.0)
        svc.on_message("fleet/busy/telemetry", tel("busy", 1, RobotState.BUSY, "t1"), 0.0)
        a = svc.admit
        assert a("fleet/idle/telemetry", 50, 0.5)  # below high water: everything
        assert not a("fleet/idle/telemetry", 500, 0.5)  # overloaded, idle, heard 0.5 s ago → shed
        assert a("fleet/idle/telemetry", 500, 2.5)  # not heard for ≥ 2 s → keep (liveness stays correct)
        assert a("fleet/busy/telemetry", 500, 0.5)  # robot with a task → always
        assert a("fleet/new/telemetry", 500, 0.5)  # unknown robot → always
        assert a("fleet/idle/status", 500, 0.5)  # Last-Will/status → always

    asyncio.run(go())


def test_token_bucket() -> None:
    b = TokenBucket(rate=10, burst=3)
    assert [b.take() == 0 for _ in range(4)] == [True, True, True, False]


def test_api_write_rate_limited_reads_not() -> None:
    app = create_app(
        Settings(api_write_rps=1, api_write_burst=2, map_width=60, map_height=40),
        hub=SnapshotHub("http://x"),
        start_hub=False,
        repo=object(),
    )  # type: ignore[arg-type]
    with TestClient(app) as c:
        codes = [c.post("/api/tasks", json={"pickup": [-1, 0], "dropoff": [0, 0]}).status_code for _ in range(4)]
        assert codes[:2] == [422, 422] and codes[2:] == [429, 429]
        r = c.post("/api/tasks", json={})
        assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
        assert all(c.get("/api/map").status_code == 200 for _ in range(10))
