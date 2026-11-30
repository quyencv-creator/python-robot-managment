from fleet.domain.geometry import Cell
from fleet.domain.grid import from_ascii
from fleet.domain.robot import RobotState
from fleet.messaging.schemas import Ack, AckResult, Command, CommandKind, TaskSpec, Telemetry
from fleet.sim.brain import RobotBrain, RobotParams

MAP = from_ascii(
    [
        "S.........",
        "..##..##..",
        "..##..##..",
        "....C.....",
    ]
)


def brain(**kw: object) -> RobotBrain:
    params = RobotParams(speed_cells_s=10, **kw)  # type: ignore[arg-type]
    return RobotBrain("r1", MAP, Cell(9, 3), battery=80, params=params)


def assign(epoch: int = 1, task_id: str = "t1") -> Command:
    return Command(
        robot_id="r1",
        kind=CommandKind.ASSIGN,
        epoch=epoch,
        task=TaskSpec(task_id=task_id, pickup=(5, 0), dropoff=(0, 0)),
    )


def run(b: RobotBrain, t0: float, seconds: float, dt: float = 0.1) -> list[object]:
    out: list[object] = []
    t = t0
    while t < t0 + seconds:
        out += b.step(t)
        t += dt
    return out


def test_assign_execute_complete() -> None:
    b = brain()
    b.step(0)
    [ack] = b.handle(assign(), 0)
    assert isinstance(ack, Ack) and ack.result is AckResult.ACCEPTED
    assert b.state is RobotState.BUSY and b.epoch == 1
    out = run(b, 0, 5)
    done = [m for m in out if isinstance(m, Ack)]
    assert len(done) == 1 and done[0].result is AckResult.COMPLETED and done[0].task_id == "t1"
    assert b.state is RobotState.IDLE and b.pos == Cell(0, 0) and b.task is None
    assert b.battery < 80


def test_duplicate_assign_is_idempotent_and_busy_rejects_other() -> None:
    b = brain()
    cmd = assign()
    b.handle(cmd, 0)
    [dup] = b.handle(cmd, 0.1)
    assert dup.result is AckResult.ACCEPTED and dup.reason == "duplicate"
    [other] = b.handle(assign(epoch=2, task_id="t2"), 0.2)
    assert other.result is AckResult.REJECTED and b.task is not None and b.task.task_id == "t1"


def test_stale_epoch_rejected_and_abort() -> None:
    b = brain()
    b.handle(assign(epoch=5), 0)
    [stale] = b.handle(Command(robot_id="r1", kind=CommandKind.ABORT, epoch=4), 0.1)
    assert stale.result is AckResult.REJECTED and stale.reason == "stale_epoch"
    [ok] = b.handle(Command(robot_id="r1", kind=CommandKind.ABORT, epoch=6), 0.2)
    assert ok.result is AckResult.ACCEPTED and ok.task_id == "t1"
    assert b.state is RobotState.IDLE and b.task is None and b.epoch == 6


def test_heartbeat_rate_and_seq() -> None:
    b = brain()
    tel = [m for m in run(b, 0, 5.05) if isinstance(m, Telemetry)]
    assert len(tel) == 6  # t=0,1,2,3,4,5
    assert [t.seq for t in tel] == sorted({t.seq for t in tel})


def test_low_battery_goes_charging_then_idle() -> None:
    b = brain(charge_per_s=50)
    b.battery = 19
    run(b, 0, 3)
    assert b.state is RobotState.IDLE and b.pos == Cell(4, 3) and b.battery >= 90


def test_fault_keeps_task_id_and_blocks_movement() -> None:
    b = brain()
    b.handle(assign(), 0)
    [tel] = b.inject_fault("motor", 0.1)
    assert isinstance(tel, Telemetry) and tel.state is RobotState.FAULTED and tel.task_id == "t1"
    pos = b.pos
    run(b, 0.2, 2)
    assert b.pos == pos
    [r] = b.handle(Command(robot_id="r1", kind=CommandKind.RETURN_TO_SERVICE, epoch=1), 3)
    assert r.result is AckResult.ACCEPTED and b.state is RobotState.IDLE and b.task is None


def test_stuck_robot_reports_busy_but_never_moves() -> None:
    b = brain()
    b.stuck = True
    b.handle(assign(), 0)
    pos = b.pos
    tel = [m for m in run(b, 0, 3) if isinstance(m, Telemetry)]
    assert b.pos == pos and all(t.state is RobotState.BUSY for t in tel)


def test_pause_resume_and_goto() -> None:
    b = brain()
    b.handle(Command(robot_id="r1", kind=CommandKind.PAUSE, epoch=0), 0)
    [r] = b.handle(assign(), 0)
    assert r.result is AckResult.REJECTED
    b.handle(Command(robot_id="r1", kind=CommandKind.RESUME, epoch=0), 0)
    [g] = b.handle(Command(robot_id="r1", kind=CommandKind.GOTO, epoch=0, target=(0, 3)), 0)
    assert g.result is AckResult.ACCEPTED
    run(b, 0, 3)
    assert b.pos == Cell(0, 3)
    [bad] = b.handle(Command(robot_id="r1", kind=CommandKind.GOTO, epoch=0, target=(2, 1)), 4)
    assert bad.result is AckResult.REJECTED  # shelf cell


def test_adaptive_heartbeat_idle_slow_busy_fast() -> None:
    b = brain(idle_heartbeat_s=5)
    tel = [m for m in run(b, 0, 10.05) if isinstance(m, Telemetry)]
    assert [round(t.ts) for t in tel] == [0, 5, 10] and all(t.hb == 5 for t in tel)
    b.handle(assign(), 10.1)
    tel = [m for m in run(b, 10.1, 1.05) if isinstance(m, Telemetry)]
    assert tel and tel[0].ts < 10.3 and tel[0].hb == 1.0
