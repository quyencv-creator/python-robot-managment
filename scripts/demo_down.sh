#!/usr/bin/env bash
# Stop the demo started by scripts/demo.sh. --all also stops the docker stack.
set -euo pipefail
cd "$(dirname "$0")/.."
DEMO=.demo
if [ -f "$DEMO/pids" ]; then
  # simulator first, so robots disconnect before the backend goes away
  tac "$DEMO/pids" | while read -r pid name; do
    if kill -0 "$pid" 2>/dev/null; then
      kill -TERM -- "-$pid" 2>/dev/null || true
      echo "stopped $name"
    fi
  done
  sleep 2
  tac "$DEMO/pids" | while read -r pid _; do kill -KILL -- "-$pid" 2>/dev/null || true; done
  rm -f "$DEMO/pids"
else
  echo "no demo running"
fi
curl -fs -XPOST http://127.0.0.1:18474/reset >/dev/null 2>&1 || true  # never leave chaos toxics behind
if [ "${1:-}" = "--all" ]; then
  docker compose -f deploy/docker-compose.yml down
fi
