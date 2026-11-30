"""Robot read API + operator command API (P4-06, ARCHITECTURE §7.7, D-12).

Operators issue *intents*; nothing here can set a robot's position or state directly. Commands are stored in
``operator_commands`` (audited in ``events``) and delivered by the scheduler with epoch fencing.
"""

from enum import StrEnum
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from fleet.api.auth import actor_of
from fleet.domain.geometry import Cell
from fleet.domain.grid import astar
from fleet.storage.repo import Repo

router = APIRouter(prefix="/api", tags=["robots"])

FIELDS = ("robot_id", "x", "y", "battery", "state", "liveness", "task_id", "epoch", "stuck", "goal", "seen_s_ago")


class OpKind(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    CHARGE = "charge"
    GOTO = "goto"
    MAINTENANCE = "maintenance"
    RETURN_TO_SERVICE = "return_to_service"


class CommandIn(BaseModel):
    kind: OpKind
    target: tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]] | None = None
    actor: str = Field("operator", max_length=64)


def _repo(req: Request) -> Repo:
    return req.app.state.repo  # type: ignore[no-any-return]


def _robots(req: Request) -> dict[str, dict[str, Any]]:
    return {r[0]: dict(zip(FIELDS, r, strict=False)) for r in req.app.state.hub.latest.get("robots", [])}


@router.get("/robots")
async def list_robots(req: Request) -> list[dict[str, Any]]:
    return list(_robots(req).values())


@router.get("/robots/{robot_id}")
async def robot_detail(robot_id: str, req: Request) -> dict[str, Any]:
    r = _robots(req).get(robot_id)
    if r is None:
        raise HTTPException(404, "robot not seen by Fleet State")
    repo = _repo(req)
    flags = (await repo.robot_flags()).get(robot_id, {})
    task = await repo.get_task(r["task_id"]) if r.get("task_id") else None
    path = None
    if r.get("goal"):  # planned route, recomputed here from the robot-reported goal (the robot owns its plan)
        cells = astar(req.app.state.warehouse, Cell(r["x"], r["y"]), Cell(*r["goal"]))
        path = [[c.x, c.y] for c in cells] if cells else None
    return {**r, "flags": flags, "task": task, "path": path, "events": await repo.recent_events(robot_id, 30)}


@router.post("/robots/{robot_id}/commands", status_code=202)
async def send_command(robot_id: str, body: CommandIn, req: Request) -> dict[str, Any]:
    r = _robots(req).get(robot_id)
    if r is None:
        raise HTTPException(404, "robot not seen by Fleet State")
    if r["liveness"] == "OFFLINE":
        raise HTTPException(409, "robot is OFFLINE; command cannot be delivered")
    state = r["state"]
    if body.kind is OpKind.GOTO:
        if body.target is None:
            raise HTTPException(422, "goto needs target [x, y]")
        if not req.app.state.warehouse.is_free(Cell(*body.target)):
            raise HTTPException(422, f"target {body.target} is not a free cell")
    if body.kind in (OpKind.GOTO, OpKind.CHARGE) and state != "IDLE":
        raise HTTPException(409, f"robot is {state}; cancel its task first (POST /api/tasks/{{id}}/cancel)")
    if body.kind is OpKind.MAINTENANCE and state in ("ASSIGNED", "BUSY"):
        raise HTTPException(409, f"robot is {state}; cancel or let the task finish first")
    if (
        body.kind is OpKind.RETURN_TO_SERVICE
        and state not in ("FAULTED", "MAINTENANCE")
        and not (await _repo(req).robot_flags()).get(robot_id, {}).get("maintenance")
    ):
        raise HTTPException(409, f"robot is {state}; nothing to return from")
    args: dict[str, Any] = {"target": list(body.target)} if body.target else {}
    repo = _repo(req)
    await repo.ensure_robots([robot_id])  # seen by Fleet State but maybe not yet registered by the scheduler
    actor = actor_of(req.state, body.actor)  # authenticated identity wins over what the client claims
    cid = await repo.add_operator_command(robot_id, body.kind.value, args, actor)
    return {"command_id": cid, "status": "PENDING"}


@router.get("/commands/{command_id}")
async def command_status(command_id: int, req: Request) -> dict[str, Any]:
    c = await _repo(req).get_operator_command(command_id)
    if c is None:
        raise HTTPException(404)
    return c
