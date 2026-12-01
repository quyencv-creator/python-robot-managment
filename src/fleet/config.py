"""Typed configuration loaded from environment variables prefixed ``FLEET_`` (ARCHITECTURE §3, D-05)."""

from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FLEET_", env_file=".env", extra="ignore")

    # Transport
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 11883  # direct broker (backend services)
    mqtt_robot_port: int = 21883  # through Toxiproxy (simulator)
    toxiproxy_api: str = "http://127.0.0.1:18474"
    # Security (D-20). Empty username = dev listener without auth.
    mqtt_username: str = ""
    mqtt_password: str = ""
    robot_secret: str = "dev-robot-secret-change-me"
    service_secret: str = "dev-service-secret-change-me"
    api_tokens: str = ""  # "alice:tok1,bob:tok2" → API requires Bearer token; empty = open (dev)

    # Storage
    pg_dsn: str = "postgresql+asyncpg://fleet:fleet@127.0.0.1:15432/fleet"

    # Liveness (seconds) — §5.1
    heartbeat_s: float = 1.0
    idle_heartbeat_s: float = 5.0
    suspect_after_s: float = 3.0
    offline_after_s: float = 10.0
    stuck_after_s: float = 30.0
    degraded_silent_ratio: Annotated[float, Field(ge=0, le=1)] = 0.5

    # Ingest overload — §7.6
    ingest_queue_max: int = 50_000
    ingest_high_water: int = 2_000
    shed_keep_s: float = 2.0  # an idle robot is always heard at least this often, even when shedding

    persist_snapshots: bool = True
    snapshot_every_s: float = 30.0

    # API protection
    api_write_rps: float = 20.0
    api_write_burst: int = 40

    # Scheduler — §7.4
    scheduler_tick_s: float = 0.5
    ack_timeout_s: float = 5.0
    lease_s: float = 15.0  # renewed by every heartbeat that shows the robot on the task
    abort_resend_s: float = 5.0
    reap_grace_s: float = 30.0  # ≥ robot reconnect backoff cap; see D-18a
    max_attempts: int = 3
    min_battery_assign: float = 30.0
    charge_below: float = 20.0
    charged_above: float = 90.0
    max_assign_per_tick: int = 500
    scheduler_strategy: str = "matching"  # greedy | matching (D-16)

    # Warehouse (all services must agree; simulator uses the same generator)
    map_width: int = 200
    map_height: int = 100

    # Ports
    fleet_state_host: str = "127.0.0.1"  # "fleet-state" inside docker compose
    fleet_state_http_port: int = 18101
    api_port: int = 18000
    metrics_port_base: int = 9101

    log_level: str = "INFO"
    log_json: bool = True


def get_settings() -> Settings:
    return Settings()
