# Robot Fleet Management Platform — Architecture

> Status: **Accepted (Phase 0 gate passed 2026-11-30).** Deviations made during implementation must be
> recorded in §13 (Key decisions) and reflected here. Problems this design must survive are in §14.
>
> Goal: simulate a warehouse with **1,000 robots** (design headroom to **10,000**) that stream telemetry, receive
> tasks from a scheduler, fail in realistic ways, and are monitored from a dashboard. Secondary goal: a learning
> vehicle for modern Python (asyncio, typing, testing) and a stepping stone to AI planning and robot control.

---

## 1. Principles

1. **Robots are untrusted, unreliable peers.** Every message may be late, duplicated, reordered, or missing. The
   backend never blocks on a robot and never assumes a command was executed until the robot confirms it.
2. **One source of truth per fact.** Task/assignment state lives in PostgreSQL; live robot state lives in the
   Fleet State service's memory and is rebuildable from telemetry (§6).
3. **Pure core, I/O at the edges.** Domain logic (state machine, scheduler scoring, liveness rules, path cost) is plain
   Python with no network/DB imports, so it is unit-testable without containers.
4. **Idempotent, fenced commands.** Every assignment carries `(task_id, attempt, lease_epoch)`; stale acks are rejected.
   A task is never executed by two robots at once from the backend's point of view.
5. **Bounded everything.** Queues, batch sizes, per-robot rates and timeouts have explicit limits; overload sheds or
   degrades telemetry, never task commands.
6. **Observable by default.** Every service exports Prometheus metrics and structured JSON logs with `robot_id`/`task_id`.
7. **Failure is a feature.** The chaos layer is part of the product; every failure scenario in §14 has an automated test.
8. **Cost is a metric.** Messages/s, bytes/s, DB writes/s and CPU per 1,000 robots are measured and reported (§10.3).

## 2. System context and topology

```mermaid
flowchart LR
    subgraph SIM[Simulator process(es)]
        R1[Virtual robots 0..N<br/>asyncio tasks]
        CH[Chaos controller]
    end
    TP[Toxiproxy<br/>latency / loss / cut]
    MQ[(MQTT broker<br/>Mosquitto)]
    subgraph BE[Backend]
        ING[Ingest / Fleet State svc]
        SCH[Scheduler svc]
        API[API + Dashboard svc<br/>FastAPI + WebSocket]
    end
    PG[(PostgreSQL)]
    PROM[(Prometheus)]
    GR[Grafana]
    OP([Operator browser])

    R1 -- telemetry / acks --> TP --> MQ
    MQ -- commands --> TP --> R1
    CH -. fault injection .-> R1
    CH -. toxics .-> TP
    MQ --> ING
    ING -- robot events --> SCH
    SCH -- assignments --> MQ
    SCH <--> PG
    ING --> PG
    API <--> PG
    API <-- live snapshot --> ING
    OP --> API
    OP --> GR
    PROM -- scrape --> ING & SCH & API & SIM
    GR --> PROM
```

| Process / module | Responsibility | Scales / state | Notes |
|---|---|---|---|
| `simulator` | Runs N virtual robots as asyncio tasks: kinematics on a grid, battery, task execution, telemetry, faults | Stateless across restarts; shard by robot-id range (`--robots 0-999`) | One process ≈ 1,000–2,000 robots (to be measured, P5-03) |
| `chaos` (inside simulator + Toxiproxy) | Network latency/loss/partition, robot crash/stuck/battery-death, burst overload | Scenario files (YAML) | Deterministic with seed |
| Mosquitto | MQTT transport, QoS 0 telemetry, QoS 1 commands/acks, Last-Will for abrupt disconnect | Single node locally; EMQX cluster at 10k (D-03) | |
| `fleet_state` (ingest) | Consume telemetry, maintain live robot registry, liveness detection, emit robot events | In-memory registry; partitionable by `hash(robot_id)` via MQTT shared subscriptions | Rebuilds from telemetry in ≤ 2 heartbeats after restart |
| `scheduler` | Task queue, assignment, leases, reassignment on failure | Single active leader (Postgres advisory lock); hot standby | Tick-based (every 500 ms) batch assignment |
| `api` | REST for tasks/robots, WebSocket live map, serves dashboard UI | Stateless, horizontally scalable | |
| PostgreSQL | Tasks, assignments, robot registry (static), event log | Single instance | Telemetry is **not** stored row-per-message (§8) |
| Prometheus + Grafana | Metrics, SLO dashboards, alerts | | |

