# TASKS — Robot Fleet Management Platform

A Python platform that simulates a warehouse of 1,000 robots (designed for 10,000) streaming telemetry over MQTT, a
backend that tracks state, detects disconnects, schedules and reassigns tasks, a chaos layer for network faults and
overload, and a dashboard for fleet performance — built as a learning path toward AI and robot control. This file is
the single source of truth for progress and is updated after every task.

---

## 📊 Progress Summary

> **Update this section after every task status change.** Regenerate the tables with
> `python3 ~/.claude/skills/project-kickoff/scripts/progress.py TASKS.md`, update the task row, and append to *Update log*.

**Last updated:** 2026-12-01 · **Current phase:** Phase 6 · **Next task:** P6-05

| Metric | Value |
|---|---|
| Total tasks | 37 |
| ✅ Done | 29 |
| 🟨 Implemented, verifying | 4 |
| 🟦 In progress | 0 |
| ⛔ Blocked | 0 |
| ⬜ Not started | 4 |
| Completion (tasks) | 78% |
| Estimated effort (total) | 156 h |
| Estimated effort (done tasks) | 103 h |
| Actual effort spent | 33.5 h |
| Remaining estimate | 53 h |
| Completion (effort) | 66% |

```
Overall  [█████████████░░░░░░░]  66%  (29/37 tasks, 103/156 h)
```

### By phase

| Phase | Theme | Tasks | ✅ | 🟨 | 🟦 | ⛔ | ⬜ | Est (h) | Actual (h) | Progress |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | Requirements, architecture, risks | 5 | 5 | 0 | 0 | 0 | 0 | 11 | 0 | 100% |
| 1 | Foundation & tooling | 4 | 4 | 0 | 0 | 0 | 0 | 10 | 3 | 100% |
| 2 | Domain core & simulator | 4 | 4 | 0 | 0 | 0 | 0 | 18 | 4.5 | 100% |
| 3 | Telemetry ingest & liveness | 5 | 5 | 0 | 0 | 0 | 0 | 19 | 6.5 | 100% |
| 4 | Scheduler & reassignment | 6 | 6 | 0 | 0 | 0 | 0 | 26 | 9 | 100% |
| 5 | Chaos, overload & scale | 5 | 3 | 2 | 0 | 0 | 0 | 24 | 7.5 | 54% |
| 6 | Dashboard, observability, security | 5 | 2 | 2 | 0 | 0 | 1 | 22 | 3 | 27% |
| 7 | Stretch: AI & robotics bridge | 3 | 0 | 0 | 0 | 0 | 3 | 26 | 0 | 0% |
| **Total** | | **37** | **29** | **4** | **0** | **0** | **4** | **156** | **33.5** | **66%** |

### Task tracker

Estimates are engineering hours including tests. *Actual* is filled in when a task reaches ✅.

| ID | Task | Status | Est (h) | Actual (h) | Started | Done | Notes |
|---|---|---|---|---|---|---|---|
| P0-01 | Requirements, scope, glossary | ✅ | 2 | — | 2026-11-30 | 2026-11-30 | approved |
| P0-02 | Architecture, topology, module rules | ✅ | 3 | — | 2026-11-30 | 2026-11-30 | approved |
| P0-03 | State machines, data model, sequences | ✅ | 3 | — | 2026-11-30 | 2026-11-30 | approved |
| P0-04 | Problems/risks, decisions, versions | ✅ | 2 | — | 2026-11-30 | 2026-11-30 | approved |
| P0-05 | Phase 0 review gate | ✅ | 1 | — | 2026-11-30 | 2026-11-30 | approved |
| P1-01 | Project skeleton (uv, ruff, mypy, pytest), pin versions | ✅ | 3 | 1 | 2026-11-30 | 2026-11-30 | src layout |
| P1-02 | docker compose: Mosquitto, Postgres, Prometheus, Grafana, Toxiproxy | ✅ | 3 | 1 | 2026-11-30 | 2026-11-30 | host ports offset (11883/15432/13000…) — local ports busy |
| P1-03 | CI (GitHub Actions) + import-linter contracts | ✅ | 2 | 0.5 | 2026-11-30 | 2026-11-30 | import-linter in pyproject |
| P1-04 | Config, structured logging, metrics helpers | ✅ | 2 | 0.5 | 2026-11-30 | 2026-11-30 | fleet.config + observability |
| P2-01 | Domain models + message schemas | ✅ | 4 | 1 | 2026-11-30 | 2026-11-30 | D-15 liveness ⟂ activity |
| P2-02 | Warehouse grid + A* path planning | ✅ | 4 | 0.5 | 2026-11-30 | 2026-11-30 | 0.41 ms avg A* |
| P2-03 | Virtual robot (kinematics, battery, task exec, MQTT client) | ✅ | 6 | 2 | 2026-11-30 | 2026-11-30 | brain/runner split |
| P2-04 | Simulator runner: N robots, sharding, reconnect backoff | ✅ | 4 | 1 | 2026-11-30 | 2026-11-30 | 1k robots ≈ 0.4 core |
| P3-01 | Fleet State ingest + registry (seq, dedupe) | ✅ | 5 | 1.5 | 2026-11-30 | 2026-11-30 | single ingest worker; shared-sub ready |
| P3-02 | Liveness monitor (SUSPECT/OFFLINE, Last-Will, heap) | ✅ | 5 | 1 | 2026-11-30 | 2026-11-30 | 7.26 s detection |
| P3-03 | Stuck-robot watchdog + fault events | ✅ | 2 | 0.5 | 2026-11-30 | 2026-11-30 | stuck scan O(n busy) |
| P3-04 | DB schema + migrations + repositories | ✅ | 4 | 1.5 | 2026-11-30 | 2026-11-30 | fencing = (robot_id, epoch), D-07a |
| P3-05 | Read-only debug map (WebSocket + canvas) | ✅ | 3 | 2 | 2026-11-30 | 2026-11-30 | API on :18000 (8000 busy) |
| P4-01 | Task API (create/list/cancel) | ✅ | 3 | 1 | 2026-11-30 | 2026-11-30 | cancel → abort via scheduler |
| P4-02 | Scheduler v1: greedy scoring, battery/charging | ✅ | 6 | 3 | 2026-11-30 | 2026-11-30 | 1k robots × 5k tasks in 339 s |
| P4-03 | Leases, epoch fencing, reassignment | ✅ | 6 | 1 | 2026-11-30 | 2026-11-30 | fencing verified over MQTT |
| P4-04 | Scheduler v2: batch min-cost matching + comparison | ✅ | 4 | 1 | 2026-11-30 | 2026-11-30 | matching default (D-16) |
| P4-05 | Scheduler leader election + failover | ✅ | 3 | 1.5 | 2026-11-30 | 2026-11-30 | takeover 0.93 s |
| P4-06 | Operator command API (intents, fenced, audited) | ✅ | 4 | 1.5 | 2026-11-30 | 2026-11-30 | intents only, no position writes |
| P5-01 | Chaos scenario engine (YAML, seeded) + Toxiproxy driver | ✅ | 5 | 2.5 | 2026-11-30 | 2026-11-30 | 3 network zones |
| P5-02 | Backpressure & telemetry shedding | ✅ | 4 | 2 | 2026-11-30 | 2026-11-30 | shed idle, never commands |
| P5-03 | Scale benchmark 1k/5k/10k + cost report | 🟨 | 6 | — | 2026-11-30 | — | fixes not yet re-measured |
| P5-04 | Mass-outage DEGRADED mode + thundering herd test | ✅ | 4 | 3 | 2026-11-30 | 2026-11-30 | 0 reassignments on broker restart |
| P5-05 | Chaos E2E test suite | 🟨 | 5 | — | 2026-11-30 | — | written, not run |
| P6-01 | Operator console: map, robot detail, commands, KPIs | 🟨 | 8 | — | 2026-11-30 | — | needs browser check |
| P6-02 | Grafana dashboards + alert rules | 🟨 | 3 | — | 2026-11-30 | — | rules unit-tested; live firing pending |
| P6-03 | MQTT auth/ACL, API token, audit | ✅ | 3 | 3 | 2026-12-01 | 2026-12-01 | secure listener 11886 |
| P6-04 | README, demo script, recorded demo | ✅ | 3 | — | 2026-12-01 | 2026-12-01 | make up = everything in Docker |
| P6-05 | Console task management + chaos panel + replay | ⬜ | 5 | — | — | — | D-12 |
| P7-01 | Multi-agent path finding (reservation table) | ⬜ | 8 | — | — | — | stretch |
| P7-02 | RL / learned dispatch policy vs heuristic | ⬜ | 10 | — | — | — | stretch |
| P7-03 | ROS 2 bridge for one simulated robot | ⬜ | 8 | — | — | — | stretch |

