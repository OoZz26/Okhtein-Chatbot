"""The sales agent: runs the tool loop. The prompt and the reply cleaning live in their own classes."""

import asyncio
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.domain.agent.prompt_builder import PromptBuilder
from app.domain.agent.reply_validator import ReplyValidator
from app.domain.discovery import PROFILE_SLOT_NAMES
from app.domain.models import AgentContext, AgentReply, ChatMessage, ConversationStage, ToolCall
from app.domain.ports import LLMProvider, ProductRepository, StoreInfoSource
from app.domain.tools.base import ToolRegistry

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"

# OpenAI strict mode cannot express a free-form map, so every profile slot is a field.
# An empty string means "no update for this slot".
REPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "message": {"type": "string"},
        "product_handles": {"type": "array", "items": {"type": "string"}},
        "stage": {"type": "string", "enum": [stage.value for stage in ConversationStage]},
        "handoff_reason": {"type": "string"},
        "handoff_summary": {"type": "string"},
        "profile_updates": {
            "type": "object",
            "properties": {slot: {"type": "string"} for slot in PROFILE_SLOT_NAMES},
            "required": list(PROFILE_SLOT_NAMES),
            "additionalProperties": False,
        },
    },
    "required": [
        "message",
        "product_handles",
        "stage",
        "profile_updates",
        "handoff_reason",
        "handoff_summary",
    ],
    "additionalProperties": False,
}


def load_system_prompt(version: str = "v4") -> str:
    return (PROMPTS_DIR / f"system_{version}.md").read_text(encoding="utf-8")


class SalesAgent:
    def __init__(
        self,
        llm: LLMProvider,
        tools: ToolRegistry,
        products: ProductRepository,
        system_prompt: str,
        max_tool_rounds: int,
        *,
        store_info: StoreInfoSource | None = None,
        catalog_overview: str = "",
        prompt_builder: PromptBuilder | None = None,
        validator: ReplyValidator | None = None,
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._max_tool_rounds = max_tool_rounds
        self._prompt = prompt_builder or PromptBuilder(
            system_prompt, products, store_info=store_info, catalog_overview=catalog_overview
        )
        self._validator = validator or ReplyValidator(products)

    async def respond(
        self,
        user_text: str,
        history: Sequence[ChatMessage] = (),
        context: AgentContext | None = None,
    ) -> AgentReply:
        """`history` is the earlier conversation, oldest first. The agent never knows where it came from."""
        context = context or AgentContext()
        messages = [
            self._prompt.system_message(context),
            *history,
            ChatMessage("user", user_text),
            *self._prompt.rule_for_this_reply(context),
        ]
        for _ in range(self._max_tool_rounds):
            response = await self._llm.chat(messages, self._tools.specs(), REPLY_SCHEMA)
            if not response.tool_calls:
                return self._validator.validate(response.content)
            messages.append(ChatMessage("assistant", response.content, response.tool_calls))
            messages.extend(await self._run_tools(response.tool_calls, context))
        logger.warning("Tool loop hit the %d-round limit; asking for a final answer", self._max_tool_rounds)
        final = await self._llm.chat(messages, (), REPLY_SCHEMA)
        return self._validator.validate(final.content)

    async def _run_tools(self, calls: Sequence[ToolCall], context: AgentContext) -> list[ChatMessage]:
        """Run every tool call of one round at the same time (several searches cost one wait, not N)."""
        results = await asyncio.gather(*(self._tools.run(c.name, c.arguments) for c in calls))
        return [
            ChatMessage(
                "tool",
                json.dumps(self._mark_shown(result, context.shown_products), ensure_ascii=False),
                tool_call_id=call.id,
            )
            for call, result in zip(calls, results, strict=True)
        ]

    @staticmethod
    def _mark_shown(result: dict[str, Any], shown: Sequence[str]) -> dict[str, Any]:
        """Flag search results the customer has already seen, so the model can pick new ones."""
        items = result.get("results")
        if not shown or not isinstance(items, list):
            return result

        def seen(item: object) -> bool:
            return isinstance(item, dict) and item.get("handle") in shown

        marked = [{**item, "already_shown": True} if seen(item) else item for item in items]
        return {**result, "results": marked}
