"""Reusable guard for signed inbound webhooks: verify the raw bytes before anything parses them."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.bootstrap import build_webhook_verifier
from app.domain.ports import WebhookVerifier


def get_webhook_verifier() -> WebhookVerifier:
    """FastAPI dependency. Tests replace it through `app.dependency_overrides`."""
    return build_webhook_verifier()


async def verified_body(
    request: Request,
    verifier: Annotated[WebhookVerifier, Depends(get_webhook_verifier)],
) -> bytes:
    """Return the raw request body, or raise 401 (also when no key is configured: fail closed)."""
    body = await request.body()
    if not verifier.verify(body, request.headers.get(verifier.header_name)):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    return body
