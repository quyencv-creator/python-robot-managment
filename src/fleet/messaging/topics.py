"""MQTT topic layout (ARCHITECTURE §7.2)."""

EVENTS = "fleet/_events"
TELEMETRY_ALL = "fleet/+/telemetry"
ACK_ALL = "fleet/+/ack"
STATUS_ALL = "fleet/+/status"


def telemetry(robot_id: str) -> str:
    return f"fleet/{robot_id}/telemetry"


def cmd(robot_id: str) -> str:
    return f"fleet/{robot_id}/cmd"


def ack(robot_id: str) -> str:
    return f"fleet/{robot_id}/ack"


def status(robot_id: str) -> str:
    return f"fleet/{robot_id}/status"


def shared(group: str, topic: str) -> str:
    """MQTT 5 shared subscription so N workers split the load."""
    return f"$share/{group}/{topic}"


def robot_id_of(topic: str) -> str:
    return topic.split("/")[1]
