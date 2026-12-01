import json
from dataclasses import dataclass

import pytest

from app.domain.agent.sales_agent import SalesAgent, load_system_prompt
from app.domain.models import ChatMessage, IncomingMessage, LLMResponse
from app.domain.tools.base import ToolRegistry
from app.services.debouncer import Debouncer
from app.services.incoming_message_service import TEXT_ONLY_REPLY, IncomingMessageService
from tests.fakes import (
    ExplodingMemory,
    FakeGateway,
    FakeLLM,
    InMemoryProducts,
    MemoryRig,
    make_chat_service,
    make_handoffs,
    make_incoming,
    make_memory,
    make_product,
)

CUSTOMER = "201001234567@c.us"
CLUTCH = make_product("black-clutch")


def message(**overrides: object) -> IncomingMessage:
    fields: dict[str, object] = {"message_id": "m1", "chat_id": CUSTOMER, "text": "hi"}
    fields.update(overrides)
    return IncomingMessage(**fields)  # type: ignore[arg-type]


@dataclass
class Rig:
    incoming: IncomingMessageService
    debouncer: Debouncer
    gateway: FakeGateway
    memory: MemoryRig

    async def deliver(self, *messages: IncomingMessage) -> None:
        for item in messages:
            await self.incoming.handle(item)
        await self.debouncer.wait_idle()


def _agent() -> SalesAgent:
    products = InMemoryProducts([CLUTCH])
    reply = LLMResponse(json.dumps({"message": "Hello!", "product_handles": ["black-clutch"]}))
    return SalesAgent(FakeLLM([reply] * 5), ToolRegistry([]), products, load_system_prompt(), 3)


def build(allowed: frozenset[str] = frozenset(), gateway: FakeGateway | None = None) -> Rig:
    memory = make_memory()
    incoming, debouncer, gateway = make_incoming(
        make_chat_service(_agent(), memory),
        gateway=gateway,
        allowed=allowed,
        products=[CLUTCH],
        memory=memory.service,
    )
    return Rig(incoming, debouncer, gateway, memory)


def saved(rig: Rig) -> list[ChatMessage]:
    return [m for _, m, _ in rig.memory.store.rows]


async def test_customer_message_gets_a_reply_in_the_same_chat() -> None:
    rig = build()
    await rig.deliver(message())

    assert rig.gateway.seen == [CUSTOMER]
    assert rig.gateway.sent == [(CUSTOMER, "Hello!")]
    assert [image[0] for image in rig.gateway.images] == [CUSTOMER]  # the product arrives as a card


async def test_duplicate_delivery_gets_exactly_one_reply() -> None:
    rig = build()
    await rig.deliver(message(), message())

    assert len(rig.gateway.sent) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"from_me": True},  # sent through our own API: the chat service already saved it
        {"is_group": True, "chat_id": "1203630@g.us"},
        {"is_status": True, "chat_id": "status@broadcast"},
    ],
    ids=["own message", "group", "status broadcast"],
)
async def test_ignored_messages_produce_no_reply(overrides: dict[str, object]) -> None:
    rig = build()
    await rig.deliver(message(**overrides))

    assert rig.gateway.sent == []
    assert rig.gateway.seen == []


async def test_media_gets_the_kind_text_only_reply() -> None:
    rig = build()
    await rig.deliver(message(text="", has_media=True))

    assert rig.gateway.sent == [(CUSTOMER, TEXT_ONLY_REPLY)]


async def test_only_allowed_numbers_get_replies() -> None:
    rig = build(allowed=frozenset({"201001234567"}))
    await rig.deliver(message(message_id="a"), message(message_id="b", chat_id="209999999999@c.us"))

    assert [chat for chat, _ in rig.gateway.sent] == [CUSTOMER]


async def test_a_failing_seen_receipt_does_not_drop_the_message() -> None:
    rig = build(gateway=FakeGateway(fail_seen=True))
    await rig.deliver(message())

    assert rig.gateway.sent == [(CUSTOMER, "Hello!")]  # blue ticks failed, the customer is still answered


async def test_a_photo_is_saved_as_a_placeholder_and_so_is_the_reply() -> None:
    rig = build()
    await rig.deliver(message(text="", has_media=True, media_kind="photo"))

    assert saved(rig) == [
        ChatMessage("user", "[customer sent a photo]"),
        ChatMessage("assistant", TEXT_ONLY_REPLY),
    ]


@pytest.mark.parametrize(
    ("kind", "placeholder"),
    [
        ("voice note", "[customer sent a voice note]"),
        ("sticker", "[customer sent a sticker]"),
        ("", "[customer sent a file]"),
    ],
)
async def test_each_kind_of_media_has_its_own_placeholder(kind: str, placeholder: str) -> None:
    rig = build()
    await rig.deliver(message(text="", has_media=True, media_kind=kind))

    assert saved(rig)[0] == ChatMessage("user", placeholder)


async def test_empty_text_without_media_is_answered_and_only_the_reply_is_saved() -> None:
    rig = build()
    await rig.deliver(message(text="  "))

    assert rig.gateway.sent == [(CUSTOMER, TEXT_ONLY_REPLY)]
    assert saved(rig) == [ChatMessage("assistant", TEXT_ONLY_REPLY)]


async def test_a_message_typed_on_the_store_phone_is_saved_as_staff() -> None:
    rig = build()
    await rig.deliver(message(from_me=True, from_phone=True, text="I will hold it for you"))

    assert saved(rig) == [ChatMessage("staff", "I will hold it for you")]
    assert rig.gateway.sent == []


async def test_staff_text_keeps_the_handoff_behaviour() -> None:
    handoffs = make_handoffs()
    memory = make_memory()
    incoming, _, _ = make_incoming(
        make_chat_service(_agent(), memory), handoffs=handoffs.service, memory=memory.service
    )
    await incoming.handle(message(from_me=True, from_phone=True, text="Hi, it is Mona"))

    assert await handoffs.service.is_handed_off(CUSTOMER)


async def test_media_during_a_handoff_is_saved_but_not_answered() -> None:
    handoffs = make_handoffs()
    await handoffs.service.hand_off(CUSTOMER, "asked for a person", "")
    memory = make_memory()
    incoming, _, gateway = make_incoming(
        make_chat_service(_agent(), memory), handoffs=handoffs.service, memory=memory.service
    )
    await incoming.handle(message(text="", has_media=True, media_kind="photo"))

    assert gateway.sent == []
    assert [m for _, m, _ in memory.store.rows] == [ChatMessage("user", "[customer sent a photo]")]


async def test_the_bots_own_api_messages_are_not_saved_again() -> None:
    rig = build()
    await rig.deliver(message(from_me=True, from_phone=False, text="Hello!"))

    assert saved(rig) == []


async def test_a_failing_save_never_stops_the_reply() -> None:
    incoming, _, gateway = make_incoming(make_chat_service(_agent()), memory=ExplodingMemory())
    await incoming.handle(message(text="", has_media=True, media_kind="photo"))
    await incoming.handle(message(message_id="m2", from_me=True, from_phone=True, text="hi"))

    assert gateway.sent == [(CUSTOMER, TEXT_ONLY_REPLY)]


def test_the_prompt_explains_team_member_messages() -> None:
    assert "[Team member]:" in load_system_prompt()
