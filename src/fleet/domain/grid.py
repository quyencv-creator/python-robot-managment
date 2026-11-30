"""Warehouse grid and A* path planning (ARCHITECTURE §7.1).

The grid is a flat ``bytearray`` (0 = free, 1 = blocked) indexed ``y * width + x`` — cheap to copy into every
simulator process and fast to scan. Robots move 4-connected, one cell per step; robots may share cells in v1.
"""

import heapq
import random
from collections.abc import Iterable
from dataclasses import dataclass, field

from fleet.domain.geometry import Cell, manhattan

FREE, SHELF = 0, 1


@dataclass(slots=True)
class Warehouse:
    width: int
    height: int
    blocked: bytearray
    stations: list[Cell] = field(default_factory=list)  # drop-off points
    chargers: list[Cell] = field(default_factory=list)
    pick_cells: list[Cell] = field(default_factory=list)  # free cells next to shelves

    def in_bounds(self, c: Cell) -> bool:
        return 0 <= c.x < self.width and 0 <= c.y < self.height

    def is_free(self, c: Cell) -> bool:
        return self.in_bounds(c) and self.blocked[c.y * self.width + c.x] == FREE

    def neighbors(self, c: Cell) -> Iterable[Cell]:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = Cell(c.x + dx, c.y + dy)
            if self.is_free(n):
                yield n

    def free_cells(self) -> list[Cell]:
        w = self.width
        return [Cell(i % w, i // w) for i, b in enumerate(self.blocked) if b == FREE]

    def to_dict(self) -> dict[str, object]:
        return {
            "width": self.width,
            "height": self.height,
            "blocked": [i for i, b in enumerate(self.blocked) if b],
            "stations": self.stations,
            "chargers": self.chargers,
        }


def from_ascii(rows: list[str]) -> Warehouse:
    """``#`` shelf, ``S`` station, ``C`` charger, anything else free. Row 0 is y = 0."""
    h, w = len(rows), max(len(r) for r in rows)
    wh = Warehouse(w, h, bytearray(w * h))
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "#":
                wh.blocked[y * w + x] = SHELF
            elif ch == "S":
                wh.stations.append(Cell(x, y))
            elif ch == "C":
                wh.chargers.append(Cell(x, y))
    wh.pick_cells = _pick_cells(wh)
    return wh


def generate(width: int = 200, height: int = 100) -> Warehouse:
    """Deterministic layout: 2-wide shelf columns separated by 4-wide aisles, cross aisles every 12 rows,
    stations on the left edge, chargers along the bottom edge."""
    wh = Warehouse(width, height, bytearray(width * height))
    for y in range(3, height - 3):
        if y % 12 in (0, 1):
            continue  # cross aisle
        for x in range(6, width - 3):
            if (x - 6) % 6 in (0, 1):
                wh.blocked[y * width + x] = SHELF
    wh.stations = [Cell(1, y) for y in range(4, height - 4, 6)]
    wh.chargers = [Cell(x, height - 1) for x in range(8, width - 3, 5)]
    wh.pick_cells = _pick_cells(wh)
    return wh


def _pick_cells(wh: Warehouse) -> list[Cell]:
    out = []
    for c in wh.free_cells():
        for dx in (1, -1):
            n = Cell(c.x + dx, c.y)
            if wh.in_bounds(n) and not wh.is_free(n):
                out.append(c)
                break
    return out


def astar(wh: Warehouse, start: Cell, goal: Cell) -> list[Cell] | None:
    """Shortest 4-connected path ``[start, ..., goal]`` or ``None`` if unreachable.

    Ties on f are broken toward larger g (closer to the goal), which keeps expansions near the path length on
    open warehouse grids without losing optimality (the heuristic stays admissible).
    """
    if not (wh.is_free(start) and wh.is_free(goal)):
        return None
    if start == goal:
        return [start]
    w, blocked = wh.width, wh.blocked
    gx, gy = goal
    s_idx, g_idx = start.y * w + start.x, goal.y * w + goal.x
    g_cost = {s_idx: 0}
    parent: dict[int, int] = {}
    open_: list[tuple[int, int, int]] = [(manhattan(start, goal), 0, s_idx)]
    h_max = wh.height
    while open_:
        _, neg_g, cur = heapq.heappop(open_)
        if cur == g_idx:
            path = [cur]
            while cur in parent:
                cur = parent[cur]
                path.append(cur)
            return [Cell(i % w, i // w) for i in reversed(path)]
        g = -neg_g
        if g > g_cost[cur]:
            continue
        cx, cy = cur % w, cur // w
        ng = g + 1
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h_max:
                ni = ny * w + nx
                if blocked[ni] == FREE and ng < g_cost.get(ni, 1 << 30):
                    g_cost[ni] = ng
                    parent[ni] = cur
                    heapq.heappush(open_, (ng + abs(nx - gx) + abs(ny - gy), -ng, ni))
    return None


def random_free(wh: Warehouse, rng: random.Random) -> Cell:
    while True:
        c = Cell(rng.randrange(wh.width), rng.randrange(wh.height))
        if wh.is_free(c):
            return c
