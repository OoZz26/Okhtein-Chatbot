"""Trusts nothing the model says: turns its raw JSON into a safe, structured AgentReply."""

import json
import logging
import re

from app.domain.errors import LLMError
from app.domain.models import AgentReply, ConversationStage
from app.domain.ports import ProductRepository
from app.domain.reply_style import humanize_punctuation, remove_arabic_words

logger = logging.getLogger(__name__)

_URL_PATTERN = re.compile(r"https?://\S+")


class ReplyValidator:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    def validate(self, raw: str) -> AgentReply:
        """Drop unknown handles and every URL; clean the text; ignore malformed optional fields."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model did not return valid JSON: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("message"), str):
            raise LLMError("Model reply is missing a text `message`")
        return AgentReply(
            message=humanize_punctuation(remove_arabic_words(self._strip_urls(data["message"]))),
            product_handles=self._known_handles(data.get("product_handles")),
            stage=self._parse_stage(data.get("stage")),
            profile_updates=self._parse_profile_updates(data.get("profile_updates")),
            handoff_reason=str(data.get("handoff_reason") or "").strip(),
            handoff_summary=str(data.get("handoff_summary") or "").strip(),
        )

    def _known_handles(self, handles: object) -> list[str]:
        known: list[str] = []
        for handle in handles if isinstance(handles, list) else []:
            if not isinstance(handle, str) or self._products.get(handle) is None:
                logger.warning("Dropped unknown product handle from model reply: %r", handle)
            elif handle not in known:
                known.append(handle)
        return known

    @staticmethod
    def _parse_stage(raw: object) -> ConversationStage | None:
        try:
            return ConversationStage(str(raw))
        except ValueError:
            return None

    @staticmethod
    def _parse_profile_updates(raw: object) -> dict[str, str]:
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v.strip()}

    @staticmethod
    def _strip_urls(message: str) -> str:
        if _URL_PATTERN.search(message):
            logger.warning("Removed URL(s) written by the model; links are built from handles")
        return _URL_PATTERN.sub("", message).strip()
