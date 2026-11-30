"""P4-04: compare greedy vs min-cost matching on warehouse-like batches (travel to pickup, runtime)."""

import random
import statistics
import time

from fleet.domain.grid import generate
from fleet.scheduler.strategy import Candidate, Job, greedy, matching, total_distance


def main() -> None:
    wh = generate(200, 100)
    free = wh.free_cells()
    print("| idle robots | tasks | greedy dist/task | matching dist/task | saving | greedy ms | matching ms |")
    print("|---|---|---|---|---|---|---|")
    for n_r, n_t in ((50, 50), (200, 100), (500, 500), (1000, 500)):
        g_d, m_d, g_t, m_t = [], [], [], []
        for seed in range(5):
            rng = random.Random(seed)
            cands = [Candidate(f"r{i}", *rng.choice(free), rng.uniform(30, 100)) for i in range(n_r)]
            jobs = [Job(f"t{i}", *rng.choice(wh.pick_cells)) for i in range(n_t)]
            t0 = time.perf_counter()
            g = greedy(jobs, cands, 500)
            t1 = time.perf_counter()
            m = matching(jobs, cands, 500)
            t2 = time.perf_counter()
            g_d.append(total_distance(g, jobs, cands) / len(g))
            m_d.append(total_distance(m, jobs, cands) / len(m))
            g_t.append((t1 - t0) * 1000)
            m_t.append((t2 - t1) * 1000)
        gd, md = statistics.mean(g_d), statistics.mean(m_d)
        print(
            f"| {n_r} | {n_t} | {gd:.1f} | {md:.1f} | {100 * (gd - md) / gd:.0f}% | "
            f"{statistics.mean(g_t):.1f} | {statistics.mean(m_t):.1f} |"
        )


if __name__ == "__main__":
    main()
