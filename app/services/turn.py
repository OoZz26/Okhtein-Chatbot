"""One customer turn, split in two halves around the agent call.

`TurnContextBuilder` reads everything a turn needs (in parallel where it is safe); `TurnRecorder` writes
everything a turn leaves behind. The chat service only orchestrates.
"""

import asyncio
from dataclasses import dataclass, field

from app.domain.discovery import SessionState
from app.domain.models import AgentReply, ChatMessage
from app.domain.ports import ConversationMemory, FollowUpStore, SessionStore
from app.services.handoff_service import HandoffService
from app.services.returning_customer_service import ReturningContext, ReturningCustomerService

FOLLOW_UP_REASON = "assistant unavailable: every LLM provider failed"


@dataclass(frozen=True)
class Turn:
    chat_id: str
    state: SessionState
    bot_owns: bool  # False while a person owns the chat: store the message, send nothing
    history: list[ChatMessage] = field(default_factory=list)  # earlier turns of this visit only
    returning: ReturningContext = field(default_factory=ReturningContext)


class TurnContextBuilder:
    def __init__(
        self,
        memory: ConversationMemory,
        states: SessionStore,
        handoffs: HandoffService,
        returning: ReturningCustomerService,
    ) -> None:
        self._memory = memory
        self._states = states
        self._handoffs = handoffs
        self._returning = returning

    async def begin(self, chat_id: str) -> Turn:
        """The ONE handoff lookup of a turn happens here; callers reuse `Turn.bot_owns`."""
        state, handed_off = await asyncio.gather(
            self._states.load(chat_id), self._handoffs.is_handed_off(chat_id)
        )
        if handed_off:  # a person owns this chat: skip the history and summary work
            return Turn(chat_id, state, bot_owns=False)
        session = await self._memory.current_session(chat_id)  # before recording: is_new = first turn
        history, returning = await asyncio.gather(
            self._memory.context(chat_id),
            self._returning.context_for(chat_id, new_session=session.is_new),
        )
        return Turn(chat_id, state, bot_owns=True, history=history, returning=returning)


class TurnRecorder:
    def __init__(
        self,
        memory: ConversationMemory,
        states: SessionStore,
        returning: ReturningCustomerService,
        follow_ups: FollowUpStore,
    ) -> None:
        self._memory = memory
        self._states = states
        self._returning = returning
        self._follow_ups = follow_ups

    async def customer_said(self, chat_id: str, text: str, sender_name: str = "") -> None:
        await self._memory.record(chat_id, ChatMessage("user", text), sender_name)

    async def answered(
        self, chat_id: str, new_state: SessionState, agent_reply: AgentReply, reply_text: str
    ) -> None:
        """Discovery state, long-term profile, then the reply itself (in that order, as before)."""
        await self._states.save(chat_id, new_state)
        await self._returning.remember(chat_id, new_state.profile, agent_reply.product_handles)
        await self._memory.record(chat_id, ChatMessage("assistant", reply_text))

    async def could_not_answer(self, chat_id: str) -> None:
        """Flag the chat so a person follows up."""
        await self._follow_ups.flag(chat_id, FOLLOW_UP_REASON)
