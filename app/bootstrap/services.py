"""Service wiring: builds the agent and the services on top of the shared resources."""

from functools import lru_cache
from pathlib import Path

from app.bootstrap.llm import _llm
from app.bootstrap.retrieval import _products, build_retriever
from app.bootstrap.storage import _redis, _session_factory
from app.bootstrap.whatsapp import _gateway
from app.core.config import get_settings
from app.domain.agent.sales_agent import SalesAgent, load_system_prompt
from app.domain.catalog_overview import render_catalog_overview
from app.domain.discovery import DiscoveryPolicy
from app.domain.ports import StaffNotifier
from app.domain.profile_summarizer import LLMProfileSummarizer
from app.domain.retrieval.keyword import KeywordSearch
from app.domain.tools.base import ToolRegistry
from app.domain.tools.search_products import SearchProductsTool
from app.infra.cache.redis_buffer import RedisMessageBuffer
from app.infra.cache.redis_handoff_cache import CachedHandoffStore
from app.infra.cache.redis_idempotency import RedisIdempotencyStore
from app.infra.cache.redis_lock import RedisChatLock
from app.infra.cache.redis_rate_limiter import RedisRateLimiter
from app.infra.cache.redis_session_state_cache import RedisSessionStateCache
from app.infra.cache.redis_short_term import RedisShortTermMemory
from app.infra.catalog.file_store_info import FileStoreInfoSource
from app.infra.db.conversation_store import PostgresConversationStore
from app.infra.db.follow_up_store import PostgresFollowUpStore
from app.infra.db.handoff_store import PostgresHandoffStore
from app.infra.db.profile_store import PostgresProfileStore
from app.infra.db.session_store import PostgresConversationSessionStore
from app.infra.whatsapp.staff_notifier import (
    CompositeStaffNotifier,
    LogStaffNotifier,
    WhatsAppStaffNotifier,
)
from app.services.chat_service import ChatService
from app.services.debouncer import Debouncer
from app.services.discovery_state_service import DiscoveryStateService
from app.services.handoff_service import HandoffService
from app.services.inbound.filters import AllowlistFilter, GroupFilter, OwnApiMessageFilter, StatusFilter
from app.services.inbound.handlers import (
    HandlerSelector,
    MediaMessageHandler,
    StaffMessageHandler,
    TextMessageHandler,
)
from app.services.inbound.recorder import SafeRecorder
from app.services.incoming_message_service import IncomingMessageService
from app.services.memory_service import MemoryService
from app.services.product_cards import ProductCardFactory
from app.services.reply_sender import ReplySender
from app.services.reply_service import ReplyService
from app.services.returning_customer_service import ReturningCustomerService
from app.services.session_service import SessionService
from app.services.session_summary_service import SessionSummaryService
from app.services.session_sweeper import SessionSweeper
from app.services.turn import TurnContextBuilder, TurnRecorder

LOCK_RENEWALS_PER_TTL = 3  # renew well before expiry, so one slow Redis call cannot lose the lock


@lru_cache
def _conversation_sessions() -> PostgresConversationSessionStore:
    return PostgresConversationSessionStore(_session_factory())


@lru_cache
def build_session_service() -> SessionService:
    return SessionService(_conversation_sessions(), get_settings().session_ttl_seconds)


@lru_cache
def build_memory_service() -> MemoryService:
    settings = get_settings()
    return MemoryService(
        short_term=RedisShortTermMemory(_redis(), settings.history_limit, settings.session_ttl_seconds),
        store=PostgresConversationStore(_session_factory()),
        sessions=build_session_service(),
        history_limit=settings.history_limit,
    )


@lru_cache
def build_discovery_state_service() -> DiscoveryStateService:
    cache = RedisSessionStateCache(_redis(), get_settings().session_ttl_seconds)
    return DiscoveryStateService(build_session_service(), cache, _conversation_sessions())


@lru_cache
def build_agent() -> SalesAgent:
    settings = get_settings()
    products = _products()
    keyword = KeywordSearch(products)
    search_tool = SearchProductsTool(
        build_retriever(settings, keyword),
        keyword.categories(),
        settings.store_currency,
        settings.search_result_limit,
    )
    return SalesAgent(
        llm=_llm(),
        tools=ToolRegistry([search_tool]),
        products=products,
        system_prompt=load_system_prompt(settings.prompt_version),
        max_tool_rounds=settings.max_tool_rounds,
        store_info=FileStoreInfoSource(Path(settings.knowledge_path)),
        catalog_overview=render_catalog_overview(products.all(), settings.store_currency),
    )