### Update log

Newest first. One line per status change or backlog amendment.

| Date | Task | Change | Note |
|---|---|---|---|
| 2026-12-01 | P6-04 | 🟨 → ✅ | compose app + Makefile, verified with 10 robots |
| 2026-12-01 | P6-04 | 🟦 → 🟨 | docs + scripts done, live demo not run |
| 2026-12-01 | P6-04 | ⬜ → 🟦 | started |
| 2026-12-01 | P6-03 | → ✅ | secure listener 11886 |
| 2026-12-01 | P6-03 | ⬜ → 🟦 | started |
| 2026-11-30 | P6-02 | ⬜ → 🟨 | provisioning verified, live alert pending |
| 2026-11-30 | P6-02 | ⬜ → 🟦 | started |
| 2026-11-30 | P6-01 | ⬜ → 🟨 | console built, browser check pending |
| 2026-11-30 | P6-01 | ⬜ → 🟦 | started |
| 2026-11-30 | P5-05 | ⬜ → 🟨 | suite written, not executed |
| 2026-11-30 | P5-03 | 🟦 → 🟨 | load tests stopped by user before re-run |
| 2026-11-30 | P5-03 | ⬜ → 🟦 | started |
| 2026-11-30 | P5-04 | → ✅ | 0 reassignments on broker restart |
| 2026-11-30 | P5-04 | ⬜ → 🟦 | started |
| 2026-11-30 | P5-02 | → ✅ | shed idle, never commands |
| 2026-11-30 | P5-02 | ⬜ → 🟦 | started |
| 2026-11-30 | P5-01 | → ✅ | 3 network zones |
| 2026-11-30 | P5-01 | ⬜ → 🟦 | started |
| 2026-11-30 | P4-06 | → ✅ | intents only, no position writes |
| 2026-11-30 | P4-05 | → ✅ | takeover 0.93 s |
| 2026-11-30 | P4-04 | → ✅ | matching default (D-16) |
| 2026-11-30 | P4-03 | → ✅ | fencing verified over MQTT |
| 2026-11-30 | P4-02 | → ✅ | 1k robots × 5k tasks in 339 s |
| 2026-11-30 | P4-01 | → ✅ | cancel → abort via scheduler |
| 2026-11-30 | P3-05 | → ✅ | API on :18000 (8000 busy) |
| 2026-11-30 | P3-04 | → ✅ | fencing = (robot_id, epoch), D-07a |
| 2026-11-30 | P3-03 | → ✅ | stuck scan O(n busy) |
| 2026-11-30 | P3-02 | → ✅ | 7.26 s detection |
| 2026-11-30 | P3-01 | → ✅ | single ingest worker; shared-sub ready |
| 2026-11-30 | P2-04 | → ✅ | 1k robots ≈ 0.4 core |
| 2026-11-30 | P2-03 | → ✅ | brain/runner split |
| 2026-11-30 | P2-02 | → ✅ | 0.41 ms avg A* |
| 2026-11-30 | P2-01 | → ✅ | D-15 liveness ⟂ activity |
| 2026-11-30 | P1-04 | → ✅ | fleet.config + observability |
| 2026-11-30 | P1-03 | → ✅ | import-linter in pyproject |
| 2026-11-30 | P1-02 | → ✅ | host ports offset (11883/15432/13000…) — local ports busy |
| 2026-11-30 | P1-02 | ⬜ → 🟦 | started |
| 2026-11-30 | P1-01 | 🟦 → ✅ | skeleton, tooling, versions pinned |
| 2026-11-30 | P1-01 | ⬜ → 🟦 | started |
| 2026-11-30 | P0-05 | 🟨/⬜ → ✅ | Phase 0 review passed, defaults accepted |
| 2026-11-30 | P0-04 | 🟨/⬜ → ✅ | Phase 0 review passed, defaults accepted |
| 2026-11-30 | P0-03 | 🟨/⬜ → ✅ | Phase 0 review passed, defaults accepted |
| 2026-11-30 | P0-02 | 🟨/⬜ → ✅ | Phase 0 review passed, defaults accepted |
| 2026-11-30 | P0-01 | 🟨/⬜ → ✅ | Phase 0 review passed, defaults accepted |
| 2026-11-30 | P3-05, P4-06, P6-01, P6-05 | backlog amended | operator UI added (D-12): early debug map, command API, console split |
| 2026-11-30 | P0-01..P0-04 | ⬜ → 🟨 | docs written, pending review |
| 2026-11-30 | — | TASKS.md created | |

