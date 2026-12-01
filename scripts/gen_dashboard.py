"""Generate deploy/grafana/dashboards/fleet.json (P6-02). Edit here, not in the JSON."""

import json
from pathlib import Path
from typing import Any

DS = {"type": "prometheus", "uid": "prometheus"}
_id = 0


def panel(
    title: str,
    exprs: list[tuple[str, str]],
    x: int,
    y: int,
    w: int = 8,
    h: int = 7,
    unit: str = "short",
    kind: str = "timeseries",
    stack: bool = False,
    desc: str = "",
) -> dict[str, Any]:
    global _id
    _id += 1
    p: dict[str, Any] = {
        "id": _id,
        "type": kind,
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [
            {"refId": chr(65 + i), "expr": e, "legendFormat": leg, "datasource": DS} for i, (e, leg) in enumerate(exprs)
        ],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
    }
    if kind == "timeseries":
        p["fieldConfig"]["defaults"]["custom"] = {
            "stacking": {"mode": "normal" if stack else "none"},
            "fillOpacity": 30 if stack else 8,
            "lineWidth": 1,
        }
    if kind == "stat":
        p["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "area"}
    return p


def row(title: str, y: int) -> dict[str, Any]:
    global _id
    _id += 1
    return {
        "id": _id,
        "type": "row",
        "title": title,
        "collapsed": False,
        "gridPos": {"x": 0, "y": y, "w": 24, "h": 1},
        "panels": [],
    }


def q(h: str, p: str = "0.95", win: str = "1m") -> str:
    return f"histogram_quantile({p}, sum by (le) (rate({h}_bucket[{win}])))"


panels = [
    row("Fleet", 0),
    panel(
        "Robots online",
        [('sum(fleet_robots) - sum(fleet_robots{state=~"SUSPECT|OFFLINE"})', "")],
        0,
        1,
        4,
        4,
        kind="stat",
    ),
    panel(
        "Working",
        [('sum(fleet_robots{state=~"BUSY|ASSIGNED"}) / sum(fleet_robots)', "")],
        4,
        1,
        4,
        4,
        unit="percentunit",
        kind="stat",
    ),
    panel(
        "Silent (suspect+offline)",
        [('sum(fleet_robots{state=~"SUSPECT|OFFLINE"}) or vector(0)', "")],
        8,
        1,
        4,
        4,
        kind="stat",
    ),
    panel(
        "DEGRADED",
        [("max(sched_degraded) or vector(0)", "")],
        12,
        1,
        4,
        4,
        kind="stat",
        desc="1 = mass outage, reassignment frozen (D-18)",
    ),
    panel("Scheduler leader", [("max(sched_is_leader) or vector(0)", "")], 16, 1, 4, 4, kind="stat"),
    panel("Tasks done / min", [('sum(rate(tasks_total{status="COMPLETED"}[5m])) * 60', "")], 20, 1, 4, 4, kind="stat"),
    panel("Robots by state", [("sum by (state) (fleet_robots)", "{{state}}")], 0, 5, 12, 8, stack=True),
    panel("Robot events / s", [("sum by (kind) (rate(fleet_robot_events_total[1m]))", "{{kind}}")], 12, 5, 12, 8),
    row("Ingest (Fleet State)", 13),
    panel(
        "Telemetry msgs/s",
        [
            ("rate(fleet_telemetry_msgs_total[1m])", "processed"),
            ("rate(fleet_telemetry_shed_total[1m])", "shed (overload)"),
            ("sum(rate(fleet_telemetry_dropped_total[1m]))", "dropped (stale/invalid)"),
        ],
        0,
        14,
    ),
    panel(
        "Ingest lag",
        [(q("fleet_ingest_lag_seconds", "0.5"), "p50"), (q("fleet_ingest_lag_seconds"), "p95")],
        8,
        14,
        unit="s",
    ),
    panel(
        "Ingest backlog & liveness holds",
        [
            ("fleet_ingest_queue_depth", "queue depth"),
            ("rate(fleet_liveness_held_total[1m]) * 60", "liveness holds/min"),
            ("increase(fleet_robot_events_dropped_total[5m])", "events dropped"),
        ],
        16,
        14,
    ),
    row("Scheduler", 21),
    panel(
        "Command → ack",
        [(q("sched_cmd_ack_seconds", "0.5"), "p50"), (q("sched_cmd_ack_seconds"), "p95")],
        0,
        22,
        unit="s",
    ),
    panel(
        "Queue wait (created → assigned)",
        [
            (q("sched_assign_latency_seconds", "0.5", "5m"), "p50"),
            (q("sched_assign_latency_seconds", "0.95", "5m"), "p95"),
        ],
        8,
        22,
        unit="s",
    ),
    panel(
        "Task end-to-end",
        [(q("task_e2e_seconds", "0.5", "5m"), "p50"), (q("task_e2e_seconds", "0.95", "5m"), "p95")],
        16,
        22,
        unit="s",
    ),
    panel(
        "Reassignments / min by reason",
        [
            ("sum by (reason) (rate(sched_reassignments_total[5m])) * 60", "{{reason}}"),
            ("rate(sched_reassignments_suppressed_total[5m]) * 60", "suppressed (DEGRADED)"),
        ],
        0,
        29,
        12,
        8,
    ),
    panel(
        "Scheduler tick",
        [(q("sched_tick_seconds", "0.5"), "p50"), (q("sched_tick_seconds", "0.99"), "p99")],
        12,
        29,
        6,
        8,
        unit="s",
    ),
    panel("Tasks terminal / min", [("sum by (status) (rate(tasks_total[5m])) * 60", "{{status}}")], 18, 29, 6, 8),
    row("Edges & cost", 37),
    panel("API writes throttled / min", [("rate(api_throttled_total[5m]) * 60", "429s")], 0, 38),
    panel(
        "Process CPU (cores)", [('rate(process_cpu_seconds_total{job=~"fleet|fleet-host"}[1m])', "{{instance}}")], 8, 38
    ),
    panel(
        "Process memory",
        [('process_resident_memory_bytes{job=~"fleet|fleet-host"}', "{{instance}}")],
        16,
        38,
        unit="bytes",
    ),
]

dash = {
    "uid": "fleet-overview",
    "title": "Fleet overview",
    "tags": ["fleet"],
    "timezone": "browser",
    "schemaVersion": 39,
    "version": 1,
    "refresh": "5s",
    "time": {"from": "now-30m", "to": "now"},
    "panels": panels,
    "templating": {"list": []},
    "annotations": {"list": []},
}
out = Path(__file__).resolve().parents[1] / "deploy/grafana/dashboards/fleet.json"
out.write_text(json.dumps(dash, indent=2) + "\n")
print(f"wrote {out} ({len(panels)} panels)")
