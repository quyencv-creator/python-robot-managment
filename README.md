# Robot Fleet Management Platform

A Python platform that runs a simulated warehouse of **1,000 robots** (designed and benchmarked toward **10,000**).
The robots stream telemetry over MQTT, and the backend tracks their state, detects robots that drop off, assigns and
reassigns tasks, survives network faults and overload, and shows it all on a live operator console and Grafana.

It is built as a learning path: modern Python (asyncio, typing, testing) → distributed-systems patterns (leases,
fencing, leader election, backpressure) → AI and robot control (multi-agent path finding, learned dispatch, ROS 2).

- **Design:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (principles, state machines, decisions `D-xx`, risks `PS-xx`)
- **Progress and evidence:** [TASKS.md](TASKS.md)

## What it does

| Capability | How |
|---|---|
| 1,000+ robots streaming telemetry | `fleet-sim`: asyncio robots sharded over processes, 1 Hz heartbeat (adaptive 0.2 Hz when idle) |
| Live robot state | `fleet-state`: dedupes and reorders telemetry, holds the registry, serves `/snapshot` |
| Disconnect detection | Heartbeat timeout (SUSPECT 3 s → OFFLINE 10 s) **or** the MQTT Last-Will, whichever comes first |
| Task scheduling | `fleet-scheduler`: min-cost matching (Hungarian) each 0.5 s tick, battery-aware |
| Safe reassignment | DB leases + per-robot **epoch fencing**: a robot that returns after a partition is told to abort, so two robots never run one task |
| HA | Two schedulers, one Postgres advisory lock; the standby takes over in about 1 s |
| Overload | Bounded ingest that sheds idle telemetry first; API rate limit; commands never shed |
| Mass outage | DEGRADED mode: if more than 50 % of the fleet goes silent, treat it as the network's fault and do not reassign |
| Chaos | Seeded YAML scenarios: zone partition, latency, power loss, stuck/faulted robots, bursts, task floods |
| Operator console | Map with zoom/pan, filters, robot detail and route, commands (go to, charge, pause, maintenance…), KPIs |
| Observability | Prometheus metrics, Grafana dashboard, 10 alert rules (unit-tested) |
| Security | Per-robot MQTT credentials + ACL (a robot can only speak for itself), service accounts, API tokens, audit trail |

```mermaid
flowchart LR
    SIM[fleet-sim<br/>N robots] -- telemetry / acks --> TP[Toxiproxy<br/>3 network zones] --> MQ[(Mosquitto)]
    MQ -- commands --> TP --> SIM
    MQ --> FS[fleet-state<br/>registry + liveness]
    FS -- events --> MQ --> SCH[fleet-scheduler<br/>leader-elected]
    SCH -- /snapshot --> FS
    SCH <--> PG[(Postgres<br/>tasks · leases · events)]
    API[fleet-api<br/>console + REST + WS] <--> PG
    API -- /snapshot --> FS
    PROM[(Prometheus)] --> GR[Grafana]
```

## Quick start

Needs **Docker** (with Compose) and **make**. Everything (infrastructure, services, robots) runs in containers:

```bash
git clone https://github.com/quyencv-creator/python-robot-managment.git
cd python-robot-managment
make up                 # builds the image, starts everything, 200 robots, queues 400 tasks
```

| What | URL |
|---|---|
| **Operator console** (robot management UI, `api` service) | http://localhost:18000 |
| Grafana (dashboard "Fleet overview") | http://localhost:13000 |
| Prometheus alerts | http://localhost:19090/alerts |

```bash
make up ROBOTS=1000 TASKS=3000   # bigger fleet
make tasks TASKS=500             # more work
make logs s=scheduler            # follow one service
make ps                          # status
make down                        # stop (make clean also deletes the database)
make help                        # every target
```

Compose services: `mosquitto`, `toxiproxy`, `postgres`, `prometheus`, `grafana` (infrastructure), plus `migrate`
(one-shot), `fleet-state`, `scheduler`, `api` (operator console) and `sim` (robots, profile `sim`), all from the
repo's `Dockerfile`.

### Developing: services on the host

