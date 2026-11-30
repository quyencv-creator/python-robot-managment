"""Task lifecycle (ARCHITECTURE §5.2)."""

from dataclasses import dataclass
from enum import StrEnum

from fleet.domain.robot import IllegalTransition


class TaskStatus(StrEnum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskEvent(StrEnum):
    ASSIGN = "ASSIGN"
    START = "START"
    COMPLETE = "COMPLETE"
    LOSE_LEASE = "LOSE_LEASE"  # robot offline/faulted/ack timeout/lease expired
    CANCEL = "CANCEL"


TERMINAL = frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})


@dataclass(frozen=True, slots=True)
class TaskTransition:
    status: TaskStatus
    attempt: int


def next_task_state(status: TaskStatus, attempt: int, event: TaskEvent, max_attempts: int) -> TaskTransition:
    """Return the new (status, attempt). ``attempt`` counts assignments made so far."""
    T = TaskStatus
    match status, event:
        case T.PENDING, TaskEvent.ASSIGN:
            return TaskTransition(T.ASSIGNED, attempt + 1)
        case T.ASSIGNED, TaskEvent.START:
            return TaskTransition(T.IN_PROGRESS, attempt)
        case ((T.ASSIGNED | T.IN_PROGRESS), TaskEvent.COMPLETE):
            return TaskTransition(T.COMPLETED, attempt)
        case ((T.ASSIGNED | T.IN_PROGRESS), TaskEvent.LOSE_LEASE):
            return TaskTransition(T.FAILED if attempt >= max_attempts else T.PENDING, attempt)
        case ((T.PENDING | T.ASSIGNED | T.IN_PROGRESS), TaskEvent.CANCEL):
            return TaskTransition(T.CANCELLED, attempt)
    raise IllegalTransition(status, event)
