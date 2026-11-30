from fleet.domain.grid import generate
from fleet.sim.fleet import SimConfig, build_robots, parse_range, robot_id


def test_parse_range_and_ids() -> None:
    assert list(parse_range("3-5")) == [3, 4, 5]
    assert list(parse_range("7")) == [7]
    assert robot_id(42) == "r00042"


def test_robots_deterministic_regardless_of_sharding() -> None:
    wh = generate(60, 40)
    whole = {b.robot_id: (b.pos, b.battery) for b in build_robots(SimConfig(ids=range(0, 20)), wh)}
    shard = {b.robot_id: (b.pos, b.battery) for b in build_robots(SimConfig(ids=range(0, 20)[1::3]), wh)}
    assert all(whole[k] == v for k, v in shard.items())
    assert all(wh.is_free(p) for p, _ in whole.values())
