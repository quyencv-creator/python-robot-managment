"""Prometheus metrics (ARCHITECTURE §10.1). All fleet metrics are defined here so names stay consistent."""

from prometheus_client import Counter, Gauge, Histogram, start_http_server

ROBOTS_BY_STATE = Gauge("fleet_robots", "Robots by backend state", ["state"])
TELEMETRY_MSGS = Counter("fleet_telemetry_msgs_total", "Telemetry messages received")
TELEMETRY_DROPPED = Counter("fleet_telemetry_dropped_total", "Telemetry dropped", ["reason"])
INGEST_QUEUE = Gauge("fleet_ingest_queue_depth", "Messages waiting in the ingest queue")
CMD_ACK = Histogram(
    "sched_cmd_ack_seconds", "Command publish to robot ack", buckets=(0.01, 0.05, 0.1, 0.2, 0.5, 1, 2, 5)
)
TELEMETRY_SHED = Counter("fleet_telemetry_shed_total", "Telemetry shed under overload")
INGEST_LAG = Histogram(
    "fleet_ingest_lag_seconds", "Robot timestamp to ingest", buckets=(0.01, 0.05, 0.1, 0.2, 0.5, 1, 2, 5)
)
OFFLINE_DETECTION = Histogram(
    "fleet_offline_detection_seconds", "last_seen to OFFLINE verdict", buckets=(1, 2, 5, 8, 10, 12, 15, 30)
)
ROBOT_EVENTS = Counter("fleet_robot_events_total", "Robot events emitted", ["kind"])
ROBOT_EVENTS_DROPPED = Counter("fleet_robot_events_dropped_total", "Events dropped: outbound queue full")
ASSIGN_LATENCY = Histogram("sched_assign_latency_seconds", "Task created to assigned")
REASSIGNMENTS = Counter("sched_reassignments_total", "Task reassignments", ["reason"])
TASKS = Counter("tasks_total", "Task terminal transitions", ["status"])
TASK_E2E = Histogram("task_e2e_seconds", "Task created to completed", buckets=(5, 10, 20, 30, 60, 120, 300, 600))
SCHED_TICK = Histogram("sched_tick_seconds", "Scheduler tick duration")
SCHED_LEADER = Gauge("sched_is_leader", "1 if this scheduler holds leadership")


def start_metrics_server(port: int) -> None:
    start_http_server(port)


API_THROTTLED = Counter("api_throttled_total", "Write requests rejected with 429")
SCHED_DEGRADED = Gauge("sched_degraded", "1 while the scheduler freezes reassignment (mass outage)")
REASSIGNMENTS_SUPPRESSED = Counter("sched_reassignments_suppressed_total", "OFFLINE events ignored in DEGRADED mode")
LIVENESS_HELD = Counter("fleet_liveness_held_total", "Liveness rounds skipped because ingest itself was behind")
