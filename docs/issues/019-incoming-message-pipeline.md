# 019 — Refactor: incoming messages through a filter chain and per-kind handlers

**Status:** ✅ Done · **Estimate:** 30 min

## What to build

`IncomingMessageService.handle` holds every rule in one method:

- The ignore rules (group, status, own API message, allowlist) in a growing `if` ladder
- Idempotency
- Staff takeover
- Blue ticks
- Media replies
- Debouncing

With 015 it would also record staff and media messages. Each new rule means editing this class, which breaks
open/closed.

Split it along two patterns:

- **Chain of Responsibility (filters):** an `InboundFilter` protocol, `reason(message) -> str | None`, with one
  small class per rule: `GroupFilter`, `StatusFilter`, `OwnApiMessageFilter`, `AllowlistFilter`. The service
  receives the list from bootstrap and stops at the first filter that returns a reason.
- **Strategy (handlers):** one handler per kind of message, chosen in one place:
  - `StaffMessageHandler` records the `staff` message and hands the chat to the team.
  - `MediaMessageHandler` records the placeholder and sends the text-only reply when the bot owns the chat.
  - `TextMessageHandler` marks the chat seen and submits to the debouncer.
- `IncomingMessageService` becomes a short coordinator: filters → idempotency → pick a handler → handle,
  with one error boundary.

## Acceptance criteria

- [x] Adding a new ignore rule means adding a class and registering it, with no edit to the service
- [x] Each filter and handler has its own unit test
- [x] All existing `test_incoming_message_service.py` behaviours still pass
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): II (open/closed: new rule = new class), I, III.

## Blocked by

- 015 — Every message saved (the handlers own the new recording)

## Notes

- The filters are pure business rules, so they live in `app/services/inbound/` (no I/O); transport concerns
  (signature) stay in the api/infra layer (018).
- Order matters and is explicit in bootstrap: cheap structural checks first, the allowlist last.

## As built

- `app/services/inbound/filters.py`: `InboundFilter` protocol with `GroupFilter`, `StatusFilter`, `OwnApiMessageFilter`, `AllowlistFilter`.
- `app/services/inbound/handlers.py`: `StaffMessageHandler`, `MediaMessageHandler`, `TextMessageHandler`, and `HandlerSelector`, the single place that picks one (staff if from_me, media if media or blank text, else text).
- `app/services/inbound/recorder.py`: `SafeRecorder`, the shared "record but never fail" helper.
- `IncomingMessageService(filters, idempotency, handlers)` is now a short coordinator with one `OkhteinError` boundary. Filter order is explicit in `app/bootstrap/services.py`.
- `TEXT_ONLY_REPLY` now lives in `app/services/messages.py` (groundwork for 020) and is re-exported from the old module.
- Tests: `tests/unit/test_inbound_pipeline.py` covers every filter, handler, the selector, and "a new filter needs no service edit".