## 3. Repository structure and dependency rules

```
src/fleet/         (src layout, D-14)
  domain/          pure models + rules: robot state machine, task FSM, liveness, scoring, grid/path cost
  messaging/       MQTT topics, message schemas (pydantic), codec, client wrapper
  sim/             virtual robot, warehouse map, simulator runner, chaos injectors, scenarios
  fleet_state/     ingest service: registry, liveness monitor, event publisher
  scheduler/       scheduler service: queue, assigner, lease manager, reassignment
  api/             FastAPI app, WebSocket hub, static dashboard (HTML + JS canvas)
  storage/         SQLAlchemy/asyncpg repositories, migrations (Alembic)
  observability/   metrics registry, logging setup
  config.py        pydantic-settings
tests/
  unit/            domain only, no I/O
  integration/     against docker-compose services
  chaos/           scenario-driven end-to-end tests
deploy/            docker-compose.yml, mosquitto.conf, prometheus.yml, grafana dashboards, toxiproxy.json
scenarios/         chaos scenario YAML files
```

Rules (enforced by `import-linter` contract in CI, P1-03):
- `fleet.domain` imports only stdlib + pydantic. Nothing in `domain` imports `messaging`, `storage`, `api`, `sim`.
- `sim` may import `domain` and `messaging`; **never** `scheduler`, `fleet_state`, `storage` (the simulator only sees
  what a real robot would see).
- Services (`fleet_state`, `scheduler`, `api`) may import `domain`, `messaging`, `storage`, `observability`, but not
  each other — they communicate over MQTT/DB only.

## 4. Component responsibilities

| Component | Owns | Must not |
|---|---|---|
| Virtual robot | Its pose, battery, current task progress, outbound telemetry | Decide which task to do; talk to DB |
| Chaos controller | Fault schedule and its seed | Alter backend code paths |
| Fleet State | Live state + `last_seen` per robot, liveness verdicts (`ONLINE/SUSPECT/OFFLINE`) | Assign tasks |
| Scheduler | Task FSM, assignment decisions, leases, retries | Trust telemetry older than lease epoch; block on robot I/O |
| API | Read models, task submission, operator commands (pause robot, drain zone) | Mutate assignments directly (it asks the scheduler via DB/command table) |
| Storage | Schema, transactions, migrations | Business rules |

## 5. Core model / state machines

### 5.1 Robot (as seen by the backend)

> **Amended by D-15 (P2-01):** implementation keeps *activity* (`IDLE/ASSIGNED/BUSY/CHARGING/FAULTED/MAINTENANCE`,
> reported by the robot, `fleet.domain.robot.RobotState`) orthogonal to *liveness* (`ONLINE/SUSPECT/OFFLINE`, judged by
> the backend, `classify_liveness`). The diagram below shows the combined view.

```mermaid
stateDiagram-v2
    [*] --> IDLE: first heartbeat
    IDLE --> ASSIGNED: scheduler assigns (cmd sent)
    ASSIGNED --> BUSY: robot ack (epoch matches)
    ASSIGNED --> IDLE: ack timeout (5 s)
    BUSY --> IDLE: task completed
    BUSY --> FAULTED: robot reports fault
    IDLE --> CHARGING: battery < 20%
    CHARGING --> IDLE: battery >= 90%
    IDLE --> SUSPECT: no telemetry 3 s
    ASSIGNED --> SUSPECT: no telemetry 3 s
    BUSY --> SUSPECT: no telemetry 3 s
    CHARGING --> SUSPECT: no telemetry 3 s
    SUSPECT --> (prev): telemetry resumes
    SUSPECT --> OFFLINE: no telemetry 10 s or MQTT Last-Will
    FAULTED --> MAINTENANCE: operator
    OFFLINE --> IDLE: rejoin (re-register, new epoch)
    MAINTENANCE --> IDLE: operator
```

