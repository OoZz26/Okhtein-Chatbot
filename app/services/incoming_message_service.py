"""Use case: a WhatsApp message arrived. Filter it, dedupe it, then let the right handler deal with it."""

import logging
from collections.abc import Sequence

from app.core.privacy import mask_chat_id
from app.domain.errors import OkhteinError
from app.domain.models import IncomingMessage
from app.domain.ports import IdempotencyStore
from app.services.inbound.filters import InboundFilter
from app.services.inbound.handlers import HandlerSelector
from app.services.messages import TEXT_ONLY_REPLY

logger = logging.getLogger(__name__)

__all__ = ["TEXT_ONLY_REPLY", "IncomingMessageService"]  # the reply text moved to app.services.messages


class IncomingMessageService:
    def __init__(
        self,
        filters: Sequence[InboundFilter],
        idempotency: IdempotencyStore,
        handlers: HandlerSelector,
    ) -> None:
        self._filters = filters
        self._idempotency = idempotency
        self._handlers = handlers

    async def handle(self, message: IncomingMessage) -> None:
        """Never raises for expected failures: it runs in the background, nobody could catch them."""
        reason = self._ignore_reason(message)
        if reason:
            logger.info("Ignored a message (%s)", reason)
            return
        if not await self._idempotency.claim(message.message_id):
            logger.info("Ignored a duplicate delivery of a message")
            return
        try:
            await self._handlers.pick(message).handle(message)
        except OkhteinError:
            logger.exception("Could not handle the message from %s", mask_chat_id(message.chat_id))

    def _ignore_reason(self, message: IncomingMessage) -> str | None:
        for inbound_filter in self._filters:
            reason = inbound_filter.reason(message)
            if reason:
                return reason
        return None
