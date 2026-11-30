"""MQTT credentials (ARCHITECTURE §11, D-20).

Robot passwords are derived: ``HMAC-SHA256(robot_secret, robot_id)``. The broker only stores hashes, the fleet
provisioning secret never leaves the provisioning side, and one leaked robot password exposes one robot only.
"""

import hashlib
import hmac

SERVICE_USERS = ("svc-fleet-state", "svc-scheduler", "svc-ops")


def robot_password(secret: str, robot_id: str) -> str:
    return hmac.new(secret.encode(), robot_id.encode(), hashlib.sha256).hexdigest()[:32]


def service_password(secret: str, user: str) -> str:
    return hmac.new(secret.encode(), f"service:{user}".encode(), hashlib.sha256).hexdigest()[:32]


def service_credentials(username: str, password: str, service_secret: str) -> tuple[str | None, str | None]:
    """(username, password) for aiomqtt.Client: none on the dev listener; derived password if only a user is set."""
    if not username:
        return None, None
    return username, password or service_password(service_secret, username)
