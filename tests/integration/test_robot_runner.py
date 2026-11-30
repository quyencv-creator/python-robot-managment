import asyncio
import contextlib
import uuid

import aiomqtt

from fleet.domain.geometry import Cell
from fleet.domain.grid import from_ascii
from fleet.domain.robot import RobotState
from fleet.messaging import topics
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, Status, TaskSpec, Telemetry
from fleet.sim.brain import RobotBrain, RobotParams
from fleet.sim.runner import RobotRunner

from .conftest import MQTT_HOST, MQTT_PORT, MQTT_PROXY_PORT

MAP = from_ascii(["S.........", "..##..##..", "....C....."])


async def test_robot_end_to_end_over_mqtt() -> None:
    rid = "itest-r1"
    brain = RobotBrain(rid, MAP, Cell(9, 2), params=RobotParams(speed_cells_s=10))
    runner = RobotRunner(brain, MQTT_HOST, MQTT_PROXY_PORT, tick_s=0.05)
    got_tel: list[Telemetry] = []
    acks: list[Ack] = []
    async with aiomqtt.Client(MQTT_HOST, MQTT_PORT) as backend:
        await backend.subscribe(f"fleet/{rid}/#", qos=1)
        task = asyncio.create_task(runner.run())
        try:

            async def collect() -> None:
                async for m in backend.messages:
                    t = str(m.topic)
                    if t.endswith("/telemetry"):
                        got_tel.append(Telemetry.model_validate_json(m.payload))  # type: ignore[arg-type]
                    elif t.endswith("/ack"):
                        acks.append(Ack.model_validate_json(m.payload))  # type: ignore[arg-type]
                        if acks[-1].result is AckResult.COMPLETED:
                            return

            col = asyncio.create_task(collect())
            await asyncio.wait_for(runner.connected.wait(), 5)
            await asyncio.sleep(0.3)
            cmd = Command(
                robot_id=rid,
                kind=CommandKind.ASSIGN,
                epoch=1,
                task=TaskSpec(task_id="t1", pickup=(5, 0), dropoff=(0, 0)),
            )
            await backend.publish(topics.cmd(rid), cmd.encode(), qos=1)
            await asyncio.wait_for(col, 10)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    assert got_tel and got_tel[0].state is RobotState.IDLE
    assert [a.result for a in acks] == [AckResult.ACCEPTED, AckResult.COMPLETED]
    assert brain.pos == Cell(0, 0)


async def test_last_will_published_on_power_off() -> None:
    rid = f"itest-{uuid.uuid4().hex[:6]}"
    runner = RobotRunner(RobotBrain(rid, MAP, Cell(0, 2)), MQTT_HOST, MQTT_PROXY_PORT, tick_s=0.1, keepalive=1)
    statuses: list[Status] = []
    async with aiomqtt.Client(MQTT_HOST, MQTT_PORT) as backend:
        await backend.subscribe(topics.status(rid), qos=1)
        task = asyncio.create_task(runner.run())
        await asyncio.wait_for(runner.connected.wait(), 5)

        async def collect() -> None:
            async for m in backend.messages:
                if m.retain:
                    continue  # retained copy from the broker, not a live transition
                statuses.append(Status.model_validate_json(m.payload))  # type: ignore[arg-type]
                if len(statuses) >= 3:
                    return

        col = asyncio.create_task(collect())
        await asyncio.sleep(0.3)
        runner.power_off(1.0)
        await asyncio.wait_for(col, 10)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    # online -> offline (Last-Will, no DISCONNECT sent) -> online again after reconnect, with a new session id
    assert [s.online for s in statuses] == [True, False, True]
    assert statuses[0].session_id != statuses[2].session_id
