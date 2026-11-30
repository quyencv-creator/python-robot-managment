"""Operator console backend (P6-01): KPIs and planned route; no load, small private DB."""

import httpx

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.config import Settings
from fleet.storage.repo import NewTask

from .pgfixture import private_repo


async def test_kpis_and_route() -> None:
    async with private_repo(["r1", "r2"]) as repo:
        hub = SnapshotHub("http://unused")
        app = create_app(Settings(map_width=60, map_height=40), hub=hub, start_hub=False, repo=repo)
        wh = app.state.warehouse
        start, goal = wh.pick_cells[0], wh.stations[0]
        await hub.publish(
            {
                "ts": 0,
                "degraded": False,
                "counts": {"BUSY": 1, "IDLE": 1},
                "robots": [
                    ["r1", start.x, start.y, 80, "BUSY", "ONLINE", None, 1, False, [goal.x, goal.y], 0.4],
                    ["r2", 1, 1, 90, "IDLE", "ONLINE", None, 0, False, None, 0.2],
                ],
            }
        )
        t1, t2, t3 = await repo.create_tasks([NewTask((1, 1), (2, 2))] * 3)
        a = await repo.assign(t1, "r1", 5)
        assert a
        await repo.mark_started(t1, "r1", a.epoch, 30)
        await repo.complete(t1, "r1", a.epoch)
        b = await repo.assign(t2, "r2", 5)
        assert b
        await repo.release(t2, "robot_offline", "r2", b.epoch)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            k = (await c.get("/api/kpis", params={"window_s": 60})).json()
            assert k["robots"] == 2 and k["utilization"] == 0.5 and k["degraded"] is False
            assert k["completed"] == 1 and k["reassignments"] == 1 and k["queue"] == 2 and k["active_leases"] == 0
            assert k["throughput_per_min"] == 1.0 and k["avg_e2e_s"] is not None
            d = (await c.get("/api/robots/r1")).json()
            assert d["path"][0] == [start.x, start.y] and d["path"][-1] == [goal.x, goal.y]
            assert d["seen_s_ago"] == 0.4
            assert (await c.get("/api/robots/r2")).json()["path"] is None
            page = (await c.get("/")).text
            assert "console.js" in page and "operator console" in page
        _ = t3