| From | To | Trigger | Guard | Side effects |
|---|---|---|---|---|
| any active | SUSPECT | `now - last_seen > T_suspect` (3 s) | — | Stop new assignments to robot; metric |
| SUSPECT | OFFLINE | `> T_offline` (10 s) **or** Last-Will | — | Emit `robot.offline`; scheduler revokes lease, task → `PENDING` (attempt+1) |
| BUSY | FAULTED | telemetry `fault != null` | — | Emit `robot.faulted`; task reassigned immediately |
| OFFLINE | IDLE | heartbeat after offline | new `session_id` | Bump `lease_epoch`; robot told to drop any old task |

Thresholds are config; defaults assume 1 Hz heartbeat (D-05).

### 5.2 Task

`PENDING → ASSIGNED → IN_PROGRESS → COMPLETED` with `ASSIGNED/IN_PROGRESS → PENDING` on lease loss (attempt+1),
`→ FAILED` after `max_attempts` (3), `→ CANCELLED` by operator. Each transition is one SQL transaction with a
compare-and-set on `(status, attempt)`.

## 6. Sources of truth

| Question | Authoritative source | Mirror / cache | On disagreement |
|---|---|---|---|
| Which robot owns task X? | `assignments` row with active lease in Postgres | Scheduler memory | DB wins; scheduler reloads |
| Where is robot R / battery? | Latest telemetry in Fleet State memory | Postgres snapshot every 30 s; dashboard | Newest `seq` wins |
| Is robot R alive? | Fleet State liveness monitor | — | — |
| What is robot R doing? | Robot's own report, validated against lease epoch | Backend robot FSM | Stale epoch → robot told to abort |

## 7. Subsystem designs

### 7.1 Warehouse model
2D grid (default 200×100 cells) with shelves, aisles, pick stations, chargers. Robots move one cell per tick along
A* paths (`domain/grid.py`). Collision avoidance is **out of scope for v1** (robots may share cells); reservation-based
multi-agent path finding is a Phase 7 stretch (bridge to robotics/AI).

### 7.2 Messaging (MQTT topics)
| Topic | Direction | QoS | Payload |
|---|---|---|---|
| `fleet/{robot_id}/telemetry` | robot → backend | 0 | `{seq, ts, pose, battery, state, task_id, epoch, fault}` |
| `fleet/{robot_id}/cmd` | backend → robot | 1 | `{cmd: assign|abort|pause|resume, task, epoch}` |
| `fleet/{robot_id}/ack` | robot → backend | 1 | `{cmd_id, epoch, result}` |
| `fleet/{robot_id}/status` | broker (Last-Will) | 1, retained | `{online: false}` |

Schemas are pydantic v2 models; JSON for v1, msgpack later if bandwidth is the bottleneck (measure first, D-06).
Ingest uses shared subscription `$share/ingest/fleet/+/telemetry` so N ingest workers split load.

### 7.3 Telemetry ingest & liveness
- Each message updates `RobotRecord` in a dict keyed by id; out-of-order (`seq <= last_seq`) dropped.
- Liveness: one async loop every 500 ms scans a **timing wheel / min-heap** of `last_seen` (O(log n) per update) rather
  than all robots — matters at 10k.
- Events (`robot.offline`, `robot.faulted`, `robot.online`) published to `fleet/_events` (QoS 1) for the scheduler.

### 7.4 Scheduler
- Tick every 500 ms: load `PENDING` tasks (priority, age), candidate robots = `IDLE` & battery > 30% & not SUSPECT.
- v1 assignment: greedy by score = path distance + battery penalty; v2: Hungarian/min-cost matching per batch
  (scipy `linear_sum_assignment`) — compared in P4-04. Later: learned policy (Phase 7).
