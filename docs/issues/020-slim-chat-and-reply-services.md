# 020 — Refactor: slimmer ChatService and ReplyService

**Status:** ✅ Done · **Estimate:** 25 min

## What to build

`ChatService.handle_message` takes 8 collaborators and does a dozen steps:

1. Load the discovery state
2. Check the handoff
3. Load history
4. Fetch the returning-customer context
5. Record the user message
6. Run the agent
7. Degrade on LLM errors
8. Pick cards
9. Update and save the state
10. Remember the profile
11. Build links
12. Record the reply and hand off

`ReplyService` then asks `is_handed_off` again before calling it, so each message costs two handoff lookups.
`HOLDING_MESSAGE` is imported by ReplyService from ChatService, a sibling service.

- Extract `TurnContextBuilder`, which loads the session, history and returning context in one place and in
  parallel. It returns a `Turn`.
- Extract `TurnRecorder`, which saves the state, remembers the profile and records the reply.
- `ChatService.handle_message` reads top to bottom as: context → agent → policy → record → maybe hand off.
- `ReplyService` stops checking the handoff itself. `ChatResult.silent` is the single answer, and the typing
  indicator starts only for a chat the bot owns, which ChatService reports through a cheap `owns(chat_id)`
  call that the result reuses.
- Customer-facing texts (`HOLDING_MESSAGE`, `TEXT_ONLY_REPLY`) move to `app/services/messages.py`.

## Acceptance criteria

- [x] One handoff lookup per incoming message (test counts the fake's calls)
- [x] `ChatService.__init__` takes at most 5 collaborators
- [x] No service imports a constant from a sibling service
- [x] All existing chat, reply and handoff tests still pass
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): II (at most 5 collaborators per use case), I, III.

## Blocked by

- 016 — Conversation sessions (the context builder loads the session row)

## As built

- `app/services/turn.py`: `Turn`, `TurnContextBuilder.begin()` (discovery state and handoff lookup in
  parallel, then history and returning context in parallel) and `TurnRecorder` (customer message, state,
  profile, reply, follow-up flag).
- Instead of a separate `owns(chat_id)`, `ChatService.begin()` returns the `Turn`, and `Turn.bot_owns` decides
  typing in ReplyService; `ChatService.answer(turn, ...)` reuses it. `handle_message` = `begin` + `answer`
  (still used by `POST /chat` and the evals).
- `ChatService` collaborators: agent, turns, recorder, policy, handoffs (+ `store_url` config).
- `HOLDING_MESSAGE` and `TEXT_ONLY_REPLY` live in `app/services/messages.py`.
- Test: `test_one_handoff_lookup_per_incoming_message` counts the fake store's `get` calls.
