"""Use case: close idle sessions and summarise the closed ones, in the background.

Runs every few minutes as an asyncio task. Work per sweep is bounded, so a backlog after downtime cannot
flood the LLM. Everything is idempotent: running a sweep twice never summarises a session twice.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from app.core.clock import utc_now
from app.domain.ports import ConversationSessionStore
from app.services.session_summary_service import SessionSummaryService

logger = logging.getLogger(__name__)


class SessionSweeper:
    def __init__(
        self,
        sessions: ConversationSessionStore,
        summaries: SessionSummaryService,
        idle_seconds: int,
        interval_seconds: float,
        batch_size: int,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._sessions = sessions
        self._summaries = summaries
        self._idle_limit = timedelta(seconds=idle_seconds)
        self._interval = interval_seconds
        self._batch_size = batch_size
        self._clock = clock
        self._sleep = sleep
        self._task: asyncio.Task[None] | None = None

    async def sweep(self) -> int:
        """One pass. Returns how many sessions were settled (summarised, or closed as too short)."""
        cutoff = self._clock() - self._idle_limit
        for idle in await self._sessions.idle_open_sessions(cutoff, self._batch_size):
            await self._sessions.end(idle.id)  # closed at its last message
        settled = 0
        for session in await self._sessions.unsummarized_closed(self._batch_size):
            settled += await self._summaries.summarize(session)
        return settled

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="session-sweeper")

    async def stop(self) -> None:
        """Cancel the loop and wait for it to finish (graceful shutdown)."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _run(self) -> None:
        while True:
            try:
                await self.sweep()
            except Exception:  # a database blip must not kill the loop; the next sweep tries again
                logger.exception("Session sweep failed")
            await self._sleep(self._interval)
