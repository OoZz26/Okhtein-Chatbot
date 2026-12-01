import json
import logging

import pytest

from app.domain.agent.reply_validator import ReplyValidator
from app.domain.errors import LLMError
from app.domain.models import ConversationStage
from tests.fakes import InMemoryProducts, make_product

validator = ReplyValidator(InMemoryProducts([make_product("black-clutch"), make_product("red-tote")]))


def raw(**fields: object) -> str:
    return json.dumps({"message": "Hi", **fields})


def test_a_plain_reply_passes_through() -> None:
    reply = validator.validate(raw(product_handles=["black-clutch"], stage="recommend"))

    assert reply.message == "Hi"
    assert reply.product_handles == ["black-clutch"]
    assert reply.stage == ConversationStage.RECOMMEND


def test_invalid_json_is_an_llm_error() -> None:
    with pytest.raises(LLMError, match="valid JSON"):
        validator.validate("not json")


@pytest.mark.parametrize("payload", ["[]", '{"message": 3}', "{}"])
def test_a_missing_message_is_an_llm_error(payload: str) -> None:
    with pytest.raises(LLMError, match="message"):
        validator.validate(payload)


def test_urls_are_removed_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        reply = validator.validate(raw(message="See https://evil.example/x now"))

    assert "http" not in reply.message
    assert "Removed URL" in caplog.text


def test_unknown_and_duplicate_handles_are_dropped(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        reply = validator.validate(raw(product_handles=["red-tote", "ghost", "red-tote", 5]))

    assert reply.product_handles == ["red-tote"]
    assert "ghost" in caplog.text


def test_non_list_handles_mean_no_handles() -> None:
    assert validator.validate(raw(product_handles="black-clutch")).product_handles == []


def test_an_unknown_stage_becomes_none() -> None:
    assert validator.validate(raw(stage="dancing")).stage is None
    assert validator.validate(raw()).stage is None


def test_empty_profile_updates_are_dropped() -> None:
    reply = validator.validate(raw(profile_updates={"color": "black", "budget": "  ", "x": 3}))

    assert reply.profile_updates == {"color": "black"}


def test_handoff_fields_are_stripped() -> None:
    reply = validator.validate(raw(handoff_reason=" angry ", handoff_summary=None))

    assert reply.handoff_reason == "angry"
    assert reply.handoff_summary == ""


def test_the_message_is_humanized() -> None:
    reply = validator.validate(raw(message="Hello — world"))

    assert "—" not in reply.message
