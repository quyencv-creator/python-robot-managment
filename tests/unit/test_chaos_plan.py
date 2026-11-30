from pathlib import Path

import pytest
from pydantic import ValidationError

from fleet.sim.chaos import Scenario, plan, zone_of

IDS = [f"r{i:05d}" for i in range(300)]


def sc(seed: int = 1) -> Scenario:
    return Scenario.model_validate(
        {
            "name": "t",
            "seed": seed,
            "steps": [
                {"at": 5, "action": "power_off", "select": {"fraction": 0.1}, "duration": 10},
                {"at": 1, "action": "stuck", "select": {"count": 7}},
                {"at": 2, "action": "mute", "select": {"zone": "mqtt_b"}},
                {"at": 3, "action": "partition", "zone": "mqtt_c", "duration": 4},
            ],
        }
    )


def test_same_seed_same_plan_different_seed_differs() -> None:
    a, b, c = plan(sc(1), IDS, 3), plan(sc(1), IDS, 3), plan(sc(2), IDS, 3)
    assert a == b and a != c


def test_selection_and_ordering() -> None:
    p = plan(sc(), IDS, 3)
    assert [s.action for s in p] == ["stuck", "mute", "partition", "power_off"]  # sorted by time
    stuck, mute, part, off = p
    assert len(stuck.robots) == 7 and len(off.robots) == 30
    assert set(mute.robots) == {r for i, r in enumerate(IDS) if zone_of(i, 3) == "mqtt_b"} and len(mute.robots) == 100
    assert part.robots == () and part.zone == "mqtt_c"


def test_plan_independent_of_shard() -> None:
    # every shard plans with the full fleet list → identical targets everywhere
    assert plan(sc(5), IDS, 3) == plan(sc(5), list(IDS), 3)


def test_invalid_scenarios_rejected() -> None:
    with pytest.raises(ValidationError):
        Scenario.model_validate({"name": "x", "steps": [{"at": 1, "action": "meteor"}]})
    with pytest.raises(ValidationError):
        Scenario.model_validate({"name": "x", "steps": [{"at": 1, "action": "mute", "select": {"fraction": 2}}]})


def test_shipped_scenarios_parse() -> None:
    files = sorted(Path("scenarios").glob("*.yaml"))
    assert len(files) >= 4
    for f in files:
        assert Scenario.load(f).steps
