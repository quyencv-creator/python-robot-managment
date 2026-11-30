import json
import urllib.request

import pytest

from fleet.config import Settings
from fleet.observability.logging import configure_logging, get_logger
from fleet.observability.metrics import TELEMETRY_MSGS, start_metrics_server


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLEET_OFFLINE_AFTER_S", "7.5")
    monkeypatch.setenv("FLEET_MQTT_PORT", "1999")
    s = Settings()
    assert s.offline_after_s == 7.5
    assert s.mqtt_port == 1999
    assert s.suspect_after_s == 3.0


def test_invalid_ratio_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLEET_DEGRADED_SILENT_RATIO", "1.5")
    with pytest.raises(ValueError):
        Settings()


def test_json_log_has_service(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("unit", json=True)
    get_logger().info("hello", robot_id="r1")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["service"] == "unit" and line["robot_id"] == "r1" and line["event"] == "hello"


def test_metrics_endpoint() -> None:
    start_metrics_server(19999)
    TELEMETRY_MSGS.inc()
    body = urllib.request.urlopen("http://127.0.0.1:19999/metrics").read().decode()
    assert "fleet_telemetry_msgs_total" in body
