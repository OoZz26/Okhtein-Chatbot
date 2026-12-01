# 022 — Refactor: shared connections and a split composition root

**Status:** ✅ Done · **Estimate:** 25 min

## What to build

Three findings from the review:

1. **`WahaGateway._post` opens a new `httpx.AsyncClient` for every call.** Every message, typing indicator
   and seen-tick pays a fresh TCP handshake, and no connection pool is reused. Fix: one `AsyncClient` per app,
   created in the lifespan, injected into the gateway and closed on shutdown.
2. **`create_session_factory(_engine())` is called in 6 places** in `bootstrap.py`. Fix: one cached
   `_session_factory()`.
3. **`bootstrap.py` is ~300 lines** wiring storage, LLM, retrieval, WhatsApp and services together. Fix: split it
   into a package with one module per area (`bootstrap/storage.py`, `llm.py`, `retrieval.py`, `whatsapp.py`,
   `services.py`). The public `build_*` functions keep their names, so the api layer and tests don't change.

## Acceptance criteria

- [x] WAHA calls reuse one client (test: the gateway is built with an injected client)
- [x] The client is closed on shutdown
- [x] One session factory instance in the whole app
- [x] `from app.bootstrap import build_chat_service` (and the other `build_*`) still works
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): II (shared resources created once per app), I (composition root split by area), III.

## Blocked by

- None

## Notes

- Keep the client inside one event loop: created in the lifespan, not at import time. A module-level client
  breaks with "Event loop is closed" in tests (httpx discussion #3163).
