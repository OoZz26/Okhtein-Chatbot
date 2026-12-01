"""POST /webhook: receives WAHA events. Parse, translate, acknowledge at once, process in the background."""

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.api.security import verified_body
from app.bootstrap import build_inbound_translator, build_incoming_message_service
from app.domain.ports import InboundTranslator
from app.services.incoming_message_service import IncomingMessageService

logger = logging.getLogger(__name__)
router = APIRouter()


def get_incoming_message_service() -> IncomingMessageService:
    """FastAPI dependency. Tests replace it through `app.dependency_overrides`."""
    return build_incoming_message_service()


def get_inbound_translator() -> InboundTranslator:
    """FastAPI dependency. Tests replace it through `app.dependency_overrides`."""
    return build_inbound_translator()


@router.post("/webhook")
async def webhook(
    body: Annotated[bytes, Depends(verified_body)],
    background_tasks: BackgroundTasks,
    service: Annotated[IncomingMessageService, Depends(get_incoming_message_service)],
    translate: Annotated[InboundTranslator, Depends(get_inbound_translator)],
) -> dict[str, str]:
    try:
        event: Any = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Body is not valid JSON") from exc
    message = translate(event) if isinstance(event, dict) else None
    if message is None:
        return {"status": "ignored"}
    background_tasks.add_task(service.handle, message)
    return {"status": "accepted"}
