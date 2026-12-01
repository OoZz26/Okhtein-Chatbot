"""Use case: remember people between visits.

Every turn, what was learned goes into the long-term profile (cheap, no LLM, so a Redis flush loses
nothing). When a NEW session starts, the agent is told to welcome the customer back, with the summaries of
their last visits. Those are usually written already by the sweeper; if the last one is not, it is written
now, within a time budget so the reply never waits long.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.core.clock import utc_now
from app.core.privacy import mask_chat_id
from app.domain.discovery import CustomerProfile
from app.domain.ports import ConversationSessionStore, LongTermProfileStore
from app.services.session_summary_service import SessionSummaryService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReturningContext:
    notes: str = ""  # what the agent should know about this customer
    welcome_back: bool = False  # a new session for a customer we already know


class ReturningCustomerService:
    def __init__(
        self,
        profiles: LongTermProfileStore,
        sessions: ConversationSessionStore,
        summaries: SessionSummaryService,
        summaries_in_context: int,
        shown_limit: int,
        clock: Callable[[], datetime] = utc_now,
        summary_wait_seconds: float | None = None,
    ) -> None:
        """`summary_wait_seconds`: how long the first reply of a new session may wait for the summary
        of the previous visit, when the sweeper has not written it yet. If it is slower, the reply goes
        out without it (the stored slots still give a warm welcome back) and the summary finishes in the
        background. None = always wait."""
        self._profiles = profiles
        self._sessions = sessions
        self._summaries = summaries
        self._summaries_in_context = summaries_in_context
        self._shown_limit = shown_limit
        self._clock = clock
        self._summary_wait = summary_wait_seconds
        self._tasks: set[asyncio.Task[None]] = set()

    async def context_for(self, chat_id: str, new_session: bool) -> ReturningContext:
        if new_session:
            await self._summarize_previous_within_budget(chat_id)
        profile = await self._profiles.get(chat_id)
        visits = await self._sessions.recent_summaries(chat_id, self._summaries_in_context)
        if profile.is_empty and not visits:
            return ReturningContext()
        return ReturningContext(profile.describe(visits), welcome_back=new_session)

    async def remember(
        self, chat_id: str, session_profile: CustomerProfile, product_handles: Sequence[str]
    ) -> None:
        """Write-through after every turn: new slots and newly shown products join the profile."""
        if not session_profile.known() and not product_handles:
            return
        profile = await self._profiles.get(chat_id)
        merged = profile.merge_session(session_profile, product_handles, self._clock(), self._shown_limit)
        if (merged.slots, merged.products_shown) != (profile.slots, profile.products_shown):
            await self._profiles.save(chat_id, merged)

    async def wait_idle(self) -> None:
        """Wait for summaries still running in the background (tests and graceful shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _summarize_previous_within_budget(self, chat_id: str) -> None:
        task = asyncio.create_task(self._summarize_pending(chat_id))
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        done, _ = await asyncio.wait({task}, timeout=self._summary_wait)
        if task not in done:
            logger.info("Summary of %s's last visit is slow; replying without it", mask_chat_id(chat_id))

    def _finished(self, task: "asyncio.Task[None]") -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("Summarising a previous visit failed", exc_info=task.exception())

    async def _summarize_pending(self, chat_id: str) -> None:
        """Summaries the sweeper has not written yet. A failing LLM never blocks the conversation."""
        pending = await self._sessions.unsummarized_closed(self._summaries_in_context, chat_id)
        for session in reversed(pending):  # oldest first
            await self._summaries.summarize(session)