---

## Ground rules

1. **Gate:** no application code until every Phase 0 task is ✅ and the Phase 0 review passes.
2. **Done means verified:** ✅ only when acceptance criteria are met and tests pass with real output under *Evidence*.
3. **No fabricated results:** evidence is real command output (trimmed) or `manual:` notes of what a human actually did;
   unperformed checks are written `UNVERIFIED`.
4. **Scope discipline:** no extra infrastructure/abstractions without a recorded decision (`D-xx`) in docs/ARCHITECTURE.md.
5. **Keep the Progress Summary current:** every status change updates the task block, tracker row, phase/overall
   totals, and the Update log.
6. **Version control:** one commit per completed task, message `<TaskID>: <summary>`, pushed to `main`; the TASKS.md
   update is part of that commit.

### Status legend

| Symbol | Meaning |
|---|---|
| ⬜ | Not started |
| 🟦 | In progress |
| 🟨 | Implemented / written, verification or review pending |
| ✅ | Done — acceptance met, tests pass, evidence recorded |
| ⛔ | Blocked (reason noted) |

### Learning notes (Python → AI/robotics)

Each phase practises specific skills: P1 tooling & typing · P2 dataclasses/pydantic, algorithms (A*), asyncio ·
P3 concurrency, data structures (heaps), MQTT · P4 SQL transactions, distributed coordination (leases, fencing) ·
P5 performance profiling, failure testing · P6 web + observability · P7 MAPF, reinforcement learning, ROS 2.

---

# Phase 0 — Requirements, architecture, problems & solutions

### P0-01 — Requirements, scope, and glossary
- **Objective:** Capture functional requirements (telemetry, state tracking, scheduling, disconnect detection, reassignment, dashboard, chaos) and non-functional ones (1k robots, design for 10k, safety, stability, cost).
- **Dependencies:** none
- **Files/Components:** `docs/ARCHITECTURE.md` intro, §1
- **Implementation details:** Principles are testable; glossary terms: lease, epoch, SUSPECT/OFFLINE, shedding.
- **Acceptance criteria:** Every spec bullet maps to a row in *Traceability*.
- **Test cases:** Review.
- **Status:** ✅
- **Evidence:** manual: user approved Phase 0 with defaults on 2026-11-30

### P0-02 — Architecture, topology, module rules
- **Objective:** Define processes, transport, module layout and import rules.
- **Dependencies:** P0-01
- **Files/Components:** ARCHITECTURE §2–4, §7, §12
- **Implementation details:** MQTT topics/QoS, ingest partitioning, scheduler tick design, chaos actions, backpressure.
- **Acceptance criteria:** Each later task can cite a section.
- **Test cases:** Review.
- **Status:** ✅
- **Evidence:** manual: user approved Phase 0 with defaults on 2026-11-30

### P0-03 — State machines, data model, sequences
- **Objective:** Robot and task FSMs, tables, main and failure sequence diagrams.
- **Dependencies:** P0-02
- **Files/Components:** ARCHITECTURE §5, §6, §8, §9
- **Acceptance criteria:** Every transition has trigger/guard/side effects; no-double-assignment enforced by schema.
- **Test cases:** Review.
- **Status:** ✅
- **Evidence:** manual: user approved Phase 0 with defaults on 2026-11-30

### P0-04 — Problems/risks, decisions, versions
- **Objective:** PS-01..PS-14 each with solution and verifying task; decisions D-01..D-11.
- **Dependencies:** P0-03
- **Files/Components:** ARCHITECTURE §13–15
- **Implementation details:** Library versions remain PROPOSED until P1-01 verifies them.
- **Acceptance criteria:** Every PS names a task/test.
- **Test cases:** Review.
- **Status:** ✅
- **Evidence:** manual: user approved Phase 0 with defaults on 2026-11-30

### P0-05 — Phase 0 review gate
- **Objective:** User reviews docs and answers open questions (ARCHITECTURE §15).
- **Dependencies:** P0-01..P0-04
- **Acceptance criteria:** Open questions resolved and recorded as decisions; P0 tasks → ✅.
- **Test cases:** —
- **Status:** ✅
- **Evidence:** manual: user approved Phase 0 with defaults on 2026-11-30

# Phase 1 — Foundation & tooling