@lru_cache
def build_handoff_service() -> HandoffService:
    settings = get_settings()
    store = CachedHandoffStore(
        PostgresHandoffStore(_session_factory()),
        _redis(),
        ttl_seconds=int(settings.handoff_timeout_hours * 3600),
    )
    notifiers: list[StaffNotifier] = [LogStaffNotifier()]
    if settings.staff_phone:  # only ever the one configured number
        notifiers.append(WhatsAppStaffNotifier(_gateway(), f"{settings.staff_phone.lstrip('+')}@c.us"))
    return HandoffService(store, CompositeStaffNotifier(notifiers), settings.handoff_timeout_hours)


@lru_cache
def build_session_summary_service() -> SessionSummaryService:
    settings = get_settings()
    sessions = _session_factory()
    return SessionSummaryService(
        sessions=_conversation_sessions(),
        conversations=PostgresConversationStore(sessions),
        profiles=PostgresProfileStore(sessions),
        summarizer=LLMProfileSummarizer(_llm()),
        summary_max_chars=settings.profile_summary_max_chars,
    )


@lru_cache
def build_session_sweeper() -> SessionSweeper:
    settings = get_settings()
    return SessionSweeper(
        sessions=_conversation_sessions(),
        summaries=build_session_summary_service(),
        idle_seconds=settings.session_ttl_seconds,
        interval_seconds=settings.session_sweep_interval_seconds,
        batch_size=settings.session_sweep_batch_size,
    )


@lru_cache
def build_returning_customer_service() -> ReturningCustomerService:
    settings = get_settings()
    return ReturningCustomerService(
        profiles=PostgresProfileStore(_session_factory()),
        sessions=_conversation_sessions(),
        summaries=build_session_summary_service(),
        summaries_in_context=settings.session_summaries_in_context,
        shown_limit=settings.profile_products_shown_limit,
        summary_wait_seconds=settings.profile_summary_wait_seconds,
    )


@lru_cache
def build_chat_service() -> ChatService:
    settings = get_settings()
    memory, states = build_memory_service(), build_discovery_state_service()
    returning, handoffs = build_returning_customer_service(), build_handoff_service()
    return ChatService(
        agent=build_agent(),
        turns=TurnContextBuilder(memory, states, handoffs, returning),
        recorder=TurnRecorder(memory, states, returning, PostgresFollowUpStore(_session_factory())),
        policy=DiscoveryPolicy(settings.max_discovery_questions, settings.session_products_shown_limit),
        handoffs=handoffs,
        store_url=settings.store_url,
    )


@lru_cache
def build_incoming_message_service() -> IncomingMessageService:
    settings = get_settings()
    gateway = _gateway()
    sender = ReplySender(
        gateway,
        RedisRateLimiter(_redis(), settings.send_rate_limit_per_minute),
        settings.max_bubbles,
        settings.typing_seconds_per_char,
        settings.typing_max_delay_seconds,
    )
    cards = ProductCardFactory(_products(), settings.store_url, settings.store_currency)
    replies = ReplyService(build_chat_service(), gateway, sender, cards)
    debouncer = Debouncer(
        buffer=RedisMessageBuffer(_redis()),
        lock=RedisChatLock(_redis(), settings.lock_ttl_seconds * 1000),
        process=replies.reply,
        quiet_seconds=settings.debounce_seconds,
        lock_wait_seconds=settings.lock_wait_seconds,
        renew_every_seconds=settings.lock_ttl_seconds / LOCK_RENEWALS_PER_TTL,
    )
    handoffs = build_handoff_service()
    recorder = SafeRecorder(build_memory_service())
    return IncomingMessageService(
        # Order matters: cheap structural checks first, the allowlist last.
        filters=[
            GroupFilter(),
            StatusFilter(),
            OwnApiMessageFilter(),
            AllowlistFilter(settings.allowed_number_set),
        ],
        idempotency=RedisIdempotencyStore(_redis(), settings.webhook_dedup_ttl_seconds),
        handlers=HandlerSelector(
            staff=StaffMessageHandler(recorder, handoffs),
            media=MediaMessageHandler(gateway, recorder, handoffs),
            text=TextMessageHandler(gateway, debouncer),
        ),
    )
