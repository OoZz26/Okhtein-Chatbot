"""Async SQLAlchemy engine and session factory for Postgres."""

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine


def create_engine(host: str, port: int, user: str, password: str, database: str) -> AsyncEngine:
    url = URL.create("postgresql+asyncpg", user, password, host, port, database)  # quotes odd characters
    return create_async_engine(url)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
