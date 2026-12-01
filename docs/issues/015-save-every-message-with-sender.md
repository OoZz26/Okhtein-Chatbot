# 015 — Every message is saved, with who sent it

**Status:** ✅ Done · **Estimate:** 30 min

## What to build

Today only two kinds of message reach the `messages` table: the customer's text (`user`) and the bot's
reply (`assistant`). Three kinds are lost:

| Lost today | Where it is dropped |
|---|---|
| A **team member** typing from the store phone | `IncomingMessageService.handle` sees `from_me`, calls `staff_took_over`, returns |
| A customer's **photo / voice note / sticker** | `_answer_without_reading` replies and saves nothing |
| The bot's **"I can only read text"** reply | sent straight through the gateway, never recorded |

So after a handoff the transcript has a hole exactly where the human sold something. When the chat comes
back to the bot, it has no idea what the team promised.

Save every message with its sender role:

- `Role` gains `"staff"` (domain). `messages.role` already fits it (`String(16)`).
- Staff text from the phone (`from_me` and `from_phone`) → recorded as `ChatMessage("staff", text)`.
  `staff_took_over` still runs, so the handoff behaviour stays.
- Customer media → a `user` row with a placeholder: `[customer sent a photo]`, `[customer sent a voice note]`,
  `[customer sent a sticker]`, `[customer sent a file]`. The mapper exposes the media kind.
- `TEXT_ONLY_REPLY` → an `assistant` row.
- The LLM never sees a role it doesn't know. The provider adapter sends `staff` messages as `assistant`
  with the prefix `[Team member]: `. The system prompt tells the bot to stay consistent with what the team
  said and never to copy the prefix.

## Acceptance criteria

- [x] A message typed on the store phone is saved with role `staff` (unit test with fakes)
- [x] A photo from a customer is saved as `[customer sent a photo]` with role `user`
- [x] The text-only reply is saved with role `assistant`
- [x] When the chat goes back to the bot, the LLM receives the staff messages as `[Team member]: …`
- [x] The bot's own API messages are still ignored (no duplicates: ChatService already records them)
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): V (every message saved with its sender role), IV (the bot stays consistent with what the team said), III.

## Blocked by

- None (works on the current schema; 016 adds `session_id` to the same rows)

## Notes

- **Why `staff` and not `assistant`:** the role answers "who typed it". Analytics (how much did the bot sell
  vs. the team), the session summary and the handoff audit all need to tell them apart. Chat platforms with
  human takeover (Intercom, Zendesk, Chatwoot) store the human agent as its own sender type for the same reason.
- **Media content isn't stored**, only a placeholder. The bot can't read it yet; storing images belongs to a
  later "understand photos" slice.
- **Duplicates:** WAHA sends `message.any` for our own API messages too. Those have `from_phone = False` and
  stay ignored.