- Assignment = DB txn (task `PENDING→ASSIGNED`, insert lease with `epoch`, `expires_at = now + 5 s`) **then** publish
  cmd. Ack extends lease to task deadline; heartbeat-carried `task_id+epoch` renews it.
- Lease reaper: expired leases → task back to `PENDING` with `attempt+1`; robot sent `abort` (best effort).
- Leader election via `pg_try_advisory_lock` so two schedulers never both assign.

**Strategy comparison (P4-04, `scripts/compare_strategies.py`, 200×100 map, 5 seeds, travel to pickup):**

| idle robots | tasks | greedy dist/task | matching dist/task | saving | greedy ms | matching ms |
|---|---|---|---|---|---|---|
| 50 | 50 | 36.8 | 26.0 | 29% | 0.2 | 0.1 |
| 200 | 100 | 11.8 | 9.7 | 18% | 0.4 | 0.3 |
| 500 | 500 | 15.2 | 9.0 | 40% | 5.1 | 16.8 |
| 1000 | 500 | 7.1 | 5.1 | 28% | 8.7 | 16.1 |

Default is matching (D-16); `FLEET_SCHEDULER_STRATEGY=greedy` switches back.

### 7.5 Chaos simulation
Scenario YAML: `at: 30s, action: partition, target: robots[0:100], duration: 20s`. Actions:
`latency`, `packet_loss`, `partition` (Toxiproxy), `crash` (robot task killed, no Last-Will), `disconnect`
(clean MQTT drop → Last-Will), `stuck` (robot alive but no progress), `battery_drain`, `fault`, `burst`
(10× telemetry rate), `task_flood` (submit 10k tasks). Seeded RNG → reproducible runs.

### 7.6 Overload & backpressure
- Ingest uses a bounded `asyncio.Queue`; when full, **telemetry for robots with no active task is sampled down**
  (keep every k-th), commands/acks/events never dropped. Metric `telemetry_shed_total`.
- API WebSocket sends a downsampled snapshot (≤ 5 Hz, delta-encoded), never per-message fan-out.
- Task API rate-limited; scheduler batch capped (e.g. 500 assignments/tick).

### 7.7 Dashboard and operator console
Delivered in two steps (D-12):
1. **Debug map (Phase 3):** read-only canvas of the grid with robots colored by state, fed by the Fleet State
   snapshot over WebSocket. Purpose: see simulator/liveness behaviour while building it.
2. **Operator console (Phase 6):**
   - **Map:** robots, shelves, chargers, zones, planned path of the selected robot; zoom/pan; filter by state/zone.
   - **Robot detail panel:** pose, battery, state, current task, epoch, `last_seen`, fault history (from `events`).
   - **Operator commands:** pause / resume, send to charger, go to cell, set MAINTENANCE / return to service,
     drain zone (no new tasks in zone).
   - **Task management:** list/filter tasks, create by clicking pickup → dropoff on the map, cancel, view attempts.
   - **Chaos panel:** trigger scenario actions (§7.5) from buttons.
   - **KPIs:** robots by state, tasks/min, avg task latency (created→completed), p95 assignment latency, utilization,
     reassignments, offline detections, messages/s, shed rate.
   - Optional: incident replay from the `events` table.
- **Position is never set by the UI.** Position is robot-reported telemetry only; the operator issues *intents*
  (go to cell, charge) that flow API → `operator_commands` table → scheduler → MQTT `cmd`, with the same epoch
  fencing as task assignments. Every operator action is written to `events` (audit).
- Grafana remains for time-series + alerts; the console is for live operation.

## 8. Persistence / data model and transaction boundaries

