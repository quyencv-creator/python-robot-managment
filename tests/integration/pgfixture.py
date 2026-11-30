"""Per-test private Postgres schema so integration tests never see each other's rows."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from fleet.storage.db import make_engine
from fleet.storage.repo import Repo
from fleet.storage.schema import metadata

DSN = "postgresql+asyncpg://fleet:fleet@127.0.0.1:15432/fleet"


@asynccontextmanager
async def private_repo(robot_ids: list[str] | None = None) -> AsyncIterator[Repo]:
    schema = f"t_{uuid.uuid4().hex[:8]}"
    admin = make_engine(DSN)
    async with admin.begin() as c:
        await c.execute(sa.text(f"create schema {schema}"))
    # schema_translate_map covers SQLAlchemy Core; search_path covers raw SQL (e.g. the KPI query)
    eng = create_async_engine(DSN, connect_args={"server_settings": {"search_path": schema}}).execution_options(
        schema_translate_map={None: schema}
    )
    async with eng.begin() as c:
        await c.run_sync(metadata.create_all)
    repo = Repo(eng)
    if robot_ids:
        await repo.ensure_robots(robot_ids)
    try:
        yield repo
    finally:
        await eng.dispose()
        async with admin.begin() as c:
            await c.execute(sa.text(f"drop schema {schema} cascade"))
        await admin.dispose()
