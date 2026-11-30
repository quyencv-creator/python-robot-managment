import random

from fleet.scheduler.strategy import Candidate, Job, greedy, matching, total_distance


def test_greedy_picks_nearest_and_respects_limit() -> None:
    jobs = [Job("t1", 0, 0), Job("t2", 10, 0)]
    cands = [Candidate("far", 20, 0, 100), Candidate("near", 1, 0, 100)]
    assert greedy(jobs, cands, 10) == [("t1", "near"), ("t2", "far")]
    assert greedy(jobs, cands, 1) == [("t1", "near")]
    assert greedy(jobs, [], 5) == [] and greedy([], cands, 5) == []


def test_battery_penalty_breaks_ties() -> None:
    jobs = [Job("t1", 5, 5)]
    cands = [Candidate("low", 5, 6, 35), Candidate("full", 5, 4, 100)]
    assert greedy(jobs, cands, 1) == [("t1", "full")]


def test_matching_beats_greedy_on_the_classic_trap() -> None:
    # greedy gives t1 the robot t2 needs; matching sees the whole batch
    jobs = [Job("t1", 5, 0), Job("t2", 0, 0)]
    cands = [Candidate("a", 1, 0, 100), Candidate("b", 9, 0, 100)]
    g, m = greedy(jobs, cands, 10), matching(jobs, cands, 10)
    assert total_distance(m, jobs, cands) < total_distance(g, jobs, cands)
    assert sorted(m) == [("t1", "b"), ("t2", "a")]


def test_matching_rectangular_and_one_robot_per_task() -> None:
    rng = random.Random(3)
    jobs = [Job(f"t{i}", rng.randrange(100), rng.randrange(50)) for i in range(30)]
    cands = [Candidate(f"r{i}", rng.randrange(100), rng.randrange(50), 80) for i in range(12)]
    m = matching(jobs, cands, 100)
    assert len(m) == 12
    assert len({r for _, r in m}) == 12 and len({t for t, _ in m}) == 12
    assert {t for t, _ in m} == {f"t{i}" for i in range(12)}  # queue head only