| Table | Key columns | Notes |
|---|---|---|
| `robots` | `id, model, home_zone, registered_at, decommissioned` | Static registry |
| `tasks` | `id, kind, pickup, dropoff, priority, status, attempt, created_at, completed_at` | Index `(status, priority, created_at)` |
| `assignments` | `id, task_id, robot_id, epoch, status, assigned_at, expires_at, ended_reason` | Partial unique index: one active per task, one active per robot |
| `robot_snapshots` | `robot_id, ts, pose, battery, state` | Every 30 s per robot (≈ 33 rows/s at 1k), retention 7 days |
| `events` | `ts, kind, robot_id, task_id, payload` | Audit trail of FSM transitions and operator actions |
| `operator_commands` | `id, robot_id, kind, args, status, created_by, created_at, applied_at` | Intents from the console; consumed by the scheduler |

Raw telemetry is not persisted (≈ 1,000 msg/s at 1k robots, 10,000 at 10k): aggregates go to Prometheus, snapshots
to Postgres. Partial unique indexes are the hard guarantee for invariant "no double assignment".

## 9. Sequence diagrams

### 9.1 Main flow: task assignment and completion

```mermaid
sequenceDiagram
    participant API
    participant DB as Postgres
    participant S as Scheduler
    participant B as MQTT
    participant R as Robot
    participant F as FleetState
    API->>DB: INSERT task (PENDING)
    R->>B: telemetry (IDLE) 1 Hz
    B->>F: telemetry
    S->>F: candidates (IDLE robots)
    S->>DB: txn: task ASSIGNED, lease(epoch=7, exp=+5s)
    S->>B: cmd assign(task, epoch=7)
    B->>R: cmd
    R->>B: ack(epoch=7)
    B->>S: ack
    S->>DB: task IN_PROGRESS, extend lease
    R->>B: telemetry (BUSY, task, epoch 7) ...
    R->>B: ack(completed)
    S->>DB: task COMPLETED, lease closed
```

### 9.2 Failure / recovery flows

**Robot disconnects mid-task**

```mermaid
sequenceDiagram
    participant R1 as Robot A
    participant F as FleetState
    participant S as Scheduler
    participant DB as Postgres
    participant R2 as Robot B
    R1-xF: telemetry stops (partition)
    F->>F: 3 s → SUSPECT
    F->>S: 10 s → robot.offline(A)
    S->>DB: txn: revoke lease(epoch 7), task PENDING attempt=2
    S->>DB: txn: assign to B, epoch 8
    S->>R2: cmd assign(task, epoch 8)
    Note over R1: partition heals
    R1->>F: telemetry (BUSY, task, epoch 7)
    F->>S: stale epoch
    S->>R1: cmd abort(task)
```

**Faulted robot:** telemetry `fault` → immediate reassignment (no 10 s wait).
**Scheduler crash:** standby acquires advisory lock, reloads active leases from DB; robots keep working.
**Broker restart:** robots reconnect with backoff + jitter; FleetState marks no-one OFFLINE during a global outage
(if > 50% go silent simultaneously, it enters `DEGRADED` mode and freezes reassignment — PS-07).

## 10. Observability

### 10.1 Metrics (Prometheus)
`fleet_robots{state}`, `fleet_telemetry_msgs_total`, `fleet_telemetry_shed_total`, `fleet_ingest_lag_seconds`,
`fleet_offline_detection_seconds` (histogram: fault time → OFFLINE), `sched_assign_latency_seconds`,
`sched_reassignments_total{reason}`, `tasks_total{status}`, `task_e2e_seconds`, process CPU/RSS.

### 10.2 Logs
JSON via `structlog`, fields `service, robot_id, task_id, epoch, event`.

### 10.3 Cost model
A benchmark (P5-03) reports for 1k / 5k / 10k robots: msgs/s, MB/s, CPU cores and RAM per service, DB writes/s.
Output a table used to extrapolate cost per 1,000 robots.

### 10.4 Dashboards and alerts (P6-02)
Grafana "Fleet overview" (provisioned from `deploy/grafana/dashboards/fleet.json`, generated by
`scripts/gen_dashboard.py`): fleet state, ingest health, scheduler latencies, reassignments, cost (CPU/RSS).
Prometheus rules in `deploy/prometheus/alerts.yml` (FleetDegraded, RobotsOfflineSpike, NoSchedulerLeader,
IngestLagHigh, TelemetryShedding, LivenessHeld, FleetEventsDropped, CommandAckSlow, TasksFailing, FleetTargetDown),
unit-tested with synthetic series in `alerts_test.yml` (CI). The operator console (§7.7) is for live operation;
Grafana is for trends and alerting.