### P1-01 — Project skeleton and version pinning
- **Objective:** `pyproject.toml` (uv), package layout from ARCHITECTURE §3, ruff, mypy, pytest + pytest-asyncio.
- **Dependencies:** P0-05
- **Files/Components:** `pyproject.toml`, `fleet/`, `tests/`
- **Implementation details:** Verify latest stable versions of D-11 libraries; record them, mark D-09/D-11 ACCEPTED.
- **Acceptance criteria:** `uv run ruff check`, `uv run mypy fleet`, `uv run pytest` all pass on an empty smoke test.
- **Test cases:** smoke test imports package.
- **Status:** ✅
- **Evidence:** `uv run ruff check .` → All checks passed!; `uv run mypy` (strict) → Success: no issues found in 9 source files; `uv run pytest` → 2 passed in 0.47s. Versions pinned in uv.lock, recorded in ARCHITECTURE D-11; src layout D-14.

### P1-02 — Local infrastructure via docker compose
- **Objective:** Mosquitto, Postgres, Prometheus, Grafana, Toxiproxy with health checks.
- **Dependencies:** P1-01
- **Files/Components:** `deploy/`
- **Acceptance criteria:** `docker compose up -d` → all healthy; `mosquitto_pub/sub` round-trip through Toxiproxy works.
- **Test cases:** integration test publishing and receiving one message via proxy.
- **Status:** ✅
- **Evidence:** `docker compose up -d --wait` → mosquitto, toxiproxy, postgres, prometheus, grafana all (healthy). `pytest tests/integration` → 3 passed (MQTT pub via Toxiproxy :21883 received on :11883; Toxiproxy API lists mqtt; Postgres select 1).

### P1-03 — CI and dependency contracts
- **Objective:** GitHub Actions running lint, type check, unit tests; import-linter contracts from §3.
- **Dependencies:** P1-01
- **Acceptance criteria:** CI green; a deliberate forbidden import fails the contract locally.
- **Test cases:** contract check.
- **Status:** ✅
- **Evidence:** `uv run lint-imports` → 3 kept, 0 broken; adding `import fleet.storage` to fleet.domain → "domain is pure … BROKEN" (reverted). CI workflow .github/workflows/ci.yml (checks + integration jobs); first remote run result: UNVERIFIED until checked.

### P1-04 — Config, logging, metrics helpers
- **Objective:** pydantic-settings config, structlog JSON logs, prometheus-client helper.
- **Dependencies:** P1-01
- **Acceptance criteria:** env overrides work; `/metrics` served by a sample app.
- **Test cases:** unit tests for config parsing.
- **Status:** ✅
- **Evidence:** `pytest tests/unit` → 6 passed (env override FLEET_*, invalid ratio rejected, JSON log carries service/robot_id, /metrics serves fleet_telemetry_msgs_total); mypy strict clean. P1-03 CI run 46422669464: success.

# Phase 2 — Domain core & simulator

### P2-01 — Domain models and message schemas
- **Objective:** Robot/task enums & FSM transition functions (pure), pydantic message models (§7.2).
- **Dependencies:** P1-01
- **Files/Components:** `fleet/domain/`, `fleet/messaging/schemas.py`
- **Acceptance criteria:** Illegal transitions raise; round-trip encode/decode for every message.
- **Test cases:** table-driven tests covering every row in §5.1 and §5.2; property tests (hypothesis) for codec.
- **Status:** ✅
- **Evidence:** `pytest tests/unit` → 30 passed: every (state,event) pair outside the table raises IllegalTransition; liveness thresholds; task requeue → FAILED after 3 attempts; hypothesis round-trip of Telemetry/Command; extra fields rejected. mypy strict + lint-imports clean.

### P2-02 — Warehouse grid and A* planning
- **Objective:** Grid map loader (shelves, aisles, stations, chargers), A* with Manhattan heuristic.
- **Dependencies:** P2-01
- **Acceptance criteria:** Shortest path on known maps; unreachable → None; 200×100 path < 5 ms average.
- **Test cases:** fixed maps, blocked goals, benchmark.
- **Status:** ✅
- **Evidence:** `pytest tests/unit/test_grid.py -s` → 5 passed; shortest path length verified (9 steps on test maze), unreachable/blocked → None; generated 200×100 warehouse: 100 pick→station paths, "avg astar 200x100: 0.41 ms" (target < 5 ms).

### P2-03 — Virtual robot
- **Objective:** asyncio robot: moves along path, drains/charges battery, executes assigned task, publishes telemetry at 1 Hz (0.2 Hz idle), handles assign/abort with epoch.
- **Dependencies:** P2-02, P1-02
- **Acceptance criteria:** Robot completes an assigned task end-to-end against a stub backend; ignores stale-epoch commands.
- **Test cases:** unit with fake clock + fake MQTT; integration with Mosquitto.
- **Status:** ✅
- **Evidence:** `pytest` → 49 passed. Unit (fake clock): assign→pickup→dropoff→COMPLETED ack, idempotent duplicate assign, stale epoch rejected, abort, 1 Hz fixed-rate heartbeat, low battery→charger→IDLE, fault keeps task_id, stuck robot, pause/goto. Integration over Mosquitto via Toxiproxy: ACCEPTED→COMPLETED; power_off → Last-Will offline then online with new session_id.

### P2-04 — Simulator runner and sharding
- **Objective:** CLI `fleet-sim --robots 0-999 --seed 42`; multi-process sharding; reconnect with exponential backoff + full jitter.
- **Dependencies:** P2-03
- **Acceptance criteria:** 1,000 robots publish at target rate with CPU measured and recorded; reconnect jitter distribution tested.
- **Test cases:** rate test, backoff unit test.
- **Status:** ✅
- **Evidence:** `fleet-sim --robots 0-999 --procs 4` (45 s run) + `scripts/telemetry_rate.py` → "msgs=16398 rate=988/s robots_seen=1000 window=16.6s". sim_stats per shard: 250/250 connected, cpu_s≈4.2 over 41.6 s wall (~10% of a core), rss≈52 MB; 0 errors. Unit: deterministic robot placement independent of sharding; full-jitter backoff bounds/spread.

