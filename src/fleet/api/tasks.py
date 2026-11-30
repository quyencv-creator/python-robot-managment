"""Task API (P4-01): create (single/bulk/generated), list, get, cancel, stats."""

import random
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from fleet.api.auth import actor_of
from fleet.domain.geometry import Cell
from fleet.domain.grid import Warehouse
from fleet.storage.repo import NewTask, Repo

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

Coord = tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]]


class TaskIn(BaseModel):
    pickup: Coord
    dropoff: Coord
    priority: int = Field(0, ge=0, le=100)


class TasksIn(BaseModel):
    tasks: list[TaskIn] = Field(min_length=1, max_length=10_000)


class GenerateIn(BaseModel):
    count: int = Field(ge=1, le=10_000)
    seed: int | None = None
    priority: int = Field(0, ge=0, le=100)


def _repo(req: Request) -> Repo:
    return req.app.state.repo  # type: ignore[no-any-return]


def _wh(req: Request) -> Warehouse:
    return req.app.state.warehouse  # type: ignore[no-any-return]


def _check_cells(wh: Warehouse, items: list[TaskIn]) -> None:
    for i, t in enumerate(items):
        for name in ("pickup", "dropoff"):
            c = Cell(*getattr(t, name))
            if not wh.is_free(c):
                raise HTTPException(422, f"tasks[{i}].{name} {tuple(c)} is not a free cell")


@router.post("", status_code=201)
async def create(body: TaskIn | TasksIn, req: Request) -> dict[str, Any]:
    items = body.tasks if isinstance(body, TasksIn) else [body]
    _check_cells(_wh(req), items)
    max_attempts = req.app.state.settings.max_attempts
    ids = await _repo(req).create_tasks([NewTask(t.pickup, t.dropoff, t.priority) for t in items], max_attempts)
    return {"ids": ids}


@router.post("/generate", status_code=201)
async def generate_tasks(body: GenerateIn, req: Request) -> dict[str, Any]:
    """Random pick-cell → station jobs, the typical warehouse workload."""
    wh, rng = _wh(req), random.Random(body.seed)
    new = [
        NewTask(tuple(rng.choice(wh.pick_cells)), tuple(rng.choice(wh.stations)), body.priority)  # type: ignore[arg-type]
        for _ in range(body.count)
    ]
    ids = await _repo(req).create_tasks(new, req.app.state.settings.max_attempts)
    return {"count": len(ids)}


@router.get("")
async def list_tasks(
    req: Request,
    status: str | None = None,
    robot_id: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    return await _repo(req).list_tasks(status, robot_id, limit, offset)


@router.get("/stats")
async def stats(req: Request) -> dict[str, int]:
    return await _repo(req).task_counts()


@router.get("/{task_id}")
async def get_task(task_id: str, req: Request) -> dict[str, Any]:
    t = await _repo(req).get_task(task_id)
    if t is None:
        raise HTTPException(404, "task not found")
    return t


@router.post("/{task_id}/cancel")
async def cancel(task_id: str, req: Request) -> dict[str, Any]:
    repo = _repo(req)
    actor = actor_of(req.state, "api")
    ok, lease = await repo.cancel(task_id, actor=actor)
    if not ok:
        raise HTTPException(409, "task not found or already finished")
    if lease is not None:  # the scheduler sends the abort, fenced by the lease's (robot, epoch)
        await repo.add_operator_command(
            lease.robot_id, "abort", {"task_id": task_id, "epoch": lease.epoch}, actor=actor
        )
    return {"cancelled": task_id, "aborting_robot": lease.robot_id if lease else None}