## 11. Security model

Implemented in P6-03 (D-20):

| Surface | Control | Where |
|---|---|---|
| Robot ↔ broker | Secure listener `1886` (host `11886`): no anonymous access; username = robot id; password = HMAC-SHA256(`FLEET_ROBOT_SECRET`, robot id) — broker stores only PBKDF2 hashes; one stolen password = one robot | `deploy/mosquitto/{mosquitto.conf,acl}`, `scripts/gen_mqtt_auth.py`, `fleet.messaging.auth` |
| Robot authorisation | ACL patterns: a robot may only write `fleet/<own id>/{telemetry,ack,status}` and read `fleet/<own id>/cmd` — it cannot spoof another robot, send commands or fake fleet events | `deploy/mosquitto/acl` |
| Services | Accounts `svc-fleet-state` (read telemetry/status, write events), `svc-scheduler` (read acks/events, write cmds), `svc-ops` (tools/tests); passwords derived from `FLEET_SERVICE_SECRET` | `FLEET_MQTT_USERNAME` (+ optional `FLEET_MQTT_PASSWORD`) |
| API + live WebSocket | Bearer tokens `FLEET_API_TOKENS="alice:tok,…"`; WebSocket uses `?token=`; constant-time compare; the token's owner is the audited actor (client-claimed `actor` ignored) | `fleet.api.auth` |
| Audit | Operator commands and task cancels go to `events` with `actor`; command rows keep `created_by` | `operator_commands`, `events` |
| Abuse | Write rate limit (429) on the API (P5-02) | `fleet.api.ratelimit` |

Residual risks: the anonymous dev listener `1883` stays for the local harness (never expose it); secrets default to
DEV values and must be set in production; no TLS on the local broker (production: TLS on 8883 and per-robot client
certificates are the next step); enrolling a robot needs `gen_mqtt_auth.py --append` (no self-registration).

## 12. Local vs production

| Aspect | Local (this repo) | Production at 10k |
|---|---|---|
| Broker | Mosquitto single | EMQX/HiveMQ cluster |
| Ingest | 1 process | K workers via shared subscription, partitioned |
| Scheduler | 1 active (+ optional standby) | Leader + standby; zone sharding if needed |
| DB | Postgres in Docker | Managed Postgres + read replica |
| Simulator | 1–N processes | Real robots |
| Deploy | docker compose | Kubernetes |

## 13. Key decisions