# Phase 3 — Telemetry ingest & liveness

### P3-01 — Fleet State ingest and registry
- **Objective:** Shared-subscription consumer, registry, `seq` ordering, dedupe, snapshot API.
- **Dependencies:** P2-01, P1-02
- **Acceptance criteria:** Out-of-order/duplicate messages ignored (PS-04); ingest lag p95 < 200 ms at 1k robots.
- **Test cases:** unit (reorder/dup), integration with simulator.
- **Status:** ✅
- **Evidence:** `pytest tests/unit/test_registry.py` → 9 passed (dup/reorder dropped, new session resets seq, heap bounded). Integration `test_ingest_and_snapshot`: 30 sim robots → /snapshot has 30 robots, dropped_stale=0. `fleet-state` CLI added (HTTP :8101, metrics :9101).

### P3-02 — Liveness monitor
- **Objective:** SUSPECT at 3 s, OFFLINE at 10 s or Last-Will; heap-based scan; events on `fleet/_events`.
- **Dependencies:** P3-01
- **Acceptance criteria:** Killed robot detected OFFLINE in ≤ 10.5 s; Last-Will path ≤ 2 s; no false OFFLINE under heavy latency+jitter (1.5 s ± 1 s) for 15 s (PS-01). *Amended 2026-11-30: MQTT runs on TCP, so packet loss surfaces as latency/jitter; Toxiproxy injects that directly.*
- **Test cases:** fake-clock unit tests; integration with Toxiproxy loss.
- **Status:** ✅
- **Evidence:** Unit: SUSPECT at exactly 3 s, OFFLINE at 10 s, reported once, Last-Will only for current session. Integration over Toxiproxy (20 robots): latency 1500±1000 ms for 15 s → 0 OFFLINE; timeout toxic both directions → "all 20 OFFLINE after 7.26s via [last_will]" (≤ 10.5 s); heal → all ONLINE again. Last-Will path: test_last_will_offline_fast < 2 s.

### P3-03 — Stuck watchdog and fault events
- **Objective:** BUSY with no progress for 30 s → FAULTED; telemetry `fault` → event.
- **Dependencies:** P3-02
- **Acceptance criteria:** PS-09 scenario detected.
- **Test cases:** unit with fake clock.
- **Status:** ✅
- **Evidence:** `test_stuck_detection`: BUSY with unchanged pose → STUCK event at 31 s (threshold 30 s) carrying task_id, once; moving again clears. `test_fault_event_once_with_task`: FAULTED event once with task_id.

### P3-04 — Database schema and repositories
- **Objective:** Alembic migrations for §8 tables; partial unique indexes; async repositories; periodic snapshots.
- **Dependencies:** P1-02
- **Acceptance criteria:** Inserting two active assignments for one task or one robot fails with constraint error.
- **Test cases:** integration tests against Postgres.
- **Status:** ✅
- **Evidence:** `alembic upgrade head` created 6 tables; pg_indexes shows `ux_assign_task_active … WHERE active` and `ux_assign_robot_active … WHERE active`. `pytest tests/integration/test_repo.py` → 7 passed: lifecycle with CAS; direct INSERT of 2nd active lease → IntegrityError; 5 concurrent assigns of one task → exactly 1 wins; requeue → FAILED after max_attempts; stale (robot,epoch) release ignored; unacked lease not renewed; cancel audited.

### P3-05 — Read-only debug map
- **Objective:** Minimal FastAPI page + WebSocket pushing Fleet State snapshot (≤ 5 Hz); canvas grid with robots colored by state (ARCHITECTURE §7.7 step 1).
- **Dependencies:** P3-01, P2-02
- **Files/Components:** `fleet/api/`, `fleet/api/static/`
- **Acceptance criteria:** 1,000 simulated robots visible and moving; killed robot turns SUSPECT → OFFLINE color.
- **Test cases:** WebSocket snapshot test (httpx/websockets); manual visual check.
- **Status:** ✅
- **Evidence:** fleet-state + fleet-api + fleet-sim 0-999: WS client → "frames=27 in 5s (5.4 Hz) robots=1000 counts={IDLE: 1000} bytes=58415"; GET / serves canvas page; exactly 1000 online events, 0 errors. Unit: /api/map, static assets, WS snapshot push. Found+fixed during the run: orphaned shard processes after parent SIGTERM/SIGKILL produced duplicate robot ids (PS-15) → event queue overflow crash; now shards exit with parent (verified 0 orphans after SIGKILL) and overflow is counted, not fatal. Visual browser check: UNVERIFIED (no browser in this session).

# Phase 4 — Scheduler & reassignment

### P4-01 — Task API
- **Objective:** FastAPI endpoints: create (single/bulk), list/filter, cancel; task generator for simulations.
- **Dependencies:** P3-04
- **Acceptance criteria:** OpenAPI documented; validation errors return 422.
- **Test cases:** API tests with httpx.
- **Status:** ✅
- **Evidence:** `pytest tests/integration/test_task_api.py` → passed: single + bulk create (201), shelf cell → 422 "not a free cell", negative coord → 422, generate 50 → stats {PENDING: 54}, filter/limit, 404, cancel of an ASSIGNED task returns aborting_robot and queues an abort operator command carrying the lease epoch, 2nd cancel → 409; OpenAPI lists /api/tasks.

