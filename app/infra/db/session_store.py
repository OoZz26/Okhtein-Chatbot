"""ConversationSessionStore adapter: one row per visit in `conversation_sessions`."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Select, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.conversation_session import ConversationSession
from app.domain.discovery import SessionState
from app.infra.db.models import ConversationSessionRow
from app.infra.session_state_codec import decode, encode

_IS_OPEN = ConversationSessionRow.ended_at.is_(None)


def _to_domain(row: ConversationSessionRow) -> ConversationSession:
    return ConversationSession(row.id, row.chat_id, row.started_at, row.last_message_at, row.message_count)


class PostgresConversationSessionStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def open_session(self, chat_id: str) -> ConversationSession | None:
        query = select(ConversationSessionRow).where(ConversationSessionRow.chat_id == chat_id, _IS_OPEN)
        async with self._session_factory() as session:
            row = (await session.execute(query)).scalar_one_or_none()
        return None if row is None else _to_domain(row)

    async def start(self, chat_id: str, at: datetime) -> ConversationSession:
        """Open a session, or return the one a concurrent request just opened (the partial unique index
        allows one open session per chat, so two racing webhooks still share one session)."""
        statement = (
            insert(ConversationSessionRow)
            .values(id=str(uuid.uuid4()), chat_id=chat_id, started_at=at, last_message_at=at, message_count=0)
            .on_conflict_do_nothing(index_elements=["chat_id"], index_where=text("ended_at IS NULL"))
        )
        query = select(ConversationSessionRow).where(ConversationSessionRow.chat_id == chat_id, _IS_OPEN)
        async with self._session_factory.begin() as session:
            await session.execute(statement)
            row = (await session.execute(query)).scalar_one()
            return _to_domain(row)

    async def end(self, session_id: str) -> None:
        """Close at the last message: the visit ended when it went quiet, not when we noticed."""
        statement = (
            update(ConversationSessionRow)
            .where(ConversationSessionRow.id == session_id, _IS_OPEN)
            .values(ended_at=ConversationSessionRow.last_message_at)
        )
        async with self._session_factory.begin() as session:
            await session.execute(statement)

    async def load_state(self, session_id: str) -> SessionState | None:
        query = select(ConversationSessionRow.state).where(ConversationSessionRow.id == session_id)
        async with self._session_factory() as session:
            data = (await session.execute(query)).scalar_one_or_none()
        return None if data is None else decode(data)

    async def save_state(self, session_id: str, state: SessionState) -> None:
        statement = (
            update(ConversationSessionRow)
            .where(ConversationSessionRow.id == session_id)
            .values(state=encode(state))
        )
        async with self._session_factory.begin() as session:
            await session.execute(statement)

    async def idle_open_sessions(
        self, last_message_before: datetime, limit: int
    ) -> list[ConversationSession]:
        query = (
            select(ConversationSessionRow)
            .where(_IS_OPEN, ConversationSessionRow.last_message_at < last_message_before)
            .order_by(ConversationSessionRow.last_message_at)
            .limit(limit)
        )
        return await self._sessions(query)

    async def unsummarized_closed(self, limit: int, chat_id: str | None = None) -> list[ConversationSession]:
        query = (
            select(ConversationSessionRow)
            .where(
                ConversationSessionRow.ended_at.is_not(None), ConversationSessionRow.summarized_at.is_(None)
            )
            .order_by(ConversationSessionRow.ended_at.desc())
            .limit(limit)
        )
        if chat_id is not None:
            query = query.where(ConversationSessionRow.chat_id == chat_id)
        return await self._sessions(query)

    async def save_summary(self, session_id: str, summary: str | None, at: datetime) -> bool:
        """Only the first writer wins (`summarized_at IS NULL`), so a summary is written exactly once."""
        statement = (
            update(ConversationSessionRow)
            .where(ConversationSessionRow.id == session_id, ConversationSessionRow.summarized_at.is_(None))
            .values(summary=summary, summarized_at=at)
            .returning(ConversationSessionRow.id)
        )
        async with self._session_factory.begin() as session:
            return (await session.execute(statement)).first() is not None

    async def recent_summaries(self, chat_id: str, limit: int) -> list[str]:
        query = (
            select(ConversationSessionRow.summary)
            .where(ConversationSessionRow.chat_id == chat_id, ConversationSessionRow.summary.is_not(None))
            .order_by(ConversationSessionRow.started_at.desc())
            .limit(limit)
        )
        async with self._session_factory() as session:
            newest_first = (await session.execute(query)).scalars().all()
        return [summary for summary in reversed(newest_first) if summary]

    async def _sessions(self, query: Select[Any]) -> list[ConversationSession]:
        async with self._session_factory() as session:
            rows = (await session.execute(query)).scalars().all()
        return [_to_domain(row) for row in rows]
