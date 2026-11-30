"""Robot activity state machine and liveness classification (ARCHITECTURE §5.1, D-15).

Activity (what the robot is doing) is reported by the robot itself; liveness (can we hear it) is judged by the
backend. Keeping them orthogonal means "SUSPECT while BUSY" needs no extra states.
"""

from enum import StrEnum


class RobotState(StrEnum):
    IDLE = "IDLE"
    ASSIGNED = "ASSIGNED"
    BUSY = "BUSY"
    CHARGING = "CHARGING"
    FAULTED = "FAULTED"
    MAINTENANCE = "MAINTENANCE"


class RobotEvent(StrEnum):
    ASSIGN = "ASSIGN"
    START = "START"  # robot accepted and began the task
    ACK_TIMEOUT = "ACK_TIMEOUT"
    COMPLETE = "COMPLETE"
    ABORT = "ABORT"  # lease revoked / stale epoch / operator cancel
    FAULT = "FAULT"
    LOW_BATTERY = "LOW_BATTERY"
    CHARGED = "CHARGED"
    MAINTENANCE = "MAINTENANCE"
    RETURN_TO_SERVICE = "RETURN_TO_SERVICE"


class IllegalTransition(ValueError):
    def __init__(self, state: StrEnum, event: StrEnum) -> None:
        super().__init__(f"illegal transition: {state} --{event}-->")
        self.state, self.event = state, event


S, E = RobotState, RobotEvent
_WORKING = (S.IDLE, S.ASSIGNED, S.BUSY, S.CHARGING)

ROBOT_TRANSITIONS: dict[tuple[RobotState, RobotEvent], RobotState] = {
    (S.IDLE, E.ASSIGN): S.ASSIGNED,
    (S.ASSIGNED, E.START): S.BUSY,
    (S.ASSIGNED, E.ACK_TIMEOUT): S.IDLE,
    (S.ASSIGNED, E.ABORT): S.IDLE,
    (S.BUSY, E.ABORT): S.IDLE,
    (S.BUSY, E.COMPLETE): S.IDLE,
    (S.IDLE, E.LOW_BATTERY): S.CHARGING,
    (S.CHARGING, E.CHARGED): S.IDLE,
    (S.FAULTED, E.MAINTENANCE): S.MAINTENANCE,
    (S.FAULTED, E.RETURN_TO_SERVICE): S.IDLE,
    (S.MAINTENANCE, E.RETURN_TO_SERVICE): S.IDLE,
    **{(st, E.FAULT): S.FAULTED for st in _WORKING},
    **{(st, E.MAINTENANCE): S.MAINTENANCE for st in (S.IDLE, S.CHARGING)},
}


def next_robot_state(state: RobotState, event: RobotEvent) -> RobotState:
    try:
        return ROBOT_TRANSITIONS[(state, event)]
    except KeyError:
        raise IllegalTransition(state, event) from None


class Liveness(StrEnum):
    ONLINE = "ONLINE"
    SUSPECT = "SUSPECT"
    OFFLINE = "OFFLINE"


def classify_liveness(now: float, last_seen: float, suspect_after: float, offline_after: float) -> Liveness:
    silent = now - last_seen
    if silent > offline_after:
        return Liveness.OFFLINE
    if silent > suspect_after:
        return Liveness.SUSPECT
    return Liveness.ONLINE
