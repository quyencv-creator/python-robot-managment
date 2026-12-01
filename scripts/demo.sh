#!/usr/bin/env bash
# Host-mode demo (P6-04): infra in Docker, services run on the host with uv, so code edits apply on restart.
# For everything in Docker use `make up` instead (do not run both at once: same ports).
#
#   scripts/demo.sh                          # 200 robots, 400 tasks
#   ROBOTS=1000 TASKS=3000 scripts/demo.sh
#   SCENARIO=scenarios/zone-partition.yaml scripts/demo.sh   # with chaos
#   scripts/demo_down.sh [--all]             # stop (and with --all also the docker stack)
#
# Logs and PIDs go to .demo/. Ports: console :18000, Grafana :13000, Prometheus :19090.
set -euo pipefail
cd "$(dirname "$0")/.."

ROBOTS=${ROBOTS:-200}
TASKS=${TASKS:-400}
SPEED=${SPEED:-4}
SCENARIO=${SCENARIO:-}
DEMO=.demo
mkdir -p "$DEMO"

need() { command -v "$1" >/dev/null || { echo "missing: $1 ($2)"; exit 1; }; }
need docker "https://docs.docker.com/get-docker/"
need uv "https://docs.astral.sh/uv/"
need curl "package manager"

if docker ps --format '{{.Names}}' | grep -qE '^fleet-(api|scheduler|fleet-state)-1$'; then
  echo "the all-Docker app is running (make up); stop it first: docker compose -f deploy/docker-compose.yml stop fleet-state scheduler api sim"
  exit 1
fi
if [ -s "$DEMO/pids" ]; then
  echo "a demo seems to be running ($DEMO/pids); run scripts/demo_down.sh first"; exit 1
fi

wait_http() {  # url, name
  for _ in $(seq 1 60); do curl -fs "$1" >/dev/null 2>&1 && return 0; sleep 1; done
  echo "timeout waiting for $2 ($1); see $DEMO/*.log"; exit 1
}

start() {  # name, command...  — own process group so demo_down.sh can stop children (simulator shards) too
  local name=$1; shift
  setsid "$@" >"$DEMO/$name.log" 2>&1 < /dev/null &
  echo "$! $name" >>"$DEMO/pids"
}

echo "1/5 infrastructure (docker compose)…"
docker compose -f deploy/docker-compose.yml up -d --wait mosquitto toxiproxy postgres prometheus grafana >/dev/null
echo "2/5 python deps + database schema…"
uv sync -q
uv run alembic upgrade head >/dev/null 2>&1
echo "3/5 services: fleet-state, scheduler, api…"
start fleet-state uv run fleet-state
start scheduler uv run fleet-scheduler
start api uv run fleet-api
wait_http http://127.0.0.1:18101/healthz fleet-state
wait_http http://127.0.0.1:18000/api/map api
echo "4/5 $ROBOTS robots (speed $SPEED cells/s, 3 network zones${SCENARIO:+, chaos: $SCENARIO})…"
start sim uv run fleet-sim --robots "0-$((ROBOTS - 1))" --speed "$SPEED" --ports 21883,21884,21885 \
  ${SCENARIO:+--scenario "$SCENARIO"}
for _ in $(seq 1 60); do
  n=$(curl -fs http://127.0.0.1:18101/healthz | sed -n 's/.*"robots":\([0-9]*\).*/\1/p')
  [ "${n:-0}" -ge "$ROBOTS" ] && break; sleep 1
done
echo "    robots online: ${n:-0}/$ROBOTS"
echo "5/5 $TASKS tasks…"
curl -fs -XPOST http://127.0.0.1:18000/api/tasks/generate -H 'content-type: application/json' \
  -d "{\"count\": $TASKS, \"seed\": 1}" >/dev/null

cat <<MSG

Demo running.
  Operator console   http://localhost:18000        (click a robot, send commands, watch KPIs)
  Grafana            http://localhost:13000        (dashboard "Fleet overview")
  Prometheus alerts  http://localhost:19090/alerts
  Task stats         curl localhost:18000/api/tasks/stats
  Logs               $DEMO/*.log

Try:  more work   curl -XPOST localhost:18000/api/tasks/generate -H 'content-type: application/json' -d '{"count":500}'
      chaos       stop with scripts/demo_down.sh, then SCENARIO=scenarios/mixed.yaml scripts/demo.sh
Stop: scripts/demo_down.sh   (add --all to stop the docker stack too)
MSG
