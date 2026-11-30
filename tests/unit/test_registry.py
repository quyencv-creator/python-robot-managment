from fleet.domain.robot import Liveness, RobotState
from fleet.fleet_state.registry import Registry, Thresholds
from fleet.messaging.schemas import EventKind, Status, Telemetry


def tel(
    seq: int,
    *,
    rid: str = "r1",
    sess: str = "s1",
    x: int = 0,
    state: RobotState = RobotState.IDLE,
    task: str | None = None,
    fault: str | None = None,
) -> Telemetry:
    return Telemetry(
        robot_id=rid, session_id=sess, seq=seq, ts=0, x=x, y=0, battery=50, state=state, task_id=task, fault=fault
    )


def kinds(evs: list) -> list[EventKind]:  # type: ignore[type-arg]
    return [e.kind for e in evs]


def test_first_seen_and_dedupe_reorder() -> None:
    reg = Registry()
    assert kinds(reg.apply(tel(5), 0)) == [EventKind.ONLINE]
    assert reg.apply(tel(5, x=9), 0.1) == []  # duplicate
    assert reg.apply(tel(3, x=9), 0.2) == []  # reordered
    assert reg.robots["r1"].x == 0 and reg.dropped_stale == 2
    reg.apply(tel(6, x=1), 0.3)
    assert reg.robots["r1"].x == 1


def test_new_session_resets_seq() -> None:
    reg = Registry()
    reg.apply(tel(100), 0)
    evs = reg.apply(tel(1, sess="s2"), 1)
    assert kinds(evs) == [EventKind.ONLINE] and evs[0].info == "new_session"
    assert reg.robots["r1"].seq == 1


def test_suspect_then_offline_timing() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    reg.apply(tel(1), 100)
    assert reg.check(102.9) == []
    assert kinds(reg.check(103.0)) == [EventKind.SUSPECT]
    assert reg.check(109.9) == []
    assert kinds(reg.check(110.0)) == [EventKind.OFFLINE]
    assert reg.check(200) == []  # reported once
    evs = reg.apply(tel(2), 201)
    assert kinds(evs) == [EventKind.ONLINE] and evs[0].info == "recovered_from_OFFLINE"


def test_regular_heartbeats_never_suspect() -> None:
    reg = Registry()
    for i in range(100):
        reg.apply(tel(i + 1), float(i))
        assert reg.check(float(i) + 0.5) == []
    assert reg.robots["r1"].liveness is Liveness.ONLINE


def test_heartbeat_gap_under_threshold_with_jitter() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    reg.apply(tel(1), 0)
    reg.apply(tel(2), 2.9)  # one lost packet + jitter
    assert reg.check(5.5) == []


def test_last_will_only_for_current_session() -> None:
    reg = Registry()
    reg.apply(tel(1, sess="new"), 0)
    assert reg.apply_status(Status(robot_id="r1", online=False, session_id="old"), 1) == []
    evs = reg.apply_status(Status(robot_id="r1", online=False, session_id="new"), 1)
    assert kinds(evs) == [EventKind.OFFLINE] and evs[0].info == "last_will"
    assert reg.check(50) == []  # not reported twice by the timer


def test_fault_event_once_with_task() -> None:
    reg = Registry()
    reg.apply(tel(1, state=RobotState.BUSY, task="t1"), 0)
    evs = reg.apply(tel(2, state=RobotState.FAULTED, task="t1", fault="motor"), 1)
    assert kinds(evs) == [EventKind.FAULTED] and evs[0].task_id == "t1"
    assert reg.apply(tel(3, state=RobotState.FAULTED, task="t1", fault="motor"), 2) == []


def test_stuck_detection() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    reg.apply(tel(1, state=RobotState.BUSY, task="t1", x=1), 0)
    for i in range(2, 40):
        reg.apply(tel(i, state=RobotState.BUSY, task="t1", x=1), float(i))
        evs = reg.check(float(i))
        if i <= 30:
            assert evs == []
        elif i == 31:
            assert kinds(evs) == [EventKind.STUCK] and evs[0].task_id == "t1"
        else:
            assert evs == []
    reg.apply(tel(50, state=RobotState.BUSY, task="t1", x=2), 40)
    assert reg.robots["r1"].stuck is False


def test_heap_stays_bounded_by_live_deadlines() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    for t in range(1000):
        for k in range(10):
            reg.apply(tel(t + 1, rid=f"r{k}"), float(t))
        reg.check(float(t))
    assert len(reg._heap) <= 10 * 4  # ~suspect_after/interval entries per robot


def test_service_survives_event_queue_overflow() -> None:
    import asyncio

    from fleet.config import Settings
    from fleet.fleet_state.service import FleetStateService
    from fleet.observability import metrics as m

    async def go() -> None:
        svc = FleetStateService(Settings())
        svc.events_out = asyncio.Queue(maxsize=2)
        before = m.ROBOT_EVENTS_DROPPED._value.get()
        for i in range(5):
            svc.on_message(f"fleet/r{i}/telemetry", tel(1, rid=f"r{i}").encode(), 0.0)
        assert svc.events_out.qsize() == 2
        assert m.ROBOT_EVENTS_DROPPED._value.get() - before == 3

    asyncio.run(go())


def test_degraded_mode_hysteresis() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    for i in range(20):
        reg.apply(tel(1, rid=f"r{i}"), 0)
    # robots r12..r19 keep talking; r0..r11 go silent (60%)
    for t in range(1, 6):
        for i in range(12, 20):
            reg.apply(tel(t + 1, rid=f"r{i}"), float(t))
    evs = reg.check(5.0)
    assert [e.kind for e in evs].count(EventKind.SUSPECT) == 12
    assert evs[-1].kind is EventKind.DEGRADED and evs[-1].robot_id is None and reg.degraded
    assert EventKind.DEGRADED not in kinds(reg.check(5.5))  # once
    for i in range(0, 9):  # 9 of 12 come back → 3/20 = 15% silent < 20% → recovered
        reg.apply(tel(100, rid=f"r{i}"), 6.0)
    assert EventKind.RECOVERED in kinds(reg.check(6.0)) and not reg.degraded


def test_degraded_not_triggered_for_tiny_fleet_or_minority() -> None:
    reg = Registry()
    for i in range(5):
        reg.apply(tel(1, rid=f"r{i}"), 0)
    assert EventKind.DEGRADED not in kinds(reg.check(4))  # 100% silent but only 5 robots
    reg2 = Registry()
    for i in range(20):
        reg2.apply(tel(1, rid=f"r{i}"), 0)
    for i in range(12):
        reg2.apply(tel(2, rid=f"r{i}"), 3.5)
    assert EventKind.DEGRADED not in kinds(reg2.check(4))  # 8/20 = 40% silent


def test_adaptive_heartbeat_scales_thresholds() -> None:
    reg = Registry(Thresholds(3, 10, 30))
    idle = Telemetry(robot_id="r1", session_id="s", seq=1, ts=0, x=0, y=0, battery=50, state=RobotState.IDLE, hb=5)
    reg.apply(idle, 0)
    assert reg.check(14.9) == []  # 3x5 s
    assert kinds(reg.check(15.1)) == [EventKind.SUSPECT]
    assert reg.check(29.9) == []
    assert kinds(reg.check(30.1)) == [EventKind.OFFLINE]  # 6x5 s
    busy = idle.model_copy(update={"seq": 2, "hb": 1.0, "state": RobotState.BUSY, "task_id": "t"})
    reg.apply(busy, 31)
    assert kinds(reg.check(34.1)) == [EventKind.SUSPECT]  # back to the fast defaults once it has work
