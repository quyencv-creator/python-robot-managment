"""P5-03 scale benchmark: N idle robots → Fleet State. Measures throughput, latency, CPU, memory, DB writes.

Usage: uv run python scripts/bench.py --robots 1000 5000 10000 [--idle-heartbeat 5] [--measure 40]
Needs the docker stack up. Starts its own fleet-state + fleet-sim processes; reports a markdown table row per N.
"""

import argparse
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

FS_METRICS = "http://127.0.0.1:9101/metrics"


def scrape() -> dict[str, float]:
    out: dict[str, float] = {}
    for line in urllib.request.urlopen(FS_METRICS, timeout=5).read().decode().splitlines():
        if line.startswith("#"):
            continue
        k, _, v = line.rpartition(" ")
        out[k] = float(v)
    return out


def cpu_seconds(pids: list[int]) -> float:
    tck = os.sysconf("SC_CLK_TCK")
    total = 0.0
    for pid in pids:
        try:
            f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            total += (int(f[11]) + int(f[12])) / tck
        except (FileNotFoundError, ProcessLookupError):
            pass
    return total


def rss_mb(pids: list[int]) -> float:
    total = 0
    for pid in pids:
        try:
            m = re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())
            total += int(m.group(1)) if m else 0
        except FileNotFoundError:
            pass
    return total / 1024


def tree(pid: int) -> list[int]:
    kids = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [pid] + [p for k in kids for p in tree(int(k))]


class DockerCpu(threading.Thread):
    """Average container CPU (cores) via repeated `docker stats` (cgroups of Docker Desktop are not visible here)."""

    NAMES = ("fleet-mosquitto-1", "fleet-toxiproxy-1", "fleet-postgres-1")

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.samples: dict[str, list[float]] = {n: [] for n in self.NAMES}
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            out = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}", *self.NAMES],
                capture_output=True,
                text=True,
            ).stdout
            for line in out.splitlines():
                name, pct = line.split()
                self.samples[name].append(float(pct.rstrip("%")) / 100)

    def mean(self, name: str) -> float:
        xs = self.samples[name]
        return sum(xs) / len(xs) if xs else float("nan")


def pg_commits() -> int:
    q = "select xact_commit from pg_stat_database where datname='fleet'"
    out = subprocess.run(
        ["docker", "exec", "fleet-postgres-1", "psql", "-tAU", "fleet", "-c", q], capture_output=True, text=True
    )
    return int(out.stdout.strip() or 0)


def hist_p95(m: dict[str, float], m0: dict[str, float], name: str) -> float:
    buckets = sorted(
        (float(re.search(r'le="([^"]+)"', k).group(1)), v - m0.get(k, 0))  # type: ignore[union-attr]
        for k, v in m.items()
        if k.startswith(f"{name}_bucket")
    )
    total = buckets[-1][1] if buckets else 0
    for le, c in buckets:
        if total and c >= 0.95 * total:
            return le
    return float("nan")


def run(n: int, idle_hb: float, measure: float, snapshot_s: float) -> str:
    env = {**os.environ, "FLEET_LOG_LEVEL": "WARNING", "FLEET_SNAPSHOT_EVERY_S": str(snapshot_s)}
    procs = max(1, min(12, n // 1000))
    fs = subprocess.Popen(
        ["uv", "run", "fleet-state"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    time.sleep(4)
    sim = subprocess.Popen(
        [
            "uv",
            "run",
            "fleet-sim",
            "--robots",
            f"0-{n - 1}",
            "--procs",
            str(procs),
            "--ports",
            "21883,21884,21885",
            "--idle-heartbeat",
            str(idle_hb),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            time.sleep(2)
            try:
                if (
                    scrape().get('fleet_robots{state="IDLE"}', 0) + scrape().get('fleet_robots{state="CHARGING"}', 0)
                    >= n * 0.99
                ):
                    break
            except OSError:
                pass
        time.sleep(max(5.0, idle_hb * 2))  # settle
        fs_pids, sim_pids = tree(fs.pid), tree(sim.pid)
        m0, c_fs0, c_sim0 = scrape(), cpu_seconds(fs_pids), cpu_seconds(sim_pids)
        x0, t0 = pg_commits(), time.time()
        dock = DockerCpu()
        dock.start()
        time.sleep(measure)
        dock.stop.set()
        m1, dt = scrape(), time.time() - t0
        rate = (m1["fleet_telemetry_msgs_total"] - m0["fleet_telemetry_msgs_total"]) / dt
        shed = (m1.get("fleet_telemetry_shed_total", 0) - m0.get("fleet_telemetry_shed_total", 0)) / dt
        seen = sum(v for k, v in m1.items() if k.startswith("fleet_robots{"))
        row = (
            f"| {n:,} | {idle_hb:g} s | {int(seen):,} | {rate:,.0f} | {shed:,.0f} | "
            f"{hist_p95(m1, m0, 'fleet_ingest_lag_seconds')} | "
            f"{(cpu_seconds(fs_pids) - c_fs0) / dt:.2f} | {(cpu_seconds(sim_pids) - c_sim0) / dt:.2f} | "
            f"{dock.mean('fleet-mosquitto-1'):.2f} | {dock.mean('fleet-toxiproxy-1'):.2f} | "
            f"{dock.mean('fleet-postgres-1'):.2f} | "
            f"{rss_mb(fs_pids):.0f} | {rss_mb(sim_pids):.0f} | {(pg_commits() - x0) / dt:.1f} |"
        )
        print(row, flush=True)
        return row
    finally:
        for p in (sim, fs):
            os.killpg(p.pid, signal.SIGTERM)
        for p in (sim, fs):
            p.wait(30)
        time.sleep(3)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--robots", type=int, nargs="+", default=[1000, 5000, 10000])
    a.add_argument("--idle-heartbeat", type=float, nargs="+", default=[1.0])
    a.add_argument("--measure", type=float, default=40)
    a.add_argument("--snapshot-s", type=float, default=30)
    args = a.parse_args()
    print(
        "| robots | idle hb | seen | processed msgs/s | shed msgs/s | ingest lag p95 (s) | fleet-state cores | "
        "sim cores | "
        "mosquitto cores | toxiproxy cores | postgres cores | fleet-state MB | sim MB | DB commits/s |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    sys.stdout.flush()
    for n in args.robots:
        for hb in args.idle_heartbeat:
            run(n, hb, args.measure, args.snapshot_s)


if __name__ == "__main__":
    main()
