"""Integration tests need `docker compose -f deploy/docker-compose.yml up -d --wait`; they skip otherwise."""

import os
import socket

import pytest

MQTT_HOST = os.environ.get("FLEET_TEST_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "11883"))
MQTT_PROXY_PORT = int(os.environ.get("MQTT_PROXY_PORT", "21883"))
TOXIPROXY_API = f"http://{MQTT_HOST}:{os.environ.get('TOXIPROXY_API_PORT', '18474')}"
PG_DSN = os.environ.get("FLEET_TEST_PG_DSN", "postgresql://fleet:fleet@127.0.0.1:15432/fleet")


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((MQTT_HOST, port)) == 0


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _port_open(MQTT_PORT):
        return
    skip = pytest.mark.skip(reason="local stack not running (deploy/docker-compose.yml)")
    for item in items:
        if "integration" in str(item.fspath) or "chaos" in str(item.fspath):
            item.add_marker(skip)
