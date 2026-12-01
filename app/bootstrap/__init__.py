"""Composition root: the ONE place where concrete classes are chosen and wired together.

One module per area (storage, llm, retrieval, whatsapp, services); this package re-exports the public names.
Dependency direction: services -> retrieval/whatsapp -> llm/storage (no cycles).
"""

from app.bootstrap.lifecycle import shutdown, startup
from app.bootstrap.llm import build_embedder, build_llm
from app.bootstrap.retrieval import build_retriever
from app.bootstrap.services import (
    build_agent,
    build_chat_service,
    build_handoff_service,
    build_incoming_message_service,
    build_memory_service,
    build_returning_customer_service,
)
from app.bootstrap.storage import close_storage, init_storage
from app.bootstrap.whatsapp import (
    build_inbound_translator,
    build_recording_gateway,
    build_webhook_verifier,
    close_http_client,
)

__all__ = [
    "build_agent",
    "build_chat_service",
    "build_embedder",
    "build_handoff_service",
    "build_inbound_translator",
    "build_incoming_message_service",
    "build_llm",
    "build_memory_service",
    "build_recording_gateway",
    "build_retriever",
    "build_returning_customer_service",
    "build_webhook_verifier",
    "close_http_client",
    "close_storage",
    "init_storage",
    "shutdown",
    "startup",
]
