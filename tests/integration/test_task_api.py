import httpx

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.config import Settings

from .pgfixture import private_repo


async def test_task_api_crud_validation_and_generate() -> None:
    async with private_repo(["r1"]) as repo:
        s = Settings(map_width=60, map_height=40)
        app = create_app(s, hub=SnapshotHub("http://unused"), start_hub=False, repo=repo)
        wh = app.state.warehouse
        free = [list(wh.pick_cells[0]), list(wh.stations[0])]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/tasks", json={"pickup": free[0], "dropoff": free[1], "priority": 5})
            assert r.status_code == 201
            [tid] = r.json()["ids"]
            r = await c.post("/api/tasks", json={"tasks": [{"pickup": free[0], "dropoff": free[1]}] * 3})
            assert r.status_code == 201 and len(r.json()["ids"]) == 3
            shelf = wh.blocked.index(1)
            bad = await c.post("/api/tasks", json={"pickup": [shelf % 60, shelf // 60], "dropoff": free[1]})
            assert bad.status_code == 422 and "not a free cell" in bad.text
            assert (await c.post("/api/tasks", json={"pickup": [-1, 0], "dropoff": free[1]})).status_code == 422
            assert (await c.post("/api/tasks/generate", json={"count": 50, "seed": 1})).json() == {"count": 50}
            assert (await c.get("/api/tasks/stats")).json() == {"PENDING": 54}
            t = (await c.get(f"/api/tasks/{tid}")).json()
            assert t["status"] == "PENDING" and t["priority"] == 5
            assert len((await c.get("/api/tasks", params={"status": "PENDING", "limit": 10})).json()) == 10
            assert (await c.get("/api/tasks/nope")).status_code == 404
            # cancel an assigned task → abort queued for the scheduler with the lease's epoch
            a = await repo.assign(tid, "r1", 5)
            r = await c.post(f"/api/tasks/{tid}/cancel")
            assert r.json() == {"cancelled": tid, "aborting_robot": "r1"}
            [cmd] = await repo.pending_operator_commands()
            assert cmd["kind"] == "abort" and cmd["args"] == {"task_id": tid, "epoch": a.epoch}  # type: ignore[union-attr]
            assert (await c.post(f"/api/tasks/{tid}/cancel")).status_code == 409
            assert "/api/tasks" in (await c.get("/openapi.json")).json()["paths"]
