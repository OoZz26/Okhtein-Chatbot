"""The discovery state of the current session: Postgres is the truth, Redis a cache in front of it.

Implements the `SessionStore` port, so the chat service doesn't know sessions or caches exist.
"""

from app.domain.discovery import SessionState
from app.domain.ports import ConversationSessionStore, SessionStateCache
from app.services.session_service import SessionService


class DiscoveryStateService:
    def __init__(
        self, sessions: SessionService, cache: SessionStateCache, store: ConversationSessionStore
    ) -> None:
        self._sessions = sessions
        self._cache = cache
        self._store = store

    async def load(self, chat_id: str) -> SessionState:
        """Cache-aside: Redis first; on a miss, the session row (never a blank state mid-visit)."""
        session = await self._sessions.current(chat_id)
        if session.is_new:
            await self._cache.clear(chat_id)  # the cached state belongs to the visit that just ended
            return SessionState()
        cached = await self._cache.get(chat_id)
        if cached is not None:
            return cached
        stored = await self._store.load_state(session.id) or SessionState()
        await self._cache.put(chat_id, stored)
        return stored

    async def save(self, chat_id: str, state: SessionState) -> None:
        """Write-through: Postgres first, then the cache."""
        session = await self._sessions.current(chat_id)
        await self._store.save_state(session.id, state)
        await self._cache.put(chat_id, state)
