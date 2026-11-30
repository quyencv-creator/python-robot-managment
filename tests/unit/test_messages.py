from hypothesis import given
from hypothesis import strategies as st

from fleet.domain.robot import RobotState
from fleet.messaging import topics
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, TaskSpec, Telemetry

ident = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)
coord = st.tuples(st.integers(0, 500), st.integers(0, 500))


@given(
    rid=ident,
    seq=st.integers(0, 2**40),
    x=st.integers(0, 500),
    y=st.integers(0, 500),
    battery=st.floats(0, 100),
    state=st.sampled_from(RobotState),
    task=st.none() | ident,
    epoch=st.integers(0, 10**6),
    fault=st.none() | ident,
)
def test_telemetry_roundtrip(
    rid: str,
    seq: int,
    x: int,
    y: int,
    battery: float,
    state: RobotState,
    task: str | None,
    epoch: int,
    fault: str | None,
) -> None:
    m = Telemetry(
        robot_id=rid,
        session_id="s",
        seq=seq,
        ts=1.5,
        x=x,
        y=y,
        battery=battery,
        state=state,
        task_id=task,
        epoch=epoch,
        fault=fault,
    )
    assert Telemetry.model_validate_json(m.encode()) == m


@given(rid=ident, kind=st.sampled_from(CommandKind), epoch=st.integers(0, 10**6), p=coord, d=coord)
def test_command_roundtrip(
    rid: str, kind: CommandKind, epoch: int, p: tuple[int, int], d: tuple[int, int]
) -> None:
    m = Command(
        robot_id=rid, kind=kind, epoch=epoch, task=TaskSpec(task_id="t", pickup=p, dropoff=d), target=d
    )
    assert Command.model_validate_json(m.encode()) == m


def test_ack_roundtrip_and_extra_fields_rejected() -> None:
    a = Ack(cmd_id="c", robot_id="r1", epoch=3, result=AckResult.COMPLETED, task_id="t", ts=2.0)
    assert Ack.model_validate_json(a.encode()) == a
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Ack.model_validate_json(b'{"cmd_id":"c","robot_id":"r","epoch":1,"result":"accepted","ts":1,"x":1}')


def test_topics() -> None:
    assert topics.telemetry("r7") == "fleet/r7/telemetry"
    assert topics.robot_id_of("fleet/r7/ack") == "r7"
    assert topics.shared("ingest", topics.TELEMETRY_ALL) == "$share/ingest/fleet/+/telemetry"
