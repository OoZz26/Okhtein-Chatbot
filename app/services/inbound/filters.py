"""Ignore rules, one small class each. The first filter that gives a reason wins."""

from typing import Protocol

from app.domain.models import IncomingMessage


class InboundFilter(Protocol):
    def reason(self, message: IncomingMessage) -> str | None:
        """Why the message must be ignored, or None to let it through."""
        ...


class GroupFilter:
    def reason(self, message: IncomingMessage) -> str | None:
        return "group or channel" if message.is_group else None


class StatusFilter:
    def reason(self, message: IncomingMessage) -> str | None:
        return "status broadcast" if message.is_status else None


class OwnApiMessageFilter:
    """Messages the bot itself sent through the API come back as webhooks: staff phone messages do not."""

    def reason(self, message: IncomingMessage) -> str | None:
        return "our own message" if message.from_me and not message.from_phone else None


class AllowlistFilter:
    """While testing, only the listed numbers get answered. An empty list lets everyone in."""

    def __init__(self, allowed_numbers: frozenset[str]) -> None:
        self._allowed_numbers = allowed_numbers

    def reason(self, message: IncomingMessage) -> str | None:
        if self._allowed_numbers and message.chat_id.split("@")[0] not in self._allowed_numbers:
            return "sender not in the allowed list"
        return None
