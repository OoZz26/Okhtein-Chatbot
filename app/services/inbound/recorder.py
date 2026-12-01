"""Saving a message to the history without ever blocking the reply."""

import logging

from app.core.privacy import mask_chat_id
from app.domain.models import ChatMessage
from app.domain.ports import ConversationMemory

logger = logging.getLogger(__name__)


class SafeRecorder:
    """History is a nice-to-have for this turn: a storage failure must never stop the reply."""

    def __init__(self, memory: ConversationMemory) -> None:
        self._memory = memory

    async def record(self, chat_id: str, message: ChatMessage, display_name: str = "") -> None:
        try:
            await self._memory.record(chat_id, message, display_name)
        except Exception:  # any storage error (Redis, Postgres) is survivable here
            logger.exception("Could not save a %s message of %s", message.role, mask_chat_id(chat_id))
