# Okhtein WhatsApp Bot — Issue Backlog

The bot is built as **vertical slices (tracer bullets)**: every issue cuts through all layers
(WhatsApp/HTTP → service → agent → retrieval → storage → tests) in a thin form and is
**demoable on its own**. Early slices are crude but end-to-end; later slices make one part smarter.

- Issues: this folder, one markdown file per slice.
- Build prompts: [`../prompts/`](../prompts/) — paste the matching prompt into a new Claude Code
  session (or this one) to implement an issue. Shared rules live in
  [`../prompts/_common.md`](../prompts/_common.md).
- An issue is **done** only when every acceptance criterion passes and `ruff`, `mypy` and
  `pytest` are green.

## Slices

| # | Slice | Blocked by | Est. | Status |
|---|---|---|---|---|
| 001 | [Project foundation (prefactor)](001-project-setup.md) | — | 20m | ✅ Done |
| 002 | [Tracer bullet: chat over HTTP returns a real product link](002-tracer-http-chat.md) | 001 | 35m | ✅ Done |
| 003 | [Tracer bullet over WhatsApp](003-tracer-whatsapp.md) | 002 | 30m | ✅ Done |
| 004 | [Bot remembers the conversation](004-conversation-memory.md) | 002 | 30m | ✅ Done |
| 005 | [Discovery & friendliness ("Nour")](005-discovery-friendliness.md) | 004 | 45m | ✅ Done |
| 006 | [Smarter matching (hybrid retrieval with pgvector)](006-hybrid-retrieval.md) | 002 | 40m | ✅ Done |
| 007 | [Store FAQ answers](007-store-faq.md) | 002 | 10m | ✅ Done |
| 008 | [Human-like WhatsApp experience](008-human-like-whatsapp.md) | 003, 004 | 30m | ✅ Done ⏳ |
| 009 | [Resilience: LLM fallback & graceful failure](009-resilience.md) | 002 | 20m | ✅ Done ⏳ |
| 010 | [Human handoff](010-human-handoff.md) | 003, 004 | 20m | ✅ Done ⏳ |
| 011 | [Returning customer](011-returning-customer.md) | 005 | 15m | ✅ Done |
| 012 | [Load test](012-load-test.md) | 008 | 20m | ✅ Done |
| 013 | [README & demo](013-readme-demo.md) | all | 10m | ✅ Done ⏳ |

### Phase 2: sessions, full transcript, and refactoring from the code review

| # | Slice | Blocked by | Est. | Status |
|---|---|---|---|---|
| 014 | [Database migrations with Alembic (prefactor)](014-alembic-migrations.md) | — | 25m | ✅ Done |
| 015 | [Every message is saved, with who sent it](015-save-every-message-with-sender.md) | — | 30m | ✅ Done |
| 016 | [Conversation sessions in Postgres (24 h inactivity)](016-conversation-sessions.md) | 014, 015 | 50m | ✅ Done |
| 017 | [A summary per session](017-session-summaries.md) | 016 | 30m | ✅ Done |
| 018 | [Refactor: webhook security as its own layer](018-webhook-security-separated.md) | — | 20m | ✅ Done |
| 019 | [Refactor: incoming-message filter chain and handlers](019-incoming-message-pipeline.md) | 015 | 30m | ✅ Done |
| 020 | [Refactor: slimmer ChatService and ReplyService](020-slim-chat-and-reply-services.md) | 016 | 25m | ✅ Done |
| 021 | [Refactor: SalesAgent split into prompt, loop and validation](021-split-sales-agent.md) | — | 25m | ✅ Done |
| 022 | [Refactor: shared connections and a split composition root](022-infra-and-wiring-hygiene.md) | — | 25m | ✅ Done |
| 023 | [Products we don't sell: say so, don't push a random piece](023-products-we-dont-sell.md) | — | 20m | ✅ Done |

Statuses: ⚪ Todo · 🟡 Ready · 🔵 In progress · ✅ Done · ⏳ done in code, a manual phone/`.env` check is still pending (see [`../morning-checklist.md`](../morning-checklist.md))

**Critical path:** 001 → 002 → 003 gives a working WhatsApp bot in ~1h15. After that 004, 006,
007 and 009 only need 002 and can go in any order. If time runs out, drop from the bottom:
011, then the image cards in 008.

```
001 ─► 002 ─┬─► 003 ─┬─► 008 ─► 012
            │        └─► 010
            ├─► 004 ─┬─► 005 ─► 011
            │        ├─► 008
            │        └─► 010
            ├─► 006
            ├─► 007
            └─► 009                    013 after all
```

Phase 2:
```
014 ─┐
015 ─┴─► 016 ─┬─► 017
015 ─► 019     └─► 020
018, 021, 022: independent, any time
```

## Engineering principles (apply to every slice)

The binding version of these rules is the project constitution, [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md)
(managed with [Spec Kit](https://github.com/github/spec-kit), `/speckit-constitution`). Every issue from 014 on has a
**Constitution check** section naming the principles it serves. The summary below must stay consistent with it.

### Layers and the dependency rule
```
api  ──►  services  ──►  domain  ◄──  infra
(HTTP,    (use cases)    (business     (Redis, Postgres,
 webhook)                 rules+ports)  OpenAI, WAHA, files)
```
- **domain** — models, agent logic, retrieval, tools, prompts. Imports **nothing** from infra,
  api or third-party SDKs. Defines **ports** (`typing.Protocol`): `LLMProvider`,
  `ProductRepository`, `ChatHistoryStore`, `MessagingGateway`, `Embedder`, ...
- **infra** — adapters that implement the ports: `OpenAIProvider`, `RedisHistoryStore`,
  `WahaGateway`, `JsonProductRepository`, ...
- **services** — orchestrate use cases ("handle an incoming message") through ports only.
- **api** — thin: parse, call a service, respond. No business logic.
- **Composition root** — all wiring in one place (`app/bootstrap.py` + FastAPI `Depends`).

### SOLID in this project
| Principle | Here |
|---|---|
| **S**ingle responsibility | `WahaGateway` only talks to WAHA; `Debouncer` only debounces |
| **O**pen/closed | New LLM tool or retriever = new class registered, not a new `elif` |
| **L**iskov substitution | `FakeLLM` and `OpenAIProvider` are interchangeable wherever `LLMProvider` is expected |
| **I**nterface segregation | Small ports: reading products is separate from anything that writes |
| **D**ependency inversion | Services depend on `ChatHistoryStore`, never on `redis.Redis` |

### Clean code rules
- Type hints everywhere; `mypy --strict` for `app/domain` and `app/services`.
- Small functions (aim < 25 lines), intention-revealing names, no magic numbers (use `Settings`).
- No global mutable state; config only via `Settings` (pydantic-settings, `.env`).
- Domain exceptions in one module; never swallow exceptions silently.
- Pydantic at the edges (API, LLM structured output); dataclasses inside the domain.
- `logging`, never `print`, inside `app/`. Never log secrets; mask phone numbers.
- Prompts are versioned text files, not giant inline strings.
- Every behaviour has a test; tests use **fakes of ports**, not mocks of internals.
- `ruff` formats and lints; formatting is not up for debate.
