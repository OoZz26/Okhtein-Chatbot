"""Use case: turn a customer message into a reply with real product links, remembering the chat.

Reads top to bottom: context → agent → policy → record → maybe hand off. Reading the context and writing
the results live in `TurnContextBuilder` and `TurnRecorder` (app/services/turn.py)."""

import logging
import time
from dataclasses import dataclass

from app.core.privacy import mask_chat_id
from app.domain.agent.sales_agent import SalesAgent
from app.domain.discovery import DiscoveryPolicy
from app.domain.errors import LLMError
from app.domain.models import AgentContext, AgentReply, ConversationStage
from app.domain.product_links import product_url
from app.services.handoff_service import HandoffService
from app.services.messages import HOLDING_MESSAGE
from app.services.turn import Turn, TurnContextBuilder, TurnRecorder

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000


@dataclass(frozen=True)
class ChatResult:
    reply: str
    product_handles: list[str]
    links: list[str]
    stage: ConversationStage
    degraded: bool = False
    message: str = ""  # the text WITHOUT product links, for channels that send product cards
    silent: bool = False  # a person owns this chat: the message was stored, nothing should be sent
    handed_off: bool = False  # this very reply handed the chat to a person


class ChatService:
    def __init__(
        self,
        agent: SalesAgent,
        turns: TurnContextBuilder,
        recorder: TurnRecorder,
        policy: DiscoveryPolicy,
        handoffs: HandoffService,
        store_url: str,
    ) -> None:
        self._agent = agent
        self._turns = turns
        self._recorder = recorder
        self._policy = policy
        self._handoffs = handoffs
        self._store_url = store_url

    async def begin(self, chat_id: str) -> Turn:
        """Load the turn. `Turn.bot_owns` tells the caller whether to show typing (no second lookup)."""
        return await self._turns.begin(chat_id)

    async def handle_message(self, chat_id: str, text: str, sender_name: str = "") -> ChatResult:
        return await self.answer(await self.begin(chat_id), text, sender_name)

    async def answer(self, turn: Turn, text: str, sender_name: str = "") -> ChatResult:
        started = time.perf_counter()
        chat_id, state = turn.chat_id, turn.state
        await self._recorder.customer_said(chat_id, text, sender_name)
        if not turn.bot_owns:  # a person owns this chat: the message is kept for them, nothing is sent
            logger.info("chat_reply outcome=silent reason=handed_off")
            return ChatResult("", [], [], state.stage, message="", silent=True)
        try:
            agent_reply = await self._agent.respond(
                text, turn.history, self._agent_context(turn, text, sender_name)
            )
        except LLMError as exc:
            return await self._degrade(chat_id, state.stage, exc, started)
        handles = self._policy.cards_to_send(state, agent_reply.product_handles)
        new_state = self._policy.update(state, agent_reply)
        links = [product_url(self._store_url, handle) for handle in handles]
        reply = "\n\n".join([agent_reply.message, *links]) if links else agent_reply.message
        await self._recorder.answered(chat_id, new_state, agent_reply, reply)
        handed_off = await self._maybe_hand_off(chat_id, agent_reply)
        logger.info(
            "chat_reply outcome=ok stage=%s products=%d latency_ms=%d",
            new_state.stage.value,
            len(links),
            self._elapsed_ms(started),
        )
        return ChatResult(
            reply, handles, links, new_state.stage, message=agent_reply.message, handed_off=handed_off
        )

    def _agent_context(self, turn: Turn, text: str, sender_name: str) -> AgentContext:
        state = turn.state
        return AgentContext(
            sender_name=sender_name,
            stage=state.stage,
            profile_summary=state.profile.summary(),
            guidance=self._policy.guidance(state, text),
            returning_notes=turn.returning.notes,
            welcome_back=turn.returning.welcome_back,
            shown_products=state.shown_products,
        )

    async def _maybe_hand_off(self, chat_id: str, agent_reply: AgentReply) -> bool:
        if not agent_reply.wants_handoff:
            return False
        return await self._handoffs.hand_off(chat_id, agent_reply.handoff_reason, agent_reply.handoff_summary)

    async def _degrade(
        self, chat_id: str, stage: ConversationStage, error: LLMError, started: float
    ) -> ChatResult:
        """The assistant could not answer: never show an error or go silent. Hold, flag, and log."""
        logger.error(
            "chat_reply outcome=degraded chat=%s latency_ms=%d error=%s",
            mask_chat_id(chat_id),
            self._elapsed_ms(started),
            error,
        )
        await self._recorder.could_not_answer(chat_id)
        return ChatResult(HOLDING_MESSAGE, [], [], stage, degraded=True, message=HOLDING_MESSAGE)

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.perf_counter() - started) * MS_PER_SECOND)
