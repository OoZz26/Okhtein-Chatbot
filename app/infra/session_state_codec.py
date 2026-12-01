"""SessionState <-> plain dict, shared by the Redis cache and the Postgres session row."""

from typing import Any

from app.domain.discovery import CustomerProfile, SessionState
from app.domain.models import ConversationStage


def encode(state: SessionState) -> dict[str, Any]:
    return {
        "stage": state.stage.value,
        "profile": state.profile.known(),
        "questions_asked": state.questions_asked,
        "shown_products": list(state.shown_products),
        "awaiting_answer": state.awaiting_answer,
        "dodged_questions": state.dodged_questions,
        "greet_turns": state.greet_turns,
    }


def decode(data: dict[str, Any]) -> SessionState:
    """Tolerant of fields added later: a state saved by an older version still loads."""
    return SessionState(
        stage=ConversationStage(data.get("stage", ConversationStage.GREET.value)),
        profile=CustomerProfile().apply(data.get("profile", {})),
        questions_asked=int(data.get("questions_asked", 0)),
        shown_products=tuple(data.get("shown_products", ())),
        awaiting_answer=bool(data.get("awaiting_answer", False)),
        dodged_questions=int(data.get("dodged_questions", 0)),
        greet_turns=int(data.get("greet_turns", 0)),
    )