### P4-02 — Scheduler v1 (greedy)
- **Objective:** Tick loop, candidate filtering (IDLE, battery > 30%, not SUSPECT), distance + battery scoring, auto-charge.
- **Dependencies:** P4-01, P3-02
- **Acceptance criteria:** 1,000 robots / 5,000 tasks all complete in simulation; no low-battery assignment (PS-10).
- **Test cases:** pure scoring unit tests; integration run.
- **Status:** ✅
- **Evidence:** Scale run (scripts in session): 1000 robots (fleet-sim --speed 8) + fleet-state + fleet-scheduler + fleet-api on 200×100 map, 5000 generated tasks → "t+339s {COMPLETED:5000}"; DB: 5000 completed leases, 0 active; scheduler/fleet-state errors 0; tick avg 0.29 s (578 ticks); avg assign wait 78 s, avg e2e 107 s (queue-bound: 5 tasks per robot). E2E test: 160 tasks / 40 robots → {COMPLETED: 160}, 160 completing leases, 53.4 s. Core test: nearest eligible robot chosen; battery 25% / SUSPECT / stuck / busy / paused excluded (PS-10).

### P4-03 — Leases, epoch fencing, reassignment
- **Objective:** Lease create/renew/expire, offline/fault-triggered reassignment with CAS, stale-epoch abort.
- **Dependencies:** P4-02
- **Acceptance criteria:** Each task reassigned exactly once per failure (PS-02); healed partition robot gets abort, task never has two active owners (PS-03).
- **Test cases:** integration: kill robot mid-task; partition-heal scenario; concurrent reaper/ack race test.
- **Status:** ✅
- **Evidence:** `test_scheduler_core.py` 9 passed: OFFLINE → task PENDING → reassigned to B with new epoch; A returns with old epoch → ABORT sent, A late COMPLETED ignored, B completes, attempt=2 (PS-02/PS-03); ack timeout → released (reason ack_timeout) + reassigned; heartbeat renews lease, SUSPECT stops renewal → backstop release; FAILED after max_attempts; rejected assign released; STUCK → released + maintenance flag. E2E over MQTT: robot power_off(14 s) mid-task → task completed by another robot (attempt 2); victim events [robot_offline, task_released, robot_online, stale_epoch_abort]; victim brain dropped the task.

### P4-04 — Scheduler v2: batch matching
- **Objective:** Min-cost matching per tick (scipy); compare throughput and travel distance with v1.
- **Dependencies:** P4-02
- **Acceptance criteria:** Comparison table recorded; strategy switchable by config.
- **Test cases:** unit on small known instances.
- **Status:** ✅
- **Evidence:** `scripts/compare_strategies.py` → matching saves 18–40% travel-to-pickup vs greedy (e.g. 500 robots × 500 tasks: 15.2 → 9.0 cells/task) at ≤ 16.8 ms per batch; table in ARCHITECTURE §7.4. Unit: matching beats greedy on the classic trap, rectangular, one robot per task, queue head only. Core test `test_matching_strategy_end_to_end` passes; strategy chosen by FLEET_SCHEDULER_STRATEGY (default matching, D-16).

### P4-05 — Leader election and failover
- **Objective:** Advisory-lock leadership; standby takes over and reloads leases.
- **Dependencies:** P4-03
- **Acceptance criteria:** Kill leader → standby assigns within 5 s; never two leaders (PS-06).
- **Test cases:** integration with two scheduler processes.
- **Status:** ✅
- **Evidence:** `pytest tests/integration/test_leader_failover.py` → "standby took over in 0.93s; 40 tasks done 41.4s after; max simultaneous leaders=1 over 895 samples"; all 40 COMPLETED. Bug found+fixed: lock connection was returned to the pool still holding the session advisory lock → standby never took over; now invalidated on leadership loss. Killing the leader DB session from Postgres (pg_terminate_backend): UNVERIFIED (covered by the 1 s _hold probe, not tested).

### P4-06 — Operator command API
- **Objective:** Endpoints for pause/resume, send to charger, go to cell, maintenance/return to service, drain zone; stored in `operator_commands`, executed by scheduler with epoch fencing; audited in `events` (ARCHITECTURE §7.7, §8).
- **Dependencies:** P4-03
- **Acceptance criteria:** Commands to OFFLINE robots are rejected; go-to-cell on a BUSY robot requires explicit task cancel/reassign; every command has an audit event. No endpoint can set robot position.
- **Test cases:** API + integration tests per command; stale-epoch rejection.
- **Status:** ✅
- **Evidence:** `pytest tests/integration/test_operator_api.py` → 2 passed. API: unknown robot 404, OFFLINE 409, goto/maintenance on BUSY 409 (cancel first), missing/shelf target 422, unknown kind 422, PUT/PATCH /api/robots/{id} → 405 (no way to set position/state), audit event operator_goto with actor. Scheduler: GOTO/PAUSE sent with DB epoch, paused flag set, ack → ACKED / REJECTED, paused robot gets no task. Over MQTT: goto delivered, robot reached the station, command ACKED; pause reached the robot. Bug fixed: command for a robot not yet registered hit FK error → API registers it first. Full suite: 91 passed (171 s); ruff/mypy/import-linter clean.

# Phase 5 — Chaos, overload & scale

### P5-01 — Chaos scenario engine
- **Objective:** YAML scenarios (§7.5), seeded scheduler of actions, Toxiproxy driver, robot-side injectors.
- **Dependencies:** P2-04, P1-02
- **Acceptance criteria:** Same seed → same event timeline (PS-14).
- **Test cases:** determinism test.
- **Status:** ✅
- **Evidence:** Unit `test_chaos_plan.py` 5 passed: same seed → identical plan, different seed → different (PS-14); fraction/count/zone selection; plan identical for every shard; invalid action/fraction rejected; 4 shipped scenarios parse. Integration `test_chaos_engine.py`: 15 robots in 3 Toxiproxy zones, partition mqtt_b → "zone_b=5 offline=5" (exactly that zone, nobody else), fault → 2 FAULTED events, battery 4% → 2 CHARGING; zone b back ONLINE after heal; toxics list empty afterwards. Bug fixed: interrupted runs stranded toxics (zone stayed dead) → runner removes its toxics on exit, tests reset Toxiproxy first.