| ID | Decision | Alternatives considered | Why | Status |
|---|---|---|---|---|
| D-01 | Python 3.12 + asyncio for all services | Go, Rust | Learning goal; asyncio handles 1k+ I/O-bound robots per process | ACCEPTED |
| D-02 | MQTT as robot transport | NATS, Kafka, gRPC streams, ROS 2 DDS | IoT standard, Last-Will gives free disconnect signal, QoS per topic, cheap per device | ACCEPTED |
| D-03 | Mosquitto locally, EMQX noted for scale | EMQX locally | Simplest; scale path documented | ACCEPTED |
| D-04 | PostgreSQL for tasks/leases | Redis, etcd | Transactions + unique indexes enforce no-double-assignment | ACCEPTED |
| D-05 | 1 Hz heartbeat, SUSPECT 3 s, OFFLINE 10 s | Faster heartbeat | Detection < 10 s within cost budget; tunable | ACCEPTED |
| D-06 | JSON payloads in v1 | msgpack/protobuf | Debuggable; switch only if P5-03 shows bandwidth bottleneck | ACCEPTED |
| D-07 | Lease + epoch fencing for assignments | Plain status flag | Prevents split-brain double execution after partitions | ACCEPTED |
| D-07a | Fencing token is **(robot_id, epoch)**; epoch is a per-robot counter in `robots.epoch` bumped on each assignment | Global epoch sequence | Found in P3-04 test: per-robot epochs collide across robots, so release/complete must match both | ACCEPTED |
| D-08 | Toxiproxy for network chaos | tc/netem | Works in Docker on WSL without kernel privileges, API-driven | ACCEPTED |
| D-09 | Tooling: uv, ruff, mypy (strict), pytest + pytest-asyncio, import-linter | poetry, pip | Fast, modern | ACCEPTED |
| D-10 | Dashboard: FastAPI + vanilla JS canvas + Grafana | React SPA, Streamlit | Minimal frontend so focus stays on Python | ACCEPTED |
| D-12 | Operator UI in two steps: early read-only debug map (Phase 3), full operator console (Phase 6); UI sends intents, never sets position | Dashboard only in Phase 6; UI writes robot state directly | Visual feedback speeds learning/debugging; intents keep robot-reported truth and epoch fencing intact | ACCEPTED |
| D-13 | Telemetry history = 30 s snapshots in Postgres + Prometheus | TimescaleDB raw history | Cost control; enough for dashboard and replay | ACCEPTED |
| D-15 | Robot activity FSM and liveness are orthogonal | SUSPECT/OFFLINE as activity states with "previous state" memory | No state explosion; activity is robot-reported truth, liveness is backend judgement (§6) | ACCEPTED |
| D-16 | Default strategy = min-cost matching (Hungarian, scipy) over the queue head; greedy kept as option | Greedy only | P4-04 benchmark on 200×100 map: matching cuts travel-to-pickup 18–40 % for ≤ 17 ms per 500×1000 batch | ACCEPTED |
| D-17 | Scheduler reconciles every tick from DB leases + Fleet State `/snapshot` (HTTP poll at 2 Hz): renew, fence, reap, then assign; MQTT events only make reactions faster | Purely event-driven scheduler | A lost event (e.g. during leader failover) can never strand a task: lease expiry is the backstop, stale robots are fenced on sight | ACCEPTED |
| D-18 | DEGRADED mode lives in Fleet State (silent share > 50 % of robots heard in the last 5 min, min 10; exit < 20 %); scheduler learns it from the event **and** the snapshot flag, freezes assignment/reaping, extends all leases, ignores OFFLINE | Per-robot timeouts only | P5-04: broker restart lost the DEGRADED event (scheduler was reconnecting) but the snapshot flag still prevented every reassignment | ACCEPTED |
| D-18a | After DEGRADED clears and whenever a scheduler (re)gains leadership, hold lease reclaiming for `reap_grace_s` (30 s ≥ reconnect backoff cap) while extending leases | Reap immediately | CI caught it: leases expired while the scheduler itself was cut off; stragglers (≤ 20 % still reconnecting) lost their tasks as `lease_expired`. Cost: truly dead robots' tasks wait ≤ 30 s longer | ACCEPTED |
| D-19 | Robot MQTT connect timeout 3 s | aiomqtt default 10 s | A hung CONNECT (broker down behind proxy) took 10 s per try, so backoff never grew and robots came back as a herd (p10–p90 1.6 s → 5.2 s after fix) | ACCEPTED |
| D-20 | MQTT security: separate secure listener with per-robot derived passwords + `%u` ACL; service accounts; API bearer tokens bound to an actor | mTLS certificates now; dynamic-security plugin; one shared robot password | Enforces 'robot can only speak for itself' at the broker with stock Mosquitto; one leaked password exposes one robot; mTLS is the documented next step | ACCEPTED |
| D-21 | Two run modes: all-Docker (`make up`: one `fleet-app` image for migrate/fleet-state/scheduler/api/sim, prometheus job `fleet`) and host (`make infra` + `make dev-*`, job `fleet-host`); never both at once | Host-only | Operators and reviewers get the console with one command; developers keep fast edit/run on the host; the integration tests refuse to run while app containers are up (they would compete for the leader lock and the shared ingest subscription) | ACCEPTED |
| D-11 | Libraries (pinned in uv.lock, verified P1-01): aiomqtt 2.5.1, SQLAlchemy 2.1.9 + asyncpg 0.32.0, Alembic 1.20.1, pydantic 2.14.4, pydantic-settings 2.16.3, FastAPI 0.165.0, uvicorn 0.55.0, prometheus-client 0.26.0, structlog 26.1.0; dev: ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, pytest-asyncio 1.5.0, hypothesis 6.170.26, import-linter 2.17 | — | Latest resolved by uv on 2026-11-30 | ACCEPTED |
| D-14 | `src/` layout (`src/fleet`) | flat `fleet/` | uv default; tests run against installed package, avoids accidental imports | ACCEPTED |

