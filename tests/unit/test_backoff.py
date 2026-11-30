import random
import statistics

from fleet.sim.backoff import full_jitter


def test_full_jitter_bounds_and_spread() -> None:
    rng = random.Random(7)
    for attempt in range(12):
        cap = min(30.0, 0.5 * 2**attempt)
        xs = [full_jitter(attempt, rng=rng) for _ in range(2000)]
        assert min(xs) >= 0 and max(xs) <= cap
        assert abs(statistics.mean(xs) - cap / 2) < cap * 0.05  # uniform → spread, not a herd