### P5-02 — Backpressure and shedding
- **Objective:** Bounded ingest queue, idle-telemetry sampling, command priority, API rate limits.
- **Dependencies:** P3-01
- **Acceptance criteria:** Under 10× burst, command/ack latency p95 stays < 500 ms; shed metric increases (PS-05).
- **Test cases:** burst scenario.
- **Status:** ✅
- **Evidence:** `test_overload.py`: 300 robots, 10x burst for 20 s (chaos burst step), 400 tasks created mid-burst → "processed 1608 msg/s, shed 878 msg/s, acks=400, cmd→ack p95 ≤ 0.5 s, false OFFLINE=0". Unit: admission policy (idle+recent shed; task-holding, unknown, stale ≥2 s, status always admitted), token bucket, API writes → 429 + Retry-After after burst while GETs unaffected. New metrics: fleet_ingest_queue_depth, sched_cmd_ack_seconds, api_throttled_total; aiomqtt incoming queue hard-bounded (ingest_queue_max).

### P5-03 — Scale benchmark and cost report
- **Objective:** Run 1k/5k/10k robots; record msgs/s, MB/s, CPU, RAM, DB writes/s; profile hot paths.
- **Dependencies:** P4-03, P5-02
- **Acceptance criteria:** Table in `docs/ARCHITECTURE.md` §10.3 with real numbers; bottlenecks identified (PS-11, PS-12, PS-13).
- **Test cases:** benchmark script.
- **Status:** 🟨
- **Evidence:** Partial (before fixes): bench 1k/5k/10k × idle hb 1 s/5 s — 1k@1s 983 msg/s, fleet-state 0.10 core; 5k@1s 4,797 processed + 313 shed; 10k@1s only 2,377 processed + 1,187 shed, lag p95 > 5 s, fleet-state 1.02 core (saturated); 10k@5s idle 1,981 msg/s, 0.22 core. Profile found: paho MQTT v5 property parsing ~5x cost/msg, and an overload spiral (slow ingest → false SUSPECT/ONLINE storm → 102k queue-full events). Fixes coded (MQTT 3.1.1, hold liveness while ingest is behind, debug-level online/suspect logs, adaptive heartbeat, 30 s snapshots) — re-benchmark UNVERIFIED (stopped by user).

### P5-04 — Mass outage handling
- **Objective:** DEGRADED mode (> 50% silent → freeze reassignment); reconnect herd test.
- **Dependencies:** P4-03
- **Acceptance criteria:** Broker restart causes zero reassignments; reconnect spread over backoff window (PS-07, PS-08).
- **Test cases:** broker-down scenario.
- **Status:** ✅
- **Evidence:** `test_mass_outage.py` 2 passed. (1) all 3 zones blackholed 25 s with 30 robots mid-task: "degraded=1 recovered=1 bad releases=[] reconnect p10-p90 spread=10.2s, all done 48s after heal" → 30/30 COMPLETED. (2) real `docker stop` mosquitto 20 s: "bad releases=[] reconnect p10-p90 spread=5.2s, all done 72s after restart" → 30/30 COMPLETED; DEGRADED event was lost while the scheduler reconnected, the snapshot flag still froze reassignment (D-18). Unit: hysteresis enter > 50 % / exit < 20 %, not for < 10 robots or 40 % silent; core: OFFLINE ignored, no reap/assign, leases extended, normal after recovery. Bug fixed: 10 s default CONNECT timeout made reconnects a herd (1.6 s spread) → 3 s timeout (D-19).

### P5-05 — Chaos E2E suite
- **Objective:** pytest suite running scenarios: partition, partition-heal, crash, disconnect, stuck, burst, broker-down, task-flood.
- **Dependencies:** P5-01..P5-04
- **Acceptance criteria:** All pass; invariants checked after each: no task lost, no double ownership, every failed robot detected.
- **Test cases:** the suite itself.
- **Status:** 🟨
- **Evidence:** tests/chaos/test_scenarios.py + invariants.py written (zone partition, crash 10%, stuck, faults, mixed shift; invariants: no lost task, no double ownership/completion, every injected failure detected). NOT RUN — UNVERIFIED (stopped by user).

# Phase 6 — Dashboard, observability, security

### P6-01 — Operator console
- **Objective:** Extend the debug map: zoom/pan, filters, planned path, robot detail panel (pose, battery, task, epoch, last_seen, fault history), command buttons wired to P4-06, KPI panel (ARCHITECTURE §7.7 step 2).
- **Dependencies:** P3-05, P4-06
- **Acceptance criteria:** 1,000 robots render at ≥ 30 fps; clicking a robot shows live detail; each command works end-to-end; KPIs match Prometheus.
- **Test cases:** manual + WebSocket API test.
- **Status:** 🟨
- **Evidence:** Backend verified: `test_console_api.py` passed (KPIs: robots, utilization 0.5, completed 1, reassignments 1, queue 2, throughput/min, avg e2e; robot detail returns A* route from robot-reported goal, seen_s_ago; page serves console.js). Unit 73 + DB tests 19 passed; `node --check console.js` ok. UI features: zoom (wheel) / pan (drag) / fit, state filters with counts, search by id, robot panel (status, pose→goal, battery bar, task+attempt, epoch, last seen, route, history), commands (go-to by clicking a cell, charge, pause/resume, maintenance, return to service, cancel task) with ack follow-up, KPI strip, DEGRADED banner. Browser check (≥30 fps @1000 robots, click/commands end-to-end): UNVERIFIED — no load runs per user request. KPIs come from Postgres + live snapshot, not cross-checked against Prometheus.

