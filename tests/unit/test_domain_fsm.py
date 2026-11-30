import itertools

import pytest

from fleet.domain.robot import (
    ROBOT_TRANSITIONS,
    IllegalTransition,
    Liveness,
    RobotEvent,
    RobotState,
    classify_liveness,
    next_robot_state,
)
from fleet.domain.task import TERMINAL, TaskEvent, TaskStatus, next_task_state

S, E = RobotState, RobotEvent


@pytest.mark.parametrize(
    ("state", "event", "expected"),
    [
        (S.IDLE, E.ASSIGN, S.ASSIGNED),
        (S.ASSIGNED, E.START, S.BUSY),
        (S.ASSIGNED, E.ACK_TIMEOUT, S.IDLE),
        (S.BUSY, E.COMPLETE, S.IDLE),
        (S.BUSY, E.ABORT, S.IDLE),
        (S.BUSY, E.FAULT, S.FAULTED),
        (S.IDLE, E.LOW_BATTERY, S.CHARGING),
        (S.CHARGING, E.CHARGED, S.IDLE),
        (S.FAULTED, E.MAINTENANCE, S.MAINTENANCE),
        (S.MAINTENANCE, E.RETURN_TO_SERVICE, S.IDLE),
    ],
)
def test_robot_legal(state: RobotState, event: RobotEvent, expected: RobotState) -> None:
    assert next_robot_state(state, event) is expected


def test_robot_every_other_pair_is_illegal() -> None:
    for st, ev in itertools.product(RobotState, RobotEvent):
        if (st, ev) in ROBOT_TRANSITIONS:
            continue
        with pytest.raises(IllegalTransition):
            next_robot_state(st, ev)


def test_cannot_assign_busy_or_faulted() -> None:
    for st in (S.BUSY, S.FAULTED, S.CHARGING, S.MAINTENANCE, S.ASSIGNED):
        with pytest.raises(IllegalTransition):
            next_robot_state(st, E.ASSIGN)


@pytest.mark.parametrize(
    ("silent", "expected"),
    [
        (0, Liveness.ONLINE),
        (3.0, Liveness.ONLINE),
        (3.01, Liveness.SUSPECT),
        (10.0, Liveness.SUSPECT),
        (10.01, Liveness.OFFLINE),
    ],
)
def test_liveness(silent: float, expected: Liveness) -> None:
    assert classify_liveness(100 + silent, 100, 3, 10) is expected


T, TE = TaskStatus, TaskEvent


def test_task_happy_path() -> None:
    t = next_task_state(T.PENDING, 0, TE.ASSIGN, 3)
    assert (t.status, t.attempt) == (T.ASSIGNED, 1)
    t = next_task_state(t.status, t.attempt, TE.START, 3)
    assert t.status is T.IN_PROGRESS
    assert next_task_state(t.status, t.attempt, TE.COMPLETE, 3).status is T.COMPLETED


def test_task_requeue_then_fail_after_max_attempts() -> None:
    status, attempt = T.PENDING, 0
    for _ in range(2):
        tr = next_task_state(status, attempt, TE.ASSIGN, 3)
        tr = next_task_state(tr.status, tr.attempt, TE.LOSE_LEASE, 3)
        assert tr.status is T.PENDING
        status, attempt = tr.status, tr.attempt
    tr = next_task_state(status, attempt, TE.ASSIGN, 3)
    assert tr.attempt == 3
    assert next_task_state(tr.status, tr.attempt, TE.LOSE_LEASE, 3).status is T.FAILED


def test_terminal_states_reject_everything() -> None:
    for st, ev in itertools.product(TERMINAL, TaskEvent):
        with pytest.raises(IllegalTransition):
            next_task_state(st, 1, ev, 3)
