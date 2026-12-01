# 017 — A summary per session

**Status:** ✅ Done · **Estimate:** 30 min

## What to build

Issue 011 lazily summarises "everything since `summarized_until`" into one profile summary when the customer
comes back. With real sessions (016), the summary belongs to the session:

- When a session closes, its summary is written once into `conversation_sessions.summary` (+ `summarized_at`).
  It is built from that session's messages: user, assistant **and** staff.
- A light sweeper finds sessions idle for more than 24 h, closes them and summarises them. It is an `asyncio`
  task started in the lifespan that runs every 15 min. This way the summary is usually ready **before** the
  customer returns. If it isn't, the welcome-back path summarises within the existing time budget (011).
- The welcome-back context reads the last 3 session summaries (bounded length); `summarized_until` is retired.

## Acceptance criteria

- [x] Closing a session writes exactly one summary for it (idempotent: re-running the sweeper writes nothing new)
- [x] The welcome-back context uses the last session summaries
- [x] If the summariser fails, the session stays closed and unsummarised, and a later sweep retries it
- [x] The sweeper stops cleanly on shutdown
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): V, VII (a failed summary never blocks a reply), II (sweeper is its own unit), III.

## Blocked by

- 016 — Conversation sessions

## Notes

- Bounded work per sweep (e.g. 20 sessions), so a backlog after downtime can't flood the LLM.
- Sessions with fewer than 2 messages are closed without a summary (nothing to learn from).

- **As built:**
  - `SessionSummaryService` writes one session's summary (`summarize(session)`, never raises). `SessionSweeper`
    (`sweep()` plus a `start()`/`stop()` asyncio loop) closes sessions idle for more than 24 h and summarises
    closed, unsummarised ones. Both are their own units; `bootstrap.lifecycle` starts the loop and stops it
    (cancel + await) before the connections close. It sweeps once on start, then every
    `SESSION_SWEEP_INTERVAL_SECONDS` (900), at most `SESSION_SWEEP_BATCH_SIZE` (20) sessions per sweep.
  - **Settled = `summarized_at` is set.** A session with fewer than 2 messages is settled with `summary = NULL`
    (so it is never retried); a failed summariser writes nothing, so the session stays closed and unsummarised
    and a later sweep retries. `save_summary` only updates `WHERE summarized_at IS NULL`, so even a race
    between the sweeper and the welcome-back path writes exactly once.
  - Unsummarised sessions are taken newest first: the returning customers matter most, and one session that
    always fails cannot starve the rest of a batch for long.
  - `ReturningCustomerService` now reads the last 3 summaries (`SESSION_SUMMARIES_IN_CONTEXT`, each bounded by
    `PROFILE_SUMMARY_MAX_CHARS`). On a new session it first summarises that chat's still-unsummarised closed
    sessions inside the old `summary_wait_seconds` budget.
  - `summarized_until` and the rolling `summary` are gone from `LongTermProfile` (slots and products stay).
    Old profile JSON still loads (unknown keys are ignored); the old rolling summary is simply no longer shown.
    No migration was needed.
  - New store methods on `ConversationSessionStore`: `idle_open_sessions`, `unsummarized_closed`,
    `save_summary`, `recent_summaries` (Postgres adapter, in-memory fake and integration tests).