## 14. Problems and risks

| ID | Problem | Solution | Residual risk | Verified by |
|---|---|---|---|---|
| PS-01 | Detect lost robots quickly without false positives | Heartbeat + 2-stage SUSPECT/OFFLINE + Last-Will | Detection ≤ 10 s; jittery networks may flap → hysteresis | P3-02, CH-partition |
| PS-02 | Task of failed robot must be reassigned exactly once | Lease expiry/offline event → CAS txn `attempt+1` | — | P4-03, CH-crash |
| PS-03 | Partitioned robot comes back and keeps working on reassigned task (double execution) | Epoch fencing; stale epoch → abort | Physical work already done can't be undone (log it) | P4-03, CH-partition-heal |
| PS-04 | Duplicate / reordered messages | `seq` per robot, idempotent ack handling by `cmd_id` | — | P3-01 unit |
| PS-05 | Telemetry overload starves commands | Separate topics/QoS, bounded queue, shed idle telemetry first | Degraded map freshness | P5-02, CH-burst |
| PS-06 | Scheduler crash or two schedulers | Advisory-lock leader, state in DB | Failover gap ≤ lock check interval | P4-05 |
| PS-07 | Mass disconnect (broker/network outage) triggers reassignment storm | DEGRADED mode: if > 50% silent, freeze reassignment | Tasks stall during outage | P5-04, CH-broker-down |
| PS-08 | Reconnect thundering herd after outage | Exponential backoff + full jitter in robot client | — | P5-04 |
| PS-09 | Robot stuck (alive, no progress) | Progress watchdog: no pose change for 30 s while BUSY → FAULTED | — | P3-03, CH-stuck |
| PS-10 | Low battery robot takes task and dies | Battery filter in scoring + auto-charge | — | P4-02 unit |
| PS-11 | Liveness scan O(n) at 10k | Min-heap / timing wheel | — | P5-03 bench |
| PS-12 | Cost grows linearly with telemetry | Snapshot not raw persistence, adaptive rate (idle robots 0.2 Hz) | — | P5-03 |
| PS-13 | Simulator itself becomes bottleneck (GIL) | Shard robots across processes | — | P2-04, P5-03 |
| PS-15 | Two processes claim the same robot id (misconfigured sim / cloned robot) → session flapping floods `online/new_session` events (seen in P3-05 run: 12.6k events, queue overflow crash) | Ingest yields every 200 msgs so publishers drain; overflow counted (`fleet_robot_events_dropped_total`), never crashes; per-robot credentials + ACL make duplicates impossible in prod | Until P6-03, duplicates only show as flapping | P3-05 run, P6-03 |
| PS-14 | Non-reproducible chaos bugs | Seeded scenarios, event log | — | P5-01 |

## 15. Open questions (resolved at Phase 0 gate, 2026-11-30)

All resolved with the proposed defaults (user approval):
1. Transport: **MQTT** (D-02 ACCEPTED).
2. Telemetry history: **30 s snapshots in Postgres** + Prometheus aggregates; no TimescaleDB (D-13).
3. Collision avoidance / MAPF: **Phase 7 stretch** (P7-01).
4. UI: **FastAPI + vanilla JS canvas + Grafana** (D-10 ACCEPTED).
5. AI direction: decide at Phase 7 start; P7-01..P7-03 kept as options.
