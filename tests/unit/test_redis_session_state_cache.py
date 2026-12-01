from fakeredis import FakeAsyncRedis

from app.domain.discovery import CustomerProfile, SessionState
from app.domain.models import ConversationStage
from app.infra.cache.redis_session_state_cache import RedisSessionStateCache


def make_cache(client: FakeAsyncRedis | None = None) -> RedisSessionStateCache:
    return RedisSessionStateCache(client or FakeAsyncRedis(decode_responses=True), ttl_seconds=60)


async def test_a_miss_is_none_so_the_caller_reloads_from_postgres() -> None:
    assert await make_cache().get("new-chat") is None


async def test_state_round_trips_including_arabic_profile_values() -> None:
    cache = make_cache()
    state = SessionState(
        ConversationStage.REFINE,
        CustomerProfile(occasion="فرح", colour="gold"),
        2,
        ("clutch-a", "ring-b"),
        awaiting_answer=True,
        dodged_questions=1,
        greet_turns=1,
    )

    await cache.put("chat-1", state)

    assert await cache.get("chat-1") == state


async def test_the_cached_state_has_a_ttl() -> None:
    client = FakeAsyncRedis(decode_responses=True)
    await make_cache(client).put("chat-1", SessionState())

    assert 0 < await client.ttl("chat:chat-1:session") <= 60


async def test_clear_forgets_the_state() -> None:
    cache = make_cache()
    await cache.put("chat-1", SessionState(questions_asked=2))

    await cache.clear("chat-1")

    assert await cache.get("chat-1") is None


async def test_a_state_saved_before_shown_products_existed_still_loads() -> None:
    client = FakeAsyncRedis(decode_responses=True)
    await client.set("chat:old:session", '{"stage": "discover", "profile": {}, "questions_asked": 1}')

    state = await make_cache(client).get("old")

    assert state is not None
    assert state.questions_asked == 1
    assert state.shown_products == ()
