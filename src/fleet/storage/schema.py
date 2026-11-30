"""Postgres schema (ARCHITECTURE §8). SQLAlchemy Core tables — explicit SQL, no ORM magic.

Hard invariants live in the database, not in Python:
* one ACTIVE assignment per task and one per robot (partial unique indexes) → no double assignment (PS-02/PS-03);
* robot ``epoch`` only increases (updated with ``epoch = epoch + 1 ... RETURNING``).
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

TASK_STATUSES = "('PENDING','ASSIGNED','IN_PROGRESS','COMPLETED','FAILED','CANCELLED')"

robots = Table(
    "robots",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("model", String(32), nullable=False, server_default="amr-v1"),
    Column("home_zone", String(32)),
    Column("epoch", BigInteger, nullable=False, server_default="0"),
    Column("maintenance", Boolean, nullable=False, server_default=text("false")),
    Column("paused", Boolean, nullable=False, server_default=text("false")),
    Column("registered_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("decommissioned", Boolean, nullable=False, server_default=text("false")),
)

tasks = Table(
    "tasks",
    metadata,
    Column("id", String(40), primary_key=True),
    Column("kind", String(16), nullable=False, server_default="move"),
    Column("pickup_x", Integer, nullable=False),
    Column("pickup_y", Integer, nullable=False),
    Column("dropoff_x", Integer, nullable=False),
    Column("dropoff_y", Integer, nullable=False),
    Column("priority", Integer, nullable=False, server_default="0"),
    Column("status", String(16), nullable=False, server_default="PENDING"),
    Column("attempt", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="3"),
    Column("robot_id", String(32)),
    Column("last_error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("assigned_at", DateTime(timezone=True)),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    CheckConstraint(f"status in {TASK_STATUSES}", name="ck_tasks_status"),
    CheckConstraint("attempt >= 0 and attempt <= max_attempts", name="ck_tasks_attempt"),
)
Index("ix_tasks_queue", tasks.c.priority.desc(), tasks.c.created_at, postgresql_where=tasks.c.status == "PENDING")
Index("ix_tasks_status", tasks.c.status)

assignments = Table(
    "assignments",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("task_id", String(40), ForeignKey("tasks.id"), nullable=False),
    Column("robot_id", String(32), ForeignKey("robots.id"), nullable=False),
    Column("epoch", BigInteger, nullable=False),
    Column("cmd_id", String(40), nullable=False, unique=True),
    Column("active", Boolean, nullable=False, server_default=text("true")),
    Column("assigned_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("acked_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("ended_reason", String(32)),
)
Index("ux_assign_task_active", assignments.c.task_id, unique=True, postgresql_where=assignments.c.active)
Index("ux_assign_robot_active", assignments.c.robot_id, unique=True, postgresql_where=assignments.c.active)
Index("ix_assign_expiry", assignments.c.expires_at, postgresql_where=assignments.c.active)

robot_snapshots = Table(
    "robot_snapshots",
    metadata,
    Column("robot_id", String(32), nullable=False),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("x", Integer, nullable=False),
    Column("y", Integer, nullable=False),
    Column("battery", Float, nullable=False),
    Column("state", String(16), nullable=False),
    Column("liveness", String(16), nullable=False),
    PrimaryKeyConstraint("robot_id", "ts"),
)
Index("ix_snapshots_ts", robot_snapshots.c.ts)

events = Table(
    "events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("kind", String(32), nullable=False),
    Column("robot_id", String(32)),
    Column("task_id", String(40)),
    Column("actor", String(32), nullable=False, server_default="system"),
    Column("payload", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
)
Index("ix_events_robot_ts", events.c.robot_id, events.c.ts)
Index("ix_events_ts", events.c.ts)

operator_commands = Table(
    "operator_commands",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("robot_id", String(32), ForeignKey("robots.id"), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("args", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", String(16), nullable=False, server_default="PENDING"),
    Column("reason", Text),
    Column("cmd_id", String(40)),
    Column("created_by", String(64), nullable=False, server_default="operator"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("applied_at", DateTime(timezone=True)),
)
Index("ix_opcmd_pending", operator_commands.c.created_at, postgresql_where=operator_commands.c.status == "PENDING")
