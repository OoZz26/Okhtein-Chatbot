"""Alembic environment (async template). The URL comes from the caller or from Settings, never alembic.ini."""

import asyncio

from alembic import context
from sqlalchemy import URL, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.infra.db.models import Base

config = context.config
target_metadata = Base.metadata


def _url() -> URL:
    given = config.attributes.get("url")  # set by app.infra.db.migrator at startup
    if isinstance(given, URL):
        return given
    s = get_settings()
    return URL.create(
        "postgresql+asyncpg",
        s.postgres_user,
        s.postgres_password,
        s.postgres_host,
        s.postgres_port,
        s.postgres_db,
    )


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_url(), poolclass=pool.NullPool)  # one-off run: no pool
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
