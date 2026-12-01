"""Runs the Alembic migrations at startup. Alembic is synchronous, so it runs in a worker thread."""

import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"
BASELINE = "0001"


def _config(engine: AsyncEngine) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["url"] = engine.url  # a URL object keeps the password out of any string
    return config


def _is_pre_alembic(connection: Connection) -> bool:
    """Tables exist but Alembic has never run: a database from before migrations."""
    tables = set(inspect(connection).get_table_names())
    return "customers" in tables and "alembic_version" not in tables


async def upgrade_to_head(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        pre_alembic = await connection.run_sync(_is_pre_alembic)
    config = _config(engine)
    if pre_alembic:
        logger.info("Existing database without migration history: marking it as the baseline")
        await asyncio.to_thread(command.stamp, config, BASELINE)
    await asyncio.to_thread(command.upgrade, config, "head")
