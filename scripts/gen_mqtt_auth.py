"""Provision MQTT accounts for the SECURE listener (P6-03): service accounts + robots, hashed by mosquitto_passwd,
then reload the broker (SIGHUP) — no restart, connected clients stay up.

    uv run python scripts/gen_mqtt_auth.py --robots 0-9999 [--extra itest-a itest-b]

Secrets come from FLEET_ROBOT_SECRET / FLEET_SERVICE_SECRET (defaults are DEV ONLY).
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

from fleet.config import get_settings
from fleet.messaging.auth import SERVICE_USERS, robot_password, service_password
from fleet.sim.fleet import parse_range, robot_id

CONTAINER = "fleet-mosquitto-1"


def main() -> None:
    s = get_settings()
    a = argparse.ArgumentParser()
    a.add_argument("--robots", default="0-999")
    a.add_argument("--extra", nargs="*", default=[], help="additional robot ids")
    a.add_argument("--append", action="store_true", help="only add --extra robots to the existing file")
    args = a.parse_args()
    if args.append:
        cmds = [
            f"mosquitto_passwd -b /mosquitto/config/passwd {rid} {robot_password(s.robot_secret, rid)}"
            for rid in args.extra
        ]
        subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", " && ".join([*cmds, "kill -HUP 1"])], check=True)
        print(f"added {len(args.extra)} robots; broker reloaded")
        return
    lines = [f"{u}:{service_password(s.service_secret, u)}" for u in SERVICE_USERS]
    ids = [robot_id(i) for i in parse_range(args.robots)] + list(args.extra)
    lines += [f"{rid}:{robot_password(s.robot_secret, rid)}" for rid in ids]
    with tempfile.NamedTemporaryFile("w", suffix=".passwd", delete=False) as f:
        f.write("\n".join(lines) + "\n")
        plain = Path(f.name)
    try:
        subprocess.run(["docker", "cp", str(plain), f"{CONTAINER}:/tmp/passwd"], check=True)
        subprocess.run(
            [
                "docker",
                "exec",
                CONTAINER,
                "sh",
                "-c",
                "mosquitto_passwd -U /tmp/passwd && cp /tmp/passwd /mosquitto/config/passwd"
                " && chown mosquitto:mosquitto /mosquitto/config/passwd && chmod 0700 /mosquitto/config/passwd"
                " && rm /tmp/passwd && kill -HUP 1",
            ],
            check=True,
        )
    finally:
        plain.unlink()
    print(f"provisioned {len(SERVICE_USERS)} service accounts + {len(ids)} robots; broker reloaded")


if __name__ == "__main__":
    main()