### P6-02 — Grafana dashboards and alerts
- **Objective:** Provisioned dashboards for §10.1 metrics; alerts for offline spike, ingest lag, shed rate.
- **Dependencies:** P5-03
- **Acceptance criteria:** Dashboards load from provisioning; alert fires in a chaos scenario.
- **Test cases:** manual.
- **Status:** 🟨
- **Evidence:** `promtool check rules` → SUCCESS: 10 rules; `promtool test rules alerts_test.yml` → SUCCESS (FleetDegraded fires at 15 s not 5 s, RobotsOfflineSpike at 300/1000 offline, NoSchedulerLeader after 30 s, TelemetryShedding 100 msg/s, TasksFailing). The test caught a real bug: offline-spike rule compared a labelled vector to an unlabelled one and could never fire → fixed with scalar(). After recreate: Prometheus /api/v1/rules shows group fleet with 10 rules, health ok; Grafana lists "Fleet overview" in folder Fleet with 24 panels; datasource health "Successfully queried the Prometheus API"; target host.docker.internal:9103 up when fleet-api runs. Alert firing during a live chaos scenario: UNVERIFIED (live runs paused by user); promtool test added to CI.

### P6-03 — Security
- **Objective:** Per-robot MQTT credentials + ACL, API token auth, audited operator actions (§11).
- **Dependencies:** P6-01
- **Acceptance criteria:** Robot r1 cannot publish to `fleet/r2/#`.
- **Test cases:** integration ACL test.
- **Status:** ✅
- **Evidence:** `pytest tests/integration/test_security.py` → 9 passed (run twice): robot A on the secure listener — own telemetry delivered; publishes to fleet/B/telemetry, fleet/B/cmd, fleet/_events dropped by ACL; A subscribed to fleet/B/cmd receives nothing, own cmd delivered; unknown user, anonymous, wrong password, and A's password used for B all refused; fleet-state with svc account ingests a secure robot via shared subscription and its events pass the ACL; API: no/bad token → 401, WS without token closed (4401), with ?token ok, page public; audited actor = token owner ("alice") even when body claims "mallory". Provisioning: gen_mqtt_auth.py 3 service accounts + 2000 robots hashed and reloaded via SIGHUP (18 s), --append for single robots. Regression: unit + infra/runner/task/console/operator tests pass. ARCHITECTURE §11 rewritten, D-20.

### P6-04 — README and demo
- **Objective:** Setup guide, architecture summary, one-command demo with chaos.
- **Dependencies:** P6-01
- **Acceptance criteria:** Fresh clone → demo running following README.
- **Test cases:** manual run.
- **Status:** ✅
- **Evidence:** README (make-based quick start, two run modes, ports, API, chaos, security, tests) + Makefile (`make help`: up/app/infra/down/clean/logs/ps/tasks/auth, dev-*, lint/typecheck/test-*/ci/bench) + Dockerfile + compose app services (migrate, fleet-state, scheduler, api, sim profile). `make up ROBOTS=10 TASKS=20` on this machine: image built, migrate exited 0, fleet-state/api healthy, scheduler leader_acquired, console GET / → 200, /healthz robots=10, tasks IN_PROGRESS → progressing; Prometheus job fleet: api/fleet-state/scheduler targets up; 10 rules loaded (FleetDegraded fired correctly after the robots were stopped). Fresh clone: uv sync + 73 unit tests pass. Found+fixed: httpx was a dev-only dependency but used at runtime (container crashed); Docker Desktop single-file bind mounts break when the file is replaced → Prometheus config mounted as a directory. Browser view of the console: still UNVERIFIED (P6-01).

### P6-05 — Console task management, chaos panel, replay
- **Objective:** Task list/filter/cancel, create task by clicking pickup → dropoff, chaos buttons calling the scenario engine, optional incident replay from `events`.
- **Dependencies:** P6-01, P5-01
- **Acceptance criteria:** Task created from map is completed by a robot; chaos button triggers partition and the map shows detection + reassignment.
- **Test cases:** API tests; manual demo recorded in Evidence.
- **Status:** ⬜
- **Evidence:** —

# Phase 7 — Stretch: AI & robotics bridge

### P7-01 — Multi-agent path finding
- **Objective:** Reservation-table / prioritized planning to avoid collisions; measure deadlocks and throughput.
- **Dependencies:** P5-05
- **Acceptance criteria:** Zero cell conflicts in 1k-robot run.
- **Status:** ⬜
- **Evidence:** —

### P7-02 — Learned dispatch policy
- **Objective:** Gymnasium env over the simulator; train RL/learned scoring; compare to v1/v2.
- **Dependencies:** P4-04
- **Acceptance criteria:** Comparison report with real numbers.
- **Status:** ⬜
- **Evidence:** —

### P7-03 — ROS 2 bridge
- **Objective:** Bridge one ROS 2 (Gazebo/turtlebot sim) robot to the MQTT protocol.
- **Dependencies:** P6-04
- **Acceptance criteria:** ROS robot appears on dashboard and completes a task.
- **Status:** ⬜
- **Evidence:** —

---

## Traceability

| Requirement / scenario | Implemented by | Verified by |
|---|---|---|
| Simulate 1,000 robots in a warehouse | P2-02, P2-03, P2-04 | P2-04, P5-03 |
| Continuous telemetry | P2-03, P3-01 | P3-01 |
| Backend tracks robot state | P3-01, P2-01 | P3-01 unit/integration |
| Scheduler assigns tasks | P4-01, P4-02, P4-04 | P4-02, P4-04 |
| Detect disconnected robots (PS-01) | P3-02 | P3-02, P5-05 |
| Reassign tasks from failed robots (PS-02, PS-03, PS-09) | P3-03, P4-03 | P4-03, P5-05 |
| Dashboard of fleet performance | P3-05, P6-01, P6-02 | P6-01, P6-02 |
| Operator UI: robot position/info, commands, tasks (D-12) | P3-05, P4-06, P6-01, P6-05 | P4-06, P6-01, P6-05 |
| Simulate network faults, disconnects, overload (PS-05, PS-07, PS-08) | P5-01, P5-02, P5-04 | P5-05 |
| Scale to 10,000, cost control (PS-11, PS-12, PS-13) | P3-02, P5-02, P5-03 | P5-03 |
| Safety / stability (PS-06, PS-14) | P4-05, P5-01, P6-03 | P4-05, P5-01, P6-03 |
