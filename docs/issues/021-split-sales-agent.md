# 021 — Refactor: SalesAgent split into prompt, tool loop and reply validation

**Status:** ✅ Done · **Estimate:** 25 min

## What to build

`app/domain/agent/sales_agent.py` (~240 lines) has three reasons to change:

| Responsibility | Methods today |
|---|---|
| Building the prompt | `_system_message`, catalog / knowledge / shown / returning notes, `_rule_for_this_reply` |
| Running the tool loop | `respond`, `_run_tools`, `_mark_shown` |
| Cleaning the model's answer | `_validate` (strip URLs, humanize, known handles, stage, profile updates) |

Prompt tweaks are the most frequent change in this project, and today each one touches the class that runs
the tool loop.

- `PromptBuilder` (domain) → `system_message(context) -> ChatMessage`
- `ReplyValidator` (domain) → `validate(raw, known_handles) -> AgentReply`
- `SalesAgent` keeps only the loop and depends on the two (constructor injection, defaults for tests)

## Acceptance criteria

- [x] Each class has one reason to change and its own unit tests
- [x] `test_sales_agent.py` passes unchanged (behaviour identical)
- [x] The system prompt text is byte-identical before and after (snapshot test)
- [x] ruff, mypy --strict and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): II (one reason to change), IV (prompt byte-identical, evals after), III.

## Blocked by

- None
