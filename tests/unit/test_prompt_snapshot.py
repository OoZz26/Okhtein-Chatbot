"""The prompt is the product: these snapshots pin the exact bytes sent to the model.

Regenerate a snapshot only on purpose: set UPDATE_SNAPSHOTS=1 and re-run, then review the diff.
"""

import json
import os
from pathlib import Path

import pytest

from app.domain.agent.sales_agent import SalesAgent
from app.domain.models import AgentContext, ConversationStage, LLMResponse
from app.domain.tools.base import ToolRegistry
from tests.fakes import FakeLLM, InMemoryProducts, make_product

SNAPSHOTS = Path(__file__).parent / "snapshots"
PRODUCTS = InMemoryProducts(
    [make_product("black-clutch", title="Black Clutch"), make_product("red-tote", title="Red Tote")]
)


class _Knowledge:
    def get_knowledge(self) -> str:
        return "## Returns\n- 14 days\n\n## TODO for the store owner\n- Shipping fees:\n"


CASES: dict[str, AgentContext] = {
    "new_customer": AgentContext(sender_name="  Sara\x00 ", guidance="Ask at most one question."),
    "returning_customer": AgentContext(
        sender_name="Mona",
        stage=ConversationStage.DISCOVER,
        profile_summary="likes black, budget 2000",
        returning_notes="- wanted a black clutch",
        welcome_back=True,
    ),
    "shown_products": AgentContext(
        stage=ConversationStage.RECOMMEND,
        shown_products=("black-clutch", "red-tote", "gone"),
        returning_notes="- prefers small bags",
    ),
}


async def _first_call(context: AgentContext) -> str:
    llm = FakeLLM([LLMResponse(json.dumps({"message": "ok", "product_handles": []}))])
    agent = SalesAgent(
        llm,
        ToolRegistry([]),
        PRODUCTS,
        "BASE PROMPT",
        3,
        store_info=_Knowledge(),
        catalog_overview="- Clutch: 1500 EGP",
    )
    await agent.respond("hello", context=context)
    return "\n=====\n".join(f"[{m.role}]\n{m.content}" for m in llm.calls[0])


@pytest.mark.parametrize("name", CASES)
async def test_prompt_matches_snapshot(name: str) -> None:
    actual = await _first_call(CASES[name])
    path = SNAPSHOTS / f"{name}.txt"
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.write_text(actual, encoding="utf-8", newline="")
    assert actual == path.read_text(encoding="utf-8")
