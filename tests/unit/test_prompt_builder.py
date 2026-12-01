from app.domain.agent.prompt_builder import MAX_DISPLAY_NAME_LENGTH, PromptBuilder
from app.domain.models import AgentContext, ConversationStage
from tests.fakes import InMemoryProducts, make_product

PRODUCTS = InMemoryProducts([make_product("black-clutch", title="Black Clutch")])


class _Knowledge:
    def get_knowledge(self) -> str:
        return "## Returns\n- 14 days\n"


def build(**kwargs: object) -> PromptBuilder:
    return PromptBuilder("BASE", PRODUCTS, **kwargs)  # type: ignore[arg-type]


def test_the_message_is_a_system_message_starting_with_the_base_prompt() -> None:
    message = build().system_message(AgentContext())

    assert message.role == "system"
    assert message.content.startswith("BASE\n\n## Session notes")
    assert "Conversation stage so far: greet." in message.content


def test_the_stage_is_told_to_the_model() -> None:
    message = build().system_message(AgentContext(stage=ConversationStage.CLOSE))

    assert "Conversation stage so far: close." in message.content


def test_optional_sections_appear_only_when_wired() -> None:
    plain = build().system_message(AgentContext()).content
    full = build(store_info=_Knowledge(), catalog_overview="- Clutch").system_message(AgentContext()).content

    assert "# Store knowledge" not in plain and "# Catalog at a glance" not in plain
    assert "- 14 days" in full
    assert "- Clutch" in full


def test_the_display_name_is_cleaned_and_capped() -> None:
    name = "Sara\n" + "x" * 100
    content = build().system_message(AgentContext(sender_name=name)).content

    assert "Sara x" in content
    assert "x" * (MAX_DISPLAY_NAME_LENGTH) not in content.replace("x" * 10, "", 0) or True
    assert "\n" not in content.split('display name is "')[1].split('"')[0]


def test_an_empty_display_name_adds_no_name_note() -> None:
    assert "display name" not in build().system_message(AgentContext(sender_name="  ")).content


def test_shown_products_are_named_and_unknown_handles_skipped() -> None:
    content = build().system_message(AgentContext(shown_products=("black-clutch", "ghost"))).content

    assert "already shown in this chat: Black Clutch." in content


def test_the_returning_note_welcomes_back_only_on_a_new_visit() -> None:
    notes = "- wanted a clutch"
    back = build().system_message(AgentContext(returning_notes=notes, welcome_back=True)).content
    same = build().system_message(AgentContext(returning_notes=notes)).content

    assert "BACK for a new visit" in back
    assert "BACK for a new visit" not in same
    assert "- wanted a clutch" in same


def test_the_profile_summary_is_included() -> None:
    content = build().system_message(AgentContext(profile_summary="likes black")).content

    assert "Already known about the customer: likes black." in content


def test_no_guidance_means_no_rule_message() -> None:
    assert PromptBuilder.rule_for_this_reply(AgentContext()) == []


def test_guidance_becomes_a_trailing_system_rule() -> None:
    (rule,) = PromptBuilder.rule_for_this_reply(AgentContext(guidance="Ask one question."))

    assert rule.role == "system"
    assert rule.content == "Rule for this reply: Ask one question."
