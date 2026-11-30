import itertools
import random
import time

from fleet.domain.geometry import Cell
from fleet.domain.grid import astar, from_ascii, generate

MAZE = [
    "S.....",
    ".####.",
    ".#..#.",
    ".#..#C",
    "......",
]


def test_ascii_parse() -> None:
    wh = from_ascii(MAZE)
    assert (wh.width, wh.height) == (6, 5)
    assert wh.stations == [Cell(0, 0)] and wh.chargers == [Cell(5, 3)]
    assert not wh.is_free(Cell(1, 1)) and wh.is_free(Cell(2, 2))


def test_shortest_path_length_and_validity() -> None:
    wh = from_ascii(MAZE)
    path = astar(wh, Cell(0, 0), Cell(5, 4))
    assert path is not None and len(path) - 1 == 9
    for a, b in itertools.pairwise(path):
        assert abs(a.x - b.x) + abs(a.y - b.y) == 1 and wh.is_free(b)


def test_enclosed_goal_reachable_via_bottom() -> None:
    wh = from_ascii(MAZE)
    path = astar(wh, Cell(0, 0), Cell(2, 3))
    assert path is not None and path[-1] == Cell(2, 3)


def test_unreachable_and_blocked() -> None:
    wh = from_ascii(["..#..", "..#..", "..#.."])
    assert astar(wh, Cell(0, 0), Cell(4, 0)) is None
    assert astar(wh, Cell(0, 0), Cell(2, 0)) is None  # goal is a shelf
    assert astar(wh, Cell(1, 1), Cell(1, 1)) == [Cell(1, 1)]


def test_generated_layout_connected_and_fast() -> None:
    wh = generate(200, 100)
    assert wh.stations and wh.chargers and wh.pick_cells
    rng = random.Random(1)
    pairs = [(rng.choice(wh.pick_cells), rng.choice(wh.stations)) for _ in range(100)]
    t0 = time.perf_counter()
    for a, b in pairs:
        assert astar(wh, a, b) is not None
    avg_ms = (time.perf_counter() - t0) / len(pairs) * 1000
    print(f"avg astar 200x100: {avg_ms:.2f} ms")
    assert avg_ms < 5
