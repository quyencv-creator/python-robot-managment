"""Exponential backoff with full jitter (PS-08): spreads reconnects after an outage."""

import random


def full_jitter(attempt: int, base: float = 0.5, cap: float = 30.0, rng: random.Random | None = None) -> float:
    r = rng or random
    return r.uniform(0, min(cap, base * 2**attempt))
