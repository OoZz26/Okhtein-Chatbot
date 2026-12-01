"""LLM wiring: the provider fallback chain and the embedder."""

import logging
from collections.abc import Callable
from functools import lru_cache

from app.core.config import Settings, get_settings
from app.domain.errors import ConfigurationError
from app.domain.llm.fallback_chain import FallbackLLMProvider, ProviderSlot
from app.domain.ports import LLMProvider
from app.infra.llm.openai_embedder import OpenAIEmbedder
from app.infra.llm.openai_provider import OpenAICompatibleProvider
from app.infra.loadtest.fakes import FakeLatencyLLM

logger = logging.getLogger(__name__)


def _openai(settings: Settings) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        settings.openai_api_key,
        settings.openai_model,
        settings.llm_timeout_seconds,
        reasoning_effort=settings.openai_reasoning_effort,
    )


def _openrouter(settings: Settings) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        settings.openrouter_api_key,
        settings.openrouter_model,
        settings.llm_timeout_seconds,
        base_url=settings.openrouter_base_url,
        headers={"X-Title": "Okhtein WhatsApp Assistant"},
    )


def build_llm(settings: Settings) -> LLMProvider:
    """The provider chain, in the configured order. Providers without an API key are skipped."""
    if settings.load_test_mode:
        return FakeLatencyLLM()
    factories: dict[str, tuple[str, Callable[[Settings], OpenAICompatibleProvider]]] = {
        "openai": (settings.openai_api_key, _openai),
        "openrouter": (settings.openrouter_api_key, _openrouter),
    }
    slots = []
    for name in (n.strip() for n in settings.llm_provider_order.split(",") if n.strip()):
        if name not in factories:
            raise ConfigurationError(f"Unknown provider {name!r} in LLM_PROVIDER_ORDER")
        api_key, factory = factories[name]
        if api_key:
            slots.append(ProviderSlot(name, factory(settings)))
        else:
            logger.warning("LLM provider %s is in LLM_PROVIDER_ORDER but has no API key; skipping it", name)
    if not slots:
        raise ConfigurationError(
            "No LLM provider has an API key; set OPENAI_API_KEY and/or OPENROUTER_API_KEY"
        )
    return FallbackLLMProvider(slots, settings.llm_max_retries, settings.llm_retry_base_delay_seconds)


@lru_cache
def _llm() -> LLMProvider:
    """ONE provider chain for the whole app (agent and summariser share its HTTP clients)."""
    return build_llm(get_settings())


def build_embedder(settings: Settings) -> OpenAIEmbedder:
    return OpenAIEmbedder(
        settings.openai_api_key,
        settings.embedding_model,
        settings.llm_timeout_seconds,
        settings.embedding_batch_size,
    )
