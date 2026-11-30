"""Fleet-wide invariants checked after every chaos scenario (P5-05)."""

from typing import Any

import sqlalchemy as sa

from fleet.storage.repo import Repo
from fleet.storage.schema import assignments, tasks


async def check_invariants(repo: Repo) -> dict[str, Any]:
    async with repo.engine.connect() as c:
        status = dict((await c.execute(sa.select(tasks.c.status, sa.func.count()).group_by(tasks.c.status))).all())
        bad_failed = (
            await c.execute(
                sa.select(sa.func.count())
                .select_from(tasks)
                .where(tasks.c.status == "FAILED", tasks.c.attempt < tasks.c.max_attempts)
            )
        ).scalar()
        double_done = (
            await c.execute(
                sa.text(
                    "select count(*) from (select task_id from assignments where ended_reason='completed' "
                    "group by task_id having count(*) > 1) x"
                )
            )
        ).scalar()
        completed_leases = (
            await c.execute(
                sa.select(sa.func.count()).select_from(assignments).where(assignments.c.ended_reason == "completed")
            )
        ).scalar()
        a = assignments
        b = assignments.alias("b")
        overlap = (
            await c.execute(
                sa.select(sa.func.count()).select_from(
                    a.join(
                        b,
                        sa.and_(
                            a.c.task_id == b.c.task_id,
                            a.c.id < b.c.id,
                            b.c.assigned_at < sa.func.coalesce(a.c.ended_at, sa.func.now()),
                        ),
                    )
                )
            )
        ).scalar()
        active_left = (
            await c.execute(sa.select(sa.func.count()).select_from(assignments).where(assignments.c.active))
        ).scalar()
    report = {
        "status": status,
        "failed_early": bad_failed,
        "double_completion": double_done,
        "overlapping_ownership": overlap,
        "completed_leases": completed_leases,
        "active_left": active_left,
    }
    assert set(status) <= {"COMPLETED", "FAILED"}, f"task lost / stuck: {report}"
    assert bad_failed == 0, report
    assert double_done == 0 and completed_leases == status.get("COMPLETED", 0), report
    assert overlap == 0, f"two robots owned one task at once: {report}"
    assert active_left == 0, report
    return report
