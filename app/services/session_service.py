"""Use case: which conversation session does a chat's next message belong to?

Lazy expiry: nothing runs at the 24-hour mark. The next time the chat is touched, an idle session is
closed (at its last message) and a new one is opened.
"""

from collections.abc import Callable
from datetime import datetime, timedelta

from app.core.clock import utc_now
from app.domain.conversation_session import ConversationSession
from app.domain.ports import ConversationSessionStore


class SessionService:
    def __init__(
        self,
        store: ConversationSessionStore,
        idle_seconds: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._idle_limit = timedelta(seconds=idle_seconds)
        self._clock = clock

    async def current(self, chat_id: str) -> ConversationSession:
        now = self._clock()
        session = await self._store.open_session(chat_id)
        if session is not None and not session.has_expired(now, self._idle_limit):
            return session
        if session is not None:
            await self._store.end(session.id)
        return await self._store.start(chat_id, now)