Run the infrastructure in Docker and the Python services from your working tree (needs [uv](https://docs.astral.sh/uv/)),
one terminal each:

```bash
make infra install migrate
make dev-state
make dev-scheduler
make dev-api
make dev-sim ROBOTS=200 SCENARIO=scenarios/zone-partition.yaml
```

`scripts/demo.sh` does the same in the background (logs in `.demo/`; stop with `scripts/demo_down.sh`). Do not run the
Docker app and the host services at the same time: they use the same ports, and the integration tests refuse to run
while the Docker app is up.

`fleet-sim` options: `--procs`, `--speed` (cells/s), `--idle-heartbeat` (s), `--scenario file.yaml`, `--secure`.

## Ports

Host ports are offset to avoid clashing with common local services. Override them in `deploy/.env` (see
`deploy/.env.example`).

| Port | Service |
|---|---|
| 11883 | Mosquitto, **dev listener** (anonymous; local only) |
| 11886 | Mosquitto, **secure listener** (auth + ACL) |
| 21883 / 21884 / 21885 | Toxiproxy, robot side of network zones `mqtt` / `mqtt_b` / `mqtt_c` |
| 18474 | Toxiproxy API |
| 15432 | Postgres (`fleet` / `fleet`) |
| 19090 / 13000 | Prometheus / Grafana |
| 18101 / 18000 | fleet-state HTTP / fleet-api |

## API

OpenAPI docs: http://localhost:18000/docs.

```bash
curl -XPOST localhost:18000/api/tasks -H 'content-type: application/json' -d '{"pickup":[10,5],"dropoff":[1,4]}'
curl localhost:18000/api/tasks/stats
curl localhost:18000/api/robots/r00042
curl -XPOST localhost:18000/api/robots/r00042/commands -H 'content-type: application/json' -d '{"kind":"charge"}'
curl localhost:18000/api/kpis
```

Operators send **intents** (go to, charge, pause, maintenance, return to service, cancel task). Nothing can set a
robot's position directly: the robot reports where it is.

## Chaos scenarios

`scenarios/*.yaml` are seeded and reproducible. Steps run at a time offset and either hit a network zone (Toxiproxy:
`latency`, `partition`, `bandwidth`) or selected robots (`power_off`, `mute`, `stuck`, `fault`, `battery`, `burst`),
or flood tasks (`task_flood`).

```yaml
name: zone-partition
seed: 7
steps:
  - {at: 15, action: partition, zone: mqtt_b, duration: 20}
  - {at: 30, action: power_off, select: {fraction: 0.05}, duration: 15}
```

## Security (production shape)

```bash
FLEET_ROBOT_SECRET=... FLEET_SERVICE_SECRET=... uv run python scripts/gen_mqtt_auth.py --robots 0-9999
FLEET_MQTT_PORT=11886 FLEET_MQTT_USERNAME=svc-fleet-state uv run fleet-state
FLEET_MQTT_PORT=11886 FLEET_MQTT_USERNAME=svc-scheduler uv run fleet-scheduler
FLEET_API_TOKENS="alice:<long-random>,bob:<long-random>" uv run fleet-api
uv run fleet-sim --secure --host 127.0.0.1 --port 11886 --robots 0-9999
```

Details and residual risks (no TLS on the local broker, the dev listener must never be exposed) are in
ARCHITECTURE §11. The default secrets are **dev-only**.

## Tests

```bash
make test-unit          # pure logic, no Docker
make test-integration   # starts the infra; tests run their own in-process services
make test-chaos         # chaos scenarios + fleet-wide invariants (several minutes)
make test-alerts        # Prometheus alert rules (promtool)
make bench              # scale/cost benchmark 1k/5k/10k robots (heavy)
make ci                 # lint + typecheck + unit + alert tests
```

Code quality: `make lint` (ruff + import contracts), `make typecheck` (mypy strict), `make fmt`. The import contracts keep the
domain pure and stop the simulator from importing backend code. CI runs all of these plus the integration suite.

## Project layout

```
src/fleet/
  domain/        pure logic: robot & task state machines, liveness, grid + A*
  messaging/     MQTT topics, message schemas, credentials
  sim/           virtual robot (brain + MQTT runner), fleet runner, chaos engine
  fleet_state/   telemetry ingest, registry, liveness, DEGRADED detection
  scheduler/     strategies (greedy / matching), core tick, leases & fencing, leader election
  api/           REST, WebSocket, operator console (static), KPIs, auth, rate limit
  storage/       Postgres schema (SQLAlchemy Core), repositories with compare-and-set
  observability/ logging + Prometheus metrics
deploy/          docker compose, Mosquitto (listeners/ACL), Toxiproxy zones, Prometheus rules, Grafana
scenarios/       chaos scenarios
scripts/         demo, benchmark, MQTT provisioning, dashboard generator, strategy comparison
tests/           unit / integration / chaos
```

## Measured so far

From TASKS.md evidence, single dev machine:

- 1,000 robots × 5,000 tasks completed in 339 s; 0 double completions, 0 stranded leases.
- Disconnect detection: 20 partitioned robots all OFFLINE in 7.3 s; no false OFFLINE under 1.5 s ± 1 s latency.
- Broker restart: 0 wrongful reassignments (DEGRADED mode + reclaim grace).
- Scheduler failover in 0.93 s. Matching saves 18–40 % travel versus greedy.
- 10,000 robots: the first benchmark found the ingest bottleneck (MQTT v5 parsing plus an overload feedback loop);
  the fixes are in, and the re-measurement is pending (P5-03).

## Roadmap

The next steps are in Phase 7 of TASKS.md: multi-agent path finding (collision-free routes), a learned dispatch
policy (RL), and a ROS 2 bridge for a physics-simulated robot.
