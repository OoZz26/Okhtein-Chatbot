"""The inbound filters and handlers, each on its own, plus the coordinator's open/closed promise."""

from typing import Any

from app.domain.models import ChatMessage, IncomingMessage
from app.services.inbound.filters import AllowlistFilter, GroupFilter, OwnApiMessageFilter, StatusFilter
from app.services.inbound.handlers import (
    HandlerSelector,
    MediaMessageHandler,
    StaffMessageHandler,
    TextMessageHandler,
)
from app.services.inbound.recorder import SafeRecorder
from app.services.incoming_message_service import IncomingMessageService
from app.services.messages import TEXT_ONLY_REPLY
from tests.fakes import ExplodingMemory, FakeGateway, InMemoryIdempotency, make_handoffs

CUSTOMER = "201001234567@c.us"


def message(**overrides: object) -> IncomingMessage:
    fields: dict[str, object] = {"message_id": "m1", "chat_id": CUSTOMER, "text": "hi"}
    fields.update(overrides)
    return IncomingMessage(**fields)  # type: ignore[arg-type]


class RecordingMemory:
    def __init__(self) -> None:
        self.saved: list[tuple[str, ChatMessage, str]] = []

    async def record(self, chat_id: str, message: ChatMessage, display_name: str = "") -> None:
        self.saved.append((chat_id, message, display_name))


class SpyDebouncer:
    def __init__(self) -> None:
        self.submitted: list[tuple[str, str, str]] = []

    async def submit(self, chat_id: str, text: str, sender_name: str) -> None:
        self.submitted.append((chat_id, text, sender_name))


# --- filters ---------------------------------------------------------------------------------------------


def test_group_filter_ignores_groups_only() -> None:
    assert GroupFilter().reason(message(is_group=True)) == "group or channel"
    assert GroupFilter().reason(message()) is None


def test_status_filter_ignores_status_broadcasts_only() -> None:
    assert StatusFilter().reason(message(is_status=True)) == "status broadcast"
    assert StatusFilter().reason(message()) is None


def test_own_api_filter_ignores_api_echoes_but_not_the_staff_phone() -> None:
    assert OwnApiMessageFilter().reason(message(from_me=True)) == "our own message"
    assert OwnApiMessageFilter().reason(message(from_me=True, from_phone=True)) is None
    assert OwnApiMessageFilter().reason(message()) is None


def test_allowlist_filter_lets_listed_numbers_through() -> None:
    rule = AllowlistFilter(frozenset({"201001234567"}))
    assert rule.reason(message()) is None
    assert rule.reason(message(chat_id="201009999999@c.us")) == "sender not in the allowed list"


def test_empty_allowlist_lets_everyone_in() -> None:
    assert AllowlistFilter(frozenset()).reason(message()) is None


# --- recorder --------------------------------------------------------------------------------------------


async def test_safe_recorder_swallows_storage_failures() -> None:
    await SafeRecorder(ExplodingMemory()).record(CUSTOMER, ChatMessage("user", "hi"))


# --- handlers --------------------------------------------------------------------------------------------


async def test_staff_handler_records_the_words_and_hands_the_chat_over() -> None:
    memory, handoffs = RecordingMemory(), make_handoffs()
    handler = StaffMessageHandler(SafeRecorder(memory), handoffs.service)

    await handler.handle(message(text="Be right with you", from_me=True, from_phone=True))

    assert memory.saved == [(CUSTOMER, ChatMessage("staff", "Be right with you"), "")]
    assert await handoffs.service.is_handed_off(CUSTOMER)


async def test_staff_handler_hands_over_without_recording_a_blank_message() -> None:
    memory, handoffs = RecordingMemory(), make_handoffs()
    handler = StaffMessageHandler(SafeRecorder(memory), handoffs.service)

    await handler.handle(message(text="  ", from_me=True, from_phone=True))

    assert memory.saved == []
    assert await handoffs.service.is_handed_off(CUSTOMER)


