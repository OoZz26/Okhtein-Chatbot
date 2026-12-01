# 016 — Conversation sessions in Postgres

**Status:** ✅ Done · **Estimate:** 50 min

## What to build

Today a "session" exists only as a Redis TTL. When the key expires, or Redis is flushed, the discovery state
is gone, because it lives **only** in Redis: stage, profile slots asked, products shown, questions asked.
Messages have no session either, so "what happened in visit 3?" can't be answered without guessing at time gaps.

Make the session a real row. Postgres is the source of truth and Redis is its cache.

**Boundary, one rule only:** a session ends after **24 h without a message** (from anyone). There is no order
signal (orders aren't visible to the bot), and a handoff release continues the same session.

- New table `conversation_sessions` (migration 0002):
  `id UUID PK, chat_id, started_at, last_message_at, ended_at NULL, state JSONB, summary TEXT NULL,
  summarized_at NULL, message_count INT`.
  A partial unique index allows one open session per chat: `(chat_id) WHERE ended_at IS NULL`.
- `messages.session_id`, `handoffs.session_id` and `follow_ups.session_id` (FK, nullable for old rows).
  Index `(session_id, id)` on messages.
- `SessionService.current(chat_id) -> ConversationSession` (services layer, through a
  `ConversationSessionStore` port):
  - Open session idle for less than 24 h → reuse it.
  - Idle longer → close it (`ended_at = last_message_at`) and open a new one with `is_new=True`, which
    drives the "welcome back".
- `MemoryService.record` stamps `session_id` and bumps `last_message_at` / `message_count`. On a Redis miss,
  `context()` rebuilds history from `messages WHERE session_id = current`. No more guessing with
  `last_message_at <= ttl`.
- Discovery state: the session store becomes cache-aside over `conversation_sessions.state`. A save writes
  through; a miss loads from Postgres instead of returning an empty state.
- Backfill (inside migration 0002): group each chat's existing messages into sessions wherever the gap is
  > 24 h (a `LAG(created_at)` window), then set their `session_id`.

## Acceptance criteria

- [x] Two messages 23 h apart share a session; 25 h apart start a new one (unit test with a fake clock)
- [x] Flushing Redis mid-session keeps the history **and** the discovery state (stage, shown products)
- [x] Only one open session per chat can exist (unique index; a concurrent second open re-reads the winner)
- [x] A handoff and its release stay inside the same session
- [x] Every new message row has a `session_id`; old rows are backfilled by the migration
- [x] `ReturningCustomerService` uses `session.is_new` instead of "history is empty"
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): V (Postgres is the truth, Redis a cache, 24 h inactivity ends a session), I (session store behind a port), III.

## Blocked by

- 014 — Alembic migrations
- 015 — Every message saved (so staff messages also keep the session alive)

## Notes

- **Lazy expiry instead of a timer:** the session closes the next time the chat writes, not by a cron at exactly
  24 h. Nothing happens in between, so nothing needs to run in between. 017 adds a sweeper only for summaries.
- **Why `ended_at = last_message_at`** and not "now": the visit really ended at the last message.
- **Race:** two bursts from the same chat could both try to open a session. The partial unique index makes the
  second insert do nothing (`INSERT … ON CONFLICT DO NOTHING`), and it re-reads the winner.
- **Redis key** stays `chat:{id}:session` with the same sliding TTL. It's a cache now, so losing it is harmless.
- **As built:** the Redis cache class is `RedisSessionStateCache` (`get` returns None on a miss). The chat
  service still sees the `SessionStore` port; `DiscoveryStateService` implements it over the session row and
  the cache. `ConversationMemory.current_session()` tells the chat service whether this is the first turn.
- Backfill checked on the dev database: 40/40 messages linked to 5 sessions, counts match, no chat with two
  open sessions.
