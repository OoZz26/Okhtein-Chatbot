import json
from typing import Any

from app.domain.agent.sales_agent import SalesAgent, load_system_prompt
from app.domain.discovery import SessionState
from app.domain.errors import PermanentLLMError
from app.domain.handoff import HandoffState
from app.domain.llm.fallback_chain import FallbackLLMProvider, ProviderSlot
from app.domain.models import IncomingMessage, LLMResponse
from app.domain.tools.base import ToolRegistry
from app.services.chat_service import ChatResult
from app.services.handoff_service import HandoffService
from app.services.messages import HOLDING_MESSAGE
from app.services.product_cards import ProductCardFactory
from app.services.reply_sender import ReplySender
from app.services.reply_service import ReplyService
from app.services.turn import Turn
from tests.fakes import (
    FakeClock,
    FakeGateway,
    FakeLLM,
    InMemoryHandoffStore,
    InMemoryProducts,
    NoLimit,
    RecordingNotifier,
    ScriptedProvider,
    instant,
    make_chat_service,
    make_incoming,
    make_product,
)

CHAT = "201001234567@c.us"
CLUTCH = make_product("black-clutch", image_url="https://img/black-clutch.jpg")


async def run(llm: Any) -> FakeGateway:
    agent = SalesAgent(llm, ToolRegistry([]), InMemoryProducts([CLUTCH]), load_system_prompt(), 3)
    incoming, debouncer, gateway = make_incoming(make_chat_service(agent), products=[CLUTCH])
    await incoming.handle(IncomingMessage("m1", CHAT, "I want a clutch"))
    await debouncer.wait_idle()
    return gateway


async def test_typing_is_on_while_generating_and_off_afterwards() -> None:
    reply = LLMResponse(json.dumps({"message": "Here!", "product_handles": ["black-clutch"]}))
    gateway = await run(FakeLLM([reply]))

    assert gateway.events[0] == "typing_on"
    assert gateway.events[-1] == "typing_off"
    assert gateway.events.index("text") < gateway.events.index("image")


async def test_the_card_has_the_name_the_price_and_the_real_link() -> None:
    reply = LLMResponse(json.dumps({"message": "Here!", "product_handles": ["black-clutch"]}))
    gateway = await run(FakeLLM([reply]))

    _, image_url, caption = gateway.images[0]
    assert image_url == "https://img/black-clutch.jpg"
    assert caption == "*Black Clutch*\n40,000 EGP\nhttps://eg.okhtein.com/products/black-clutch"
    assert gateway.sent == [(CHAT, "Here!")]  # the text itself carries no link: the card does


async def test_typing_is_cleared_even_when_the_assistant_fails() -> None:
    failing = FallbackLLMProvider(
        [ProviderSlot("openai", ScriptedProvider(PermanentLLMError("bad key")))], 0, 0, sleep=instant
    )
    gateway = await run(failing)

    assert gateway.events[-1] == "typing_off"
    assert len(gateway.sent) >= 1  # the holding message went out


class BrokenStorageChat:
    """A chat service whose database is down: it raises something that is not an OkhteinError."""

    async def begin(self, chat_id: str) -> Turn:
        return Turn(chat_id, SessionState(), bot_owns=True)

    async def answer(self, turn: Turn, text: str, sender_name: str = "") -> ChatResult:
        raise ConnectionError("postgres is restarting")


async def test_an_unexpected_storage_failure_still_gets_the_holding_message() -> None:
    gateway = FakeGateway()
    sender = ReplySender(gateway, NoLimit(), 3, 0.0, 0.0, sleep=instant)
    cards = ProductCardFactory(InMemoryProducts([]), "https://eg.okhtein.com", "EGP")
    service = ReplyService(BrokenStorageChat(), gateway, sender, cards)  # type: ignore[arg-type]

    await service.reply(CHAT, "hi")

    assert gateway.sent == [(CHAT, HOLDING_MESSAGE)]  # never silence
    assert gateway.events[-1] == "typing_off"


class CountingHandoffStore(InMemoryHandoffStore):
    def __init__(self) -> None:
        super().__init__()
        self.lookups = 0

    async def get(self, chat_id: str) -> HandoffState:
        self.lookups += 1
        return await super().get(chat_id)


async def test_one_handoff_lookup_per_incoming_message() -> None:
    """020: typing and the reply both come from the same lookup (Turn.bot_owns)."""
    store = CountingHandoffStore()
    handoffs = HandoffService(store, RecordingNotifier(), 12.0, FakeClock())
    reply = LLMResponse(json.dumps({"message": "Here!", "product_handles": []}))
    agent = SalesAgent(
        FakeLLM([reply]), ToolRegistry([]), InMemoryProducts([CLUTCH]), load_system_prompt(), 3
    )
    incoming, debouncer, gateway = make_incoming(
        make_chat_service(agent, handoffs=handoffs), handoffs=handoffs
    )

    await incoming.handle(IncomingMessage("m1", CHAT, "I want a clutch"))
    await debouncer.wait_idle()

    assert gateway.sent == [(CHAT, "Here!")]
    assert store.lookups == 1
