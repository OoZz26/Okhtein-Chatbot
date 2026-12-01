"""Use case: write the one summary a closed session gets.

Built from the session's own messages (customer, assistant and team members). Settled exactly once:
too-short sessions are settled without a summary, and a failing summariser leaves the session
unsettled so a later sweep retries it. It never raises: a summary must never block anyone.
"""

import logging
from collections.abc import Callable
from datetime import datetime

from app.core.clock import utc_now
from app.core.privacy import mask_chat_id
from app.domain.conversation_session import ConversationSession
from app.domain.long_term_profile import bound
from app.domain.ports import (
    ConversationSessionStore,
    ConversationStore,
    LongTermProfileStore,
    ProfileSummarizer,
)

logger = logging.getLogger(__name__)

MIN_MESSAGES_TO_SUMMARIZE = 2  # a single "hi" says nothing about taste
MAX_MESSAGES_TO_SUMMARIZE = 60  # the newest ones: the end of a visit shows the taste most clearly


class SessionSummaryService:
    def __init__(
        self,
        sessions: ConversationSessionStore,
        conversations: ConversationStore,
        profiles: LongTermProfileStore,
        summarizer: ProfileSummarizer,
        summary_max_chars: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._conversations = conversations
        self._profiles = profiles
        self._summarizer = summarizer
        self._summary_max_chars = summary_max_chars
        self._clock = clock

    async def summarize(self, session: ConversationSession) -> bool:
        """True when the session is settled (summarised or too short), False when it must be retried."""
        try:
            if session.message_count < MIN_MESSAGES_TO_SUMMARIZE:
                await self._sessions.save_summary(session.id, None, self._clock())
                return True
            messages = await self._conversations.session_messages(session.id, MAX_MESSAGES_TO_SUMMARIZE)
            known = (await self._profiles.get(session.chat_id)).slots
            text = bound(await self._summarizer.summarize(messages, known), self._summary_max_chars)
            await self._sessions.save_summary(session.id, text or None, self._clock())
            return True
        except Exception as exc:  # LLMError or a database hiccup: stay unsummarised, retry on a later sweep
            logger.warning("Could not summarise a session of %s: %s", mask_chat_id(session.chat_id), exc)
            return False
