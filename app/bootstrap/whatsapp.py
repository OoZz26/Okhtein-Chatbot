"""WhatsApp wiring: the shared WAHA HTTP client, the gateway, and the inbound webhook pieces."""

from functools import lru_cache

import httpx

from app.core.config import get_settings
from app.domain.ports import InboundTranslator, MessagingGateway, WebhookVerifier
from app.infra.loadtest.fakes import RecordingGateway
from app.infra.whatsapp.waha_gateway import WahaGateway
from app.infra.whatsapp.waha_mapper import map_webhook
from app.infra.whatsapp.waha_signature import WahaSignatureVerifier


@lru_cache
def _http_client() -> httpx.AsyncClient:
    """ONE connection pool for all WAHA calls. First used inside the running app, never at import time."""
    return httpx.AsyncClient(timeout=get_settings().waha_timeout_seconds)


async def close_http_client() -> None:
    """Shutdown hook: close the shared client, if it was ever created."""
    if _http_client.cache_info().currsize:
        await _http_client().aclose()
        _http_client.cache_clear()


@lru_cache
def build_recording_gateway() -> RecordingGateway:
    """Load-test mode only: a gateway that records instead of sending."""
    return RecordingGateway()


@lru_cache
def _gateway() -> MessagingGateway:
    settings = get_settings()
    if settings.load_test_mode:
        return build_recording_gateway()
    return WahaGateway(
        settings.waha_url,
        settings.waha_api_key,
        settings.waha_session,
        settings.waha_timeout_seconds,
        _http_client(),
    )


def build_webhook_verifier() -> WebhookVerifier:
    return WahaSignatureVerifier(get_settings().waha_webhook_hmac_key)


def build_inbound_translator() -> InboundTranslator:
    return map_webhook
