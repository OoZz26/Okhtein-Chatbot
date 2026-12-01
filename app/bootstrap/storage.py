"""Storage wiring: the shared Redis client, Postgres engine and session factory, and their lifecycle hooks."""

from functools import lru_cache

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.infra.db.migrator import upgrade_to_head
from app.infra.db.pgvector_index import ensure_vector_support
from app.infra.db.session import create_engine, create_session_factory


@lru_cache
def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


@lru_cache
def _engine() -> AsyncEngine:
    s = get_settings()
    return create_engine(
        s.postgres_host, s.postgres_port, s.postgres_user, s.postgres_password, s.postgres_db
    )


@lru_cache
def _session_factory() -> async_sessionmaker[AsyncSession]:
    """ONE session factory for the whole app."""
    return create_session_factory(_engine())


async def init_storage() -> None:
    """Startup hook: migrate Postgres to the latest schema, then the pgvector table when available."""
    await upgrade_to_head(_engine())
    await ensure_vector_support(_engine())


async def close_storage() -> None:
    """Shutdown hook: release database and Redis connections."""
    await _engine().dispose()
    await _redis().aclose()
