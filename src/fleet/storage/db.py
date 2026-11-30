"""Engine factory."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def make_engine(dsn: str, pool_size: int = 10) -> AsyncEngine:
    return create_async_engine(dsn, pool_size=pool_size, max_overflow=5, pool_pre_ping=True)
