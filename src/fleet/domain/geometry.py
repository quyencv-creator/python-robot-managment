"""Grid cells."""

from typing import NamedTuple


class Cell(NamedTuple):
    x: int
    y: int


def manhattan(a: Cell, b: Cell) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)
