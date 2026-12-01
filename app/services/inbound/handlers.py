"""One handler per kind of incoming message, plus the single place that picks between them."""

import logging
from typing import Protocol

from app.core.privacy import mask_chat_id
from app.domain.errors import MessagingError
from app.domain.models import ChatMessage, IncomingMessage
from app.domain.ports import MessagingGateway
from app.services.debouncer import Debouncer
from app.services.handoff_service import HandoffService
from app.services.inbound.recorder import SafeRecorder
from app.services.messages import TEXT_ONLY_REPLY

logger = logging.getLogger(__name__)


class InboundHandler(Protocol):
    async def handle(self, message: IncomingMessage) -> None: ...


async def _mark_seen(gateway: MessagingGateway, chat_id: str) -> None:
    """Blue ticks are cosmetic: if WAHA fails here, the message must still be answered."""
    try:
        await gateway.mark_seen(chat_id)
    except MessagingError as exc:
        logger.warning("Could not mark the chat of %s as seen: %s", mask_chat_id(chat_id), exc)


class StaffMessageHandler:
    """A person is answering from the store phone: keep their words, then step back."""

    def __init__(self, recorder: SafeRecorder, handoffs: HandoffService) -> None:
        self._recorder = recorder
        self._handoffs = handoffs

    async def handle(self, message: IncomingMessage) -> None:
        if message.text.strip():
            await self._recorder.record(message.chat_id, ChatMessage("staff", message.text))
        await self._handoffs.staff_took_over(message.chat_id)


class MediaMessageHandler:
    """Photos, voice notes and the like: note them, and say we only read text (unless staff own the chat)."""

    def __init__(
        self,
        gateway: MessagingGateway,
        recorder: SafeRecorder,
        handoffs: HandoffService,
    ) -> None:
        self._gateway = gateway
        self._recorder = recorder
        self._handoffs = handoffs

    async def handle(self, message: IncomingMessage) -> None:
        await _mark_seen(self._gateway, message.chat_id)
        if message.has_media:
            placeholder = f"[customer sent a {message.media_kind or 'file'}]"
            await self._recorder.record(
                message.chat_id, ChatMessage("user", placeholder), message.sender_name
            )
        if not await self._handoffs.is_handed_off(message.chat_id):
            await self._gateway.send_text(message.chat_id, TEXT_ONLY_REPLY)
            await self._recorder.record(message.chat_id, ChatMessage("assistant", TEXT_ONLY_REPLY))


class TextMessageHandler:
    """A normal customer message: blue ticks now, the answer after the debounce window."""

    def __init__(self, gateway: MessagingGateway, debouncer: Debouncer) -> None:
        self._gateway = gateway
        self._debouncer = debouncer

    async def handle(self, message: IncomingMessage) -> None:
        await _mark_seen(self._gateway, message.chat_id)
        await self._debouncer.submit(message.chat_id, message.text, message.sender_name)


class HandlerSelector:
    """The one place that decides which kind of message this is."""

    def __init__(self, staff: InboundHandler, media: InboundHandler, text: InboundHandler) -> None:
        self._staff = staff
        self._media = media
        self._text = text

    def pick(self, message: IncomingMessage) -> InboundHandler:
        if message.from_me:
            return self._staff
        if message.has_media or not message.text.strip():
            return self._media
        return self._text
