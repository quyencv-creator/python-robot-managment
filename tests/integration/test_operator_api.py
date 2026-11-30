"""Operator command API + scheduler delivery (P4-06)."""

import httpx

from fleet.api.app import create_app
from fleet.api.hub import SnapshotHub
from fleet.config import Settings
from fleet.messaging.schemas import Ack, AckResult, CommandKind
from fleet.scheduler.core import RobotView
from fleet.storage.repo import NewTask

from .pgfixture import private_repo
from .test_scheduler_core import Harness, row


async def test_operator_api_validation_and_delivery() -> None:
    async with private_repo(["idle", "busy", "off", "stuck"]) as repo:
        hub = SnapshotHub("http://unused")
        app = create_app(Settings(map_width=60, map_height=40), hub=hub, start_hub=False, repo=repo)
        wh = app.state.warehouse
        free = list(wh.pick_cells[0])
        snap = [
            row("idle", 1, 1),
            row("busy", 2, 2, state="BUSY", task="t9", epoch=4),
            row("off", live="OFFLINE"),
            row("stuck", 3, 3),
        ]
        await hub.publish({"ts": 0, "counts": {}, "robots": snap})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            post = lambda rid, body: c.post(f"/api/robots/{rid}/commands", json=body)  # noqa: E731
            assert (await post("nope", {"kind": "pause"})).status_code == 404
            assert (await post("off", {"kind": "pause"})).status_code == 409
            assert (await post("busy", {"kind": "goto", "target": free})).status_code == 409
            assert (await post("busy", {"kind": "maintenance"})).status_code == 409
            assert (await post("idle", {"kind": "goto"})).status_code == 422
            shelf = wh.blocked.index(1)
            assert (await post("idle", {"kind": "goto", "target": [shelf % 60, shelf // 60]})).status_code == 422
            assert (await post("idle", {"kind": "teleport"})).status_code == 422
            assert (await post("idle", {"kind": "return_to_service"})).status_code == 409
            ok = await post("idle", {"kind": "goto", "target": free, "actor": "alice"})
            assert ok.status_code == 202
            goto_id = ok.json()["command_id"]
            pause_id = (await post("busy", {"kind": "pause"})).json()["command_id"]
            # no endpoint can write position/state
            assert (await c.put("/api/robots/idle", json={"x": 5, "y": 5})).status_code == 405
            assert (await c.patch("/api/robots/idle", json={"state": "IDLE"})).status_code == 405
            d = (await c.get("/api/robots/idle")).json()
            assert d["x"] == 1 and any(e["kind"] == "operator_goto" and e["actor"] == "alice" for e in d["events"])

            # scheduler delivers them, fenced with the robot's DB epoch, and records the ack
            h = Harness(repo)
            await repo.set_robot_flag("busy", paused=False)
            await h.core.process_operator_commands(
                {r[0]: RobotView.parse(r) for r in snap},
                await repo.robot_flags(),
            )
            [g] = h.take(CommandKind.GOTO)
            [p] = h.take(CommandKind.PAUSE)
            assert g.robot_id == "idle" and g.target == tuple(free) and p.robot_id == "busy"
            assert (await repo.robot_flags())["busy"]["paused"] is True
            assert (await c.get(f"/api/commands/{goto_id}")).json()["status"] == "SENT"
            await h.core.on_ack(Ack(cmd_id=g.cmd_id, robot_id="idle", epoch=g.epoch, result=AckResult.ACCEPTED, ts=0))
            await h.core.on_ack(
                Ack(cmd_id=p.cmd_id, robot_id="busy", epoch=p.epoch, result=AckResult.REJECTED, reason="x", ts=0)
            )
            assert (await c.get(f"/api/commands/{goto_id}")).json()["status"] == "ACKED"
            assert (await c.get(f"/api/commands/{pause_id}")).json()["status"] == "REJECTED"
            # paused robot is not given work
            await repo.create_tasks([NewTask((1, 1), (2, 2))])
            await h.core.tick([row("busy", 2, 2)])
            assert h.take(CommandKind.ASSIGN) == []


async def test_goto_and_pause_delivered_over_mqtt() -> None:
    import asyncio

    from fleet.domain.geometry import Cell

    from .e2e import stack

    async with stack(3, seed=41) as st:
        app = create_app(st.s, repo=st.repo)  # real hub polling this stack's Fleet State
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c,
        ):
            for _ in range(100):
                if len((await c.get("/api/robots")).json()) == 3:
                    break
                await asyncio.sleep(0.1)
            robots = (await c.get("/api/robots")).json()
            rid = robots[0]["robot_id"]
            target = list(app.state.warehouse.stations[0])
            r = await c.post(f"/api/robots/{rid}/commands", json={"kind": "goto", "target": target})
            assert r.status_code == 202
            cid = r.json()["command_id"]
            runner = next(x for x in st.runners if x.brain.robot_id == rid)
            for _ in range(200):
                if runner.brain.pos == Cell(*target):
                    break
                await asyncio.sleep(0.1)
            assert runner.brain.pos == Cell(*target)
            assert (await c.get(f"/api/commands/{cid}")).json()["status"] == "ACKED"
            r = await c.post(f"/api/robots/{rid}/commands", json={"kind": "pause"})
            for _ in range(50):
                if runner.brain.paused:
                    break
                await asyncio.sleep(0.1)
            assert runner.brain.paused
