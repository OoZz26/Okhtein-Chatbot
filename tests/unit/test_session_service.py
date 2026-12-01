"""016: a session ends ONLY after 24 h with no message from anyone."""

from app.domain.discovery import CustomerProfile, SessionState
from app.domain.models import ChatMessage, ConversationStage
from tests.fakes import MemoryRig, make_memory

CHAT = "201000000000@c.us"
DAY = 24 * 60 * 60


async def say(rig: MemoryRig, *messages: ChatMessage) -> None:
    for message in messages:
        await rig.service.record(CHAT, message)


async def test_23_hours_of_silence_keeps_the_same_session() -> None:
    rig = make_memory(ttl_seconds=DAY)
    await say(rig, ChatMessage("user", "hi"), ChatMessage("assistant", "hello!"))
    first = await rig.sessions.current(CHAT)

    rig.clock.advance(hours=23)

    assert (await rig.sessions.current(CHAT)).id == first.id
    assert [m.content for m in await rig.service.context(CHAT)] == ["hi", "hello!"]


async def test_25_hours_of_silence_starts_a_new_session() -> None:
    rig = make_memory(ttl_seconds=DAY)
    await say(rig, ChatMessage("user", "hi"), ChatMessage("assistant", "hello!"))
    first = await rig.sessions.current(CHAT)

    rig.clock.advance(hours=25)
    second = await rig.sessions.current(CHAT)

    assert second.id != first.id and second.is_new
    assert first.id in rig.session_rows.ended
    assert await rig.service.context(CHAT) == []  # even though Redis still held the old history


async def test_the_new_session_does_not_inherit_the_old_cached_history() -> None:
    rig = make_memory(ttl_seconds=DAY)
    await say(rig, ChatMessage("user", "old visit"))
    rig.clock.advance(hours=25)

    await say(rig, ChatMessage("user", "new visit"))

    assert [m.content for m in await rig.service.context(CHAT)] == ["new visit"]


async def test_staff_messages_keep_the_session_alive() -> None:
    """A handoff that lasts a day is still one visit while the team keeps talking."""
    rig = make_memory(ttl_seconds=DAY)
    first_message = ChatMessage("user", "can I talk to someone?")
    await say(rig, first_message)
    rig.clock.advance(hours=20)
    await say(rig, ChatMessage("staff", "Hi, Sara from the store here"))
    rig.clock.advance(hours=20)

    session = await rig.sessions.current(CHAT)

    assert session.message_count == 2  # 40 h after the first message, but only 20 h of silence


async def test_a_redis_flush_keeps_history_and_discovery_state() -> None:
    rig = make_memory(ttl_seconds=DAY)
    states = rig.discovery_states()
    await say(rig, ChatMessage("user", "a gift for my sister"), ChatMessage("assistant", "lovely!"))
    state = SessionState(ConversationStage.DISCOVER, CustomerProfile(for_whom="sister"), 1)
    await states.save(CHAT, state)

    await rig.redis.flushall()

    assert [m.content for m in await rig.service.context(CHAT)] == ["a gift for my sister", "lovely!"]
    assert await states.load(CHAT) == state


async def test_a_new_session_starts_with_a_blank_discovery_state() -> None:
    rig = make_memory(ttl_seconds=DAY)
    states = rig.discovery_states()
    await say(rig, ChatMessage("user", "a gift"))
    await states.save(CHAT, SessionState(ConversationStage.RECOMMEND, CustomerProfile(for_whom="sister"), 2))

    rig.clock.advance(hours=25)

    assert await states.load(CHAT) == SessionState()
