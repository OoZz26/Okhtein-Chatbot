"""Conversation sessions against the REAL Postgres. Run with: pytest -m integration."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.domain.discovery import CustomerProfile, SessionState
from app.domain.handoff import ChatMode, HandoffState
from app.domain.models import ChatMessage, ConversationStage
from app.infra.db.conversation_store import PostgresConversationStore
from app.infra.db.handoff_store import PostgresHandoffStore
from app.infra.db.migrator import upgrade_to_head
from app.infra.db.models import ConversationSessionRow, HandoffRow, MessageRow
from app.infra.db.session import create_engine, create_session_factory
from app.infra.db.session_store import PostgresConversationSessionStore

pytestmark = pytest.mark.integration

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    s = get_settings()
    eng = create_engine(s.postgres_host, s.postgres_port, s.postgres_user, s.postgres_password, s.postgres_db)
    await upgrade_to_head(eng)
    yield eng
    await eng.dispose()


@pytest.fixture
def factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)


@pytest.fixture
async def chat_id(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[str]:
    chat = f"it-{uuid.uuid4().hex[:12]}@c.us"
    yield chat
    async with factory.begin() as session:  # children first: they point at the session rows
        await session.execute(delete(MessageRow).where(MessageRow.chat_id == chat))
        await session.execute(delete(HandoffRow).where(HandoffRow.chat_id == chat))
        await session.execute(delete(ConversationSessionRow).where(ConversationSessionRow.chat_id == chat))


async def test_two_racing_starts_share_one_open_session(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    store = PostgresConversationSessionStore(factory)

    first, second = await asyncio.gather(store.start(chat_id, T0), store.start(chat_id, T0))

    assert first.id == second.id
    opened = await store.open_session(chat_id)
    assert opened is not None and opened.id == first.id and opened.is_new


async def test_saving_a_message_counts_it_in_its_session(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    messages = PostgresConversationStore(factory)
    session = await sessions.start(chat_id, T0)

    await messages.save_message(chat_id, ChatMessage("user", "hi"), T0 + timedelta(minutes=1), session.id)
    await messages.save_message(chat_id, ChatMessage("staff", "hello"), T0 + timedelta(minutes=5), session.id)

    opened = await sessions.open_session(chat_id)
    assert opened is not None
    assert opened.message_count == 2
    assert opened.last_message_at == T0 + timedelta(minutes=5)
    assert [m.content for m in await messages.session_messages(session.id, 10)] == ["hi", "hello"]


async def test_ending_closes_at_the_last_message_and_a_new_session_can_open(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    messages = PostgresConversationStore(factory)
    old = await sessions.start(chat_id, T0)
    await messages.save_message(chat_id, ChatMessage("user", "hi"), T0 + timedelta(minutes=3), old.id)

    await sessions.end(old.id)
    new = await sessions.start(chat_id, T0 + timedelta(days=2))

    assert new.id != old.id
    async with factory() as session:
        ended_at = (
            await session.execute(
                select(ConversationSessionRow.ended_at).where(ConversationSessionRow.id == old.id)
            )
        ).scalar_one()
    assert ended_at == T0 + timedelta(minutes=3)
    assert await messages.session_messages(new.id, 10) == []  # the old visit's words stay in the old visit


async def test_the_discovery_state_round_trips_through_the_session_row(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    session = await sessions.start(chat_id, T0)
    state = SessionState(ConversationStage.DISCOVER, CustomerProfile(occasion="فرح"), 1, ("clutch-a",))

    assert await sessions.load_state(session.id) is None
    await sessions.save_state(session.id, state)

    assert await sessions.load_state(session.id) == state


async def test_a_handoff_is_linked_to_the_open_session(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    session = await PostgresConversationSessionStore(factory).start(chat_id, T0)

    handed_off = HandoffState(ChatMode.HANDED_OFF, "wants a human", "", T0)
    await PostgresHandoffStore(factory).save(chat_id, handed_off)

    async with factory() as db:
        linked = (
            await db.execute(select(HandoffRow.session_id).where(HandoffRow.chat_id == chat_id))
        ).scalar_one()
    assert linked == session.id


async def close_with_messages(
    factory: async_sessionmaker[AsyncSession], chat_id: str, started: datetime, count: int
) -> str:
    """A finished visit: opened at `started`, `count` messages, closed at its last message."""
    sessions = PostgresConversationSessionStore(factory)
    messages = PostgresConversationStore(factory)
    session = await sessions.start(chat_id, started)
    for i in range(count):
        await messages.save_message(
            chat_id, ChatMessage("user", f"m{i}"), started + timedelta(minutes=i + 1), session.id
        )
    await sessions.end(session.id)
    return session.id


async def test_idle_open_sessions_are_found_oldest_first_and_bounded(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    messages = PostgresConversationStore(factory)
    session = await sessions.start(chat_id, T0)
    await messages.save_message(chat_id, ChatMessage("user", "hi"), T0 + timedelta(hours=1), session.id)

    found = await sessions.idle_open_sessions(T0 + timedelta(hours=2), 1000)
    too_early = await sessions.idle_open_sessions(T0 + timedelta(hours=1), 1000)  # not strictly older

    assert session.id in [s.id for s in found]
    assert session.id not in [s.id for s in too_early]
    assert len(await sessions.idle_open_sessions(T0 + timedelta(days=3650), 1)) <= 1


async def test_a_closed_session_waits_for_its_summary_which_is_written_exactly_once(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    session_id = await close_with_messages(factory, chat_id, T0, 3)

    waiting = await sessions.unsummarized_closed(10, chat_id)
    assert [s.id for s in waiting] == [session_id]
    assert waiting[0].message_count == 3

    assert await sessions.save_summary(session_id, "Likes gold.", T0 + timedelta(days=2))
    assert not await sessions.save_summary(session_id, "Another summary.", T0 + timedelta(days=3))

    assert await sessions.unsummarized_closed(10, chat_id) == []
    assert await sessions.recent_summaries(chat_id, 5) == ["Likes gold."]
    async with factory() as db:
        row = (
            await db.execute(select(ConversationSessionRow).where(ConversationSessionRow.id == session_id))
        ).scalar_one()
    assert (row.summary, row.summarized_at) == ("Likes gold.", T0 + timedelta(days=2))


async def test_an_open_session_is_never_waiting_for_a_summary(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    await sessions.start(chat_id, T0)

    assert await sessions.unsummarized_closed(10, chat_id) == []


async def test_a_session_closed_without_a_summary_is_settled_and_has_nothing_to_show(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    session_id = await close_with_messages(factory, chat_id, T0, 1)

    assert await sessions.save_summary(session_id, None, T0 + timedelta(days=2))

    assert await sessions.unsummarized_closed(10, chat_id) == []
    assert await sessions.recent_summaries(chat_id, 5) == []


async def test_recent_summaries_are_the_newest_n_oldest_first(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    for day in range(4):
        session_id = await close_with_messages(factory, chat_id, T0 + timedelta(days=day), 2)
        await sessions.save_summary(session_id, f"Visit {day}.", T0 + timedelta(days=day, hours=1))

    assert await sessions.recent_summaries(chat_id, 3) == ["Visit 1.", "Visit 2.", "Visit 3."]


async def test_unsummarized_closed_is_newest_first_and_can_be_limited_to_one_chat(
    factory: async_sessionmaker[AsyncSession], chat_id: str
) -> None:
    sessions = PostgresConversationSessionStore(factory)
    older = await close_with_messages(factory, chat_id, T0, 2)
    newer = await close_with_messages(factory, chat_id, T0 + timedelta(days=2), 2)

    assert [s.id for s in await sessions.unsummarized_closed(10, chat_id)] == [newer, older]
    assert [s.id for s in await sessions.unsummarized_closed(1, chat_id)] == [newer]
    assert await sessions.unsummarized_closed(10, "it-someone-else@c.us") == []
