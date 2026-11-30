"""Fleet KPIs for the operator console (ARCHITECTURE §7.7): live robot counts + task flow over a time window."""

from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Query, Request

from fleet.storage.repo import Repo

router = APIRouter(prefix="/api", tags=["kpis"])

SQL = sa.text("""
with w as (select now() - make_interval(secs => :win) as since)
select
  (select count(*) from tasks, w where status = 'COMPLETED' and finished_at >= w.since) as completed,
  (select count(*) from tasks, w where status = 'FAILED' and finished_at >= w.since) as failed,
  (select avg(extract(epoch from finished_at - created_at)) from tasks, w
     where status = 'COMPLETED' and finished_at >= w.since) as avg_e2e_s,
  (select percentile_cont(0.95) within group (order by extract(epoch from assigned_at - created_at))
     from tasks, w where assigned_at >= w.since) as p95_wait_s,
  (select count(*) from events, w where kind = 'task_released' and ts >= w.since) as reassignments,
  (select count(*) from events, w where kind = 'robot_offline' and ts >= w.since) as offline_detections,
  (select count(*) from events, w where kind = 'stale_epoch_abort' and ts >= w.since) as fenced,
  (select count(*) from tasks where status = 'PENDING') as queue,
  (select count(*) from assignments where active) as active_leases
""")


@router.get("/kpis")
async def kpis(req: Request, window_s: int = Query(300, ge=10, le=86_400)) -> dict[str, Any]:
    repo: Repo = req.app.state.repo
    async with repo.engine.connect() as c:
        row = (await c.execute(SQL, {"win": window_s})).mappings().one()
    snap = req.app.state.hub.latest
    counts: dict[str, int] = snap.get("counts", {})
    robots = sum(counts.values())
    working = counts.get("BUSY", 0) + counts.get("ASSIGNED", 0)
    out = {
        k: (round(float(v), 1) if isinstance(v, float) or (v is not None and not isinstance(v, int)) else v)
        for k, v in row.items()
    }
    return {
        "window_s": window_s,
        "robots": robots,
        "robots_by_state": counts,
        "utilization": round(working / robots, 3) if robots else 0.0,
        "degraded": bool(snap.get("degraded", False)),
        "throughput_per_min": round(int(out["completed"] or 0) * 60 / window_s, 1),
        **out,
    }
