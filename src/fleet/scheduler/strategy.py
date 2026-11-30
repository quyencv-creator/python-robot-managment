"""Assignment strategies (ARCHITECTURE §7.4). Pure functions over arrays; no I/O.

cost(robot, task) = travel distance to pickup (Manhattan) + battery penalty - priority bonus.
* ``greedy``   — tasks in queue order, each takes its cheapest free robot (O(T·R) vectorised).
* ``matching`` — min-total-cost bipartite matching per tick (Hungarian, scipy) over the queue head.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment  # type: ignore[import-untyped]

BATTERY_WEIGHT = 0.5  # cells of travel one battery-percent below 100 is worth
PRIORITY_WEIGHT = 10.0


@dataclass(frozen=True, slots=True)
class Candidate:
    robot_id: str
    x: int
    y: int
    battery: float


@dataclass(frozen=True, slots=True)
class Job:
    task_id: str
    px: int
    py: int
    priority: int = 0


def cost_matrix(jobs: Sequence[Job], cands: Sequence[Candidate]) -> NDArray[np.float64]:
    jx = np.array([j.px for j in jobs], dtype=np.float64)[:, None]
    jy = np.array([j.py for j in jobs], dtype=np.float64)[:, None]
    jp = np.array([j.priority for j in jobs], dtype=np.float64)[:, None]
    rx = np.array([c.x for c in cands], dtype=np.float64)[None, :]
    ry = np.array([c.y for c in cands], dtype=np.float64)[None, :]
    rb = np.array([c.battery for c in cands], dtype=np.float64)[None, :]
    return np.abs(jx - rx) + np.abs(jy - ry) + (100 - rb) * BATTERY_WEIGHT - jp * PRIORITY_WEIGHT


def greedy(jobs: Sequence[Job], cands: Sequence[Candidate], limit: int) -> list[tuple[str, str]]:
    if not jobs or not cands:
        return []
    cost = cost_matrix(jobs, cands)
    taken = np.zeros(len(cands), dtype=bool)
    out: list[tuple[str, str]] = []
    for i, job in enumerate(jobs):
        if len(out) >= limit or taken.all():
            break
        row = np.where(taken, np.inf, cost[i])
        k = int(np.argmin(row))
        taken[k] = True
        out.append((job.task_id, cands[k].robot_id))
    return out


def matching(jobs: Sequence[Job], cands: Sequence[Candidate], limit: int) -> list[tuple[str, str]]:
    if not jobs or not cands:
        return []
    head = list(jobs[: min(limit, len(cands))])  # queue order decides *which* tasks; matching decides *who*
    rows, cols = linear_sum_assignment(cost_matrix(head, cands))
    return [(head[r].task_id, cands[c].robot_id) for r, c in zip(rows, cols, strict=True)]


STRATEGIES = {"greedy": greedy, "matching": matching}


def total_distance(pairs: Sequence[tuple[str, str]], jobs: Sequence[Job], cands: Sequence[Candidate]) -> int:
    jm = {j.task_id: j for j in jobs}
    cm = {c.robot_id: c for c in cands}
    return sum(abs(jm[t].px - cm[r].x) + abs(jm[t].py - cm[r].y) for t, r in pairs)
