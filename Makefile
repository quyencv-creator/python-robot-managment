# Fleet platform — common tasks. `make help` lists them.
# Everything in Docker:   make up        → console http://localhost:18000
# Services on the host:   make infra, then make dev-state / dev-scheduler / dev-api / dev-sim (one terminal each)

COMPOSE   := docker compose -f deploy/docker-compose.yml
ROBOTS    ?= 200
TASKS     ?= 400
SPEED     ?= 4
SCENARIO  ?=
API       ?= http://localhost:18000
ROBOT_RANGE := 0-$(shell echo $$(($(ROBOTS) - 1)))
export ROBOT_RANGE SPEED

.DEFAULT_GOAL := help
.PHONY: help up app infra down clean ps logs build restart tasks open auth \
        dev-state dev-scheduler dev-api dev-sim migrate \
        install lint fmt typecheck test test-unit test-integration test-chaos test-alerts bench dashboard ci

help: ## show this help
	@grep -hE '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  \033[36m%-17s\033[0m %s\n", $$1, $$2}'

# ---------------- run everything in Docker ----------------
up: build ## infra + services + ROBOTS simulated robots (default 200), then queue TASKS tasks
	$(COMPOSE) --profile sim up -d --wait
	@$(MAKE) --no-print-directory tasks
	@echo ""
	@echo "  Operator console  $(API)"
	@echo "  Grafana           http://localhost:13000  (Fleet overview)"
	@echo "  Prometheus        http://localhost:19090/alerts"

app: build ## infra + services, no robots
	$(COMPOSE) up -d --wait

infra: ## infrastructure only (broker, proxy, postgres, prometheus, grafana)
	$(COMPOSE) up -d --wait mosquitto toxiproxy postgres prometheus grafana

build: ## build the application image
	$(COMPOSE) build

down: ## stop and remove containers (keeps the database volume)
	-curl -fs -XPOST http://localhost:18474/reset >/dev/null 2>&1
	$(COMPOSE) --profile sim down

clean: ## down + delete the database volume
	$(COMPOSE) --profile sim down -v

restart: ## restart application services (after a code change: make build restart)
	$(COMPOSE) --profile sim up -d --wait --force-recreate fleet-state scheduler api sim

ps: ## container status
	$(COMPOSE) --profile sim ps

logs: ## follow application logs (s=service, e.g. make logs s=scheduler)
	$(COMPOSE) --profile sim logs -f --tail=100 $(s)

tasks: ## queue TASKS random tasks (default 400)
	@curl -fs -XPOST $(API)/api/tasks/generate -H 'content-type: application/json' -d '{"count": $(TASKS)}' \
	  && echo "  queued $(TASKS) tasks" || echo "  could not reach $(API)"

auth: ## provision MQTT accounts for the secure listener (ROBOTS robots + service accounts)
	uv run python scripts/gen_mqtt_auth.py --robots $(ROBOT_RANGE)

# ---------------- run services on the host (live reload of your edits) ----------------
install: ## install Python deps (uv)
	uv sync

migrate: ## apply DB migrations (host)
	uv run alembic upgrade head

dev-state: ## fleet-state on the host
	uv run fleet-state

dev-scheduler: ## scheduler on the host
	uv run fleet-scheduler

dev-api: ## API + console on the host (:18000)
	uv run fleet-api

dev-sim: ## simulated robots on the host (ROBOTS, SPEED, SCENARIO)
	uv run fleet-sim --robots $(ROBOT_RANGE) --speed $(SPEED) --ports 21883,21884,21885 $(if $(SCENARIO),--scenario $(SCENARIO))

# ---------------- quality ----------------
lint: ## ruff + import contracts
	uv run ruff check .
	uv run ruff format --check .
	uv run lint-imports

fmt: ## auto-format
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## mypy (strict)
	uv run mypy

test-unit: ## pure logic tests, no Docker
	uv run pytest tests/unit

test-integration: infra ## integration tests (needs the stack)
	uv run pytest tests/integration

test-chaos: infra ## chaos scenarios + fleet invariants (several minutes)
	uv run pytest tests/chaos -s

test-alerts: ## Prometheus alert rule unit tests
	docker run --rm --entrypoint promtool -v $(CURDIR)/deploy/prometheus:/p -w /p prom/prometheus:v3.5.0 test rules alerts_test.yml

test: test-unit test-integration ## unit + integration

ci: lint typecheck test-unit test-alerts ## the fast CI checks

bench: infra ## scale benchmark (1k/5k/10k robots; heavy)
	uv run python scripts/bench.py --robots 1000 5000 10000 --idle-heartbeat 1 5

dashboard: ## regenerate the Grafana dashboard JSON
	uv run python scripts/gen_dashboard.py