async def test_media_handler_notes_the_media_and_asks_for_text() -> None:
    memory, gateway = RecordingMemory(), FakeGateway()
    handler = MediaMessageHandler(gateway, SafeRecorder(memory), make_handoffs().service)

    await handler.handle(message(text="", has_media=True, media_kind="photo", sender_name="Sara"))

    assert gateway.seen == [CUSTOMER]
    assert gateway.sent == [(CUSTOMER, TEXT_ONLY_REPLY)]
    assert memory.saved == [
        (CUSTOMER, ChatMessage("user", "[customer sent a photo]"), "Sara"),
        (CUSTOMER, ChatMessage("assistant", TEXT_ONLY_REPLY), ""),
    ]


async def test_media_handler_stays_quiet_when_the_team_owns_the_chat() -> None:
    memory, gateway, handoffs = RecordingMemory(), FakeGateway(), make_handoffs()
    await handoffs.service.staff_took_over(CUSTOMER)
    handler = MediaMessageHandler(gateway, SafeRecorder(memory), handoffs.service)

    await handler.handle(message(text="", has_media=True, media_kind="voice note"))

    assert gateway.sent == []
    assert [saved[1] for saved in memory.saved] == [ChatMessage("user", "[customer sent a voice note]")]


async def test_media_handler_still_answers_when_blue_ticks_fail() -> None:
    gateway = FakeGateway(fail_seen=True)
    handler = MediaMessageHandler(gateway, SafeRecorder(RecordingMemory()), make_handoffs().service)

    await handler.handle(message(text="", has_media=True))

    assert gateway.sent == [(CUSTOMER, TEXT_ONLY_REPLY)]


async def test_text_handler_marks_seen_and_submits_to_the_debouncer() -> None:
    gateway, debouncer = FakeGateway(), SpyDebouncer()
    handler = TextMessageHandler(gateway, debouncer)  # type: ignore[arg-type]

    await handler.handle(message(text="do you have a clutch?", sender_name="Sara"))

    assert gateway.seen == [CUSTOMER]
    assert debouncer.submitted == [(CUSTOMER, "do you have a clutch?", "Sara")]


async def test_text_handler_still_submits_when_blue_ticks_fail() -> None:
    debouncer = SpyDebouncer()
    handler = TextMessageHandler(FakeGateway(fail_seen=True), debouncer)  # type: ignore[arg-type]

    await handler.handle(message())

    assert len(debouncer.submitted) == 1


# --- the one place that picks a handler ------------------------------------------------------------------


class Tagged:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    async def handle(self, message: IncomingMessage) -> None: ...


def test_selector_picks_staff_media_or_text() -> None:
    staff, media, text = Tagged("staff"), Tagged("media"), Tagged("text")
    selector = HandlerSelector(staff, media, text)

    assert selector.pick(message(from_me=True, from_phone=True)) is staff
    assert selector.pick(message(text="", has_media=True)) is media
    assert selector.pick(message(text="   ")) is media
    assert selector.pick(message()) is text


# --- the coordinator -------------------------------------------------------------------------------------


class Spy:
    """A handler that remembers what it was given."""

    def __init__(self) -> None:
        self.handled: list[IncomingMessage] = []

    async def handle(self, message: IncomingMessage) -> None:
        self.handled.append(message)


class BlockEveryone:
    """A brand-new ignore rule, written without touching the service."""

    def reason(self, message: IncomingMessage) -> str | None:
        return "blocked by a new rule"


def coordinator(*filters: Any) -> tuple[IncomingMessageService, Spy]:
    spy = Spy()
    handlers = HandlerSelector(spy, spy, spy)
    return IncomingMessageService(list(filters), InMemoryIdempotency(), handlers), spy


async def test_a_new_filter_needs_no_service_edit() -> None:
    service, spy = coordinator(GroupFilter(), BlockEveryone())

    await service.handle(message())

    assert spy.handled == []


async def test_the_first_filter_that_gives_a_reason_wins(caplog: Any) -> None:
    service, _ = coordinator(GroupFilter(), BlockEveryone())

    with caplog.at_level("INFO"):
        await service.handle(message(is_group=True))

    assert "Ignored a message (group or channel)" in caplog.text


async def test_messages_nobody_filters_reach_the_handler() -> None:
    service, spy = coordinator(GroupFilter())

    await service.handle(message())

    assert len(spy.handled) == 1
