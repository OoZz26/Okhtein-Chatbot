"""Facade over the two-tier memory: Postgres is the source of truth, Redis is a fast cache.

Every message belongs to the chat's current conversation session (see SessionService)."""

from collections.abc import Callable
from datetime import datetime

from app.core.clock import utc_now
from app.domain.conversation_session import ConversationSession
from app.domain.models import ChatMessage
from app.domain.ports import ConversationStore, ShortTermMemory
from app.services.session_service import SessionService


class MemoryService:
    def __init__(
        self,
        short_term: ShortTermMemory,
        store: ConversationStore,
        sessions: SessionService,
        history_limit: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._short_term = short_term
        self._store = store
        self._sessions = sessions
        self._history_limit = history_limit
        self._clock = clock

    async def current_session(self, chat_id: str) -> ConversationSession:
        return await self._sessions.current(chat_id)

    async def record(self, chat_id: str, message: ChatMessage, display_name: str = "") -> None:
        """Write-through: Postgres first (never lose a message), then the Redis cache."""
        session = await self._sessions.current(chat_id)
        if session.is_new:
            await self._short_term.clear(chat_id)  # don't append to the cached history of the last visit
        now = self._clock()
        await self._store.upsert_customer(chat_id, display_name, now)
        await self._store.save_message(chat_id, message, now, session.id)
        await self._short_term.append(chat_id, message)

    async def context(self, chat_id: str) -> list[ChatMessage]:
        """Cache-aside: Redis first; on a miss, rebuild from this session's rows in Postgres."""
        session = await self._sessions.current(chat_id)
        if session.is_new:
            await self._short_term.clear(chat_id)
            return []
        recent = await self._short_term.recent(chat_id, self._history_limit)
        if recent:
            return recent
        reloaded = await self._store.session_messages(session.id, self._history_limit)
        for message in reloaded:
            await self._short_term.append(chat_id, message)
        return reloaded
