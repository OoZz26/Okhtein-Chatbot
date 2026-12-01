<!--
Sync Impact Report
- Version change: (template) → 1.0.0 (first ratification)
- Principles defined: I. Hexagonal Layers; II. One Responsibility per Unit; III. Quality Gate (NON-NEGOTIABLE);
  IV. Friendliness First; V. Never Lose a Message; VI. Privacy and Fail-Closed Security;
  VII. The Customer Never Gets Silence
- Added sections: Technology and Data Constraints; Development Workflow; Governance
- Removed sections: none
- Templates: plan-template.md "Constitution Check" reads these principles at runtime; no template edits needed
- Deferred TODOs: none
-->

# Okhtein WhatsApp Bot Constitution

## Core Principles

### I. Hexagonal Layers

The code is split into four layers: `api → services → domain ← infra`.

- `app/domain` MUST NOT import from `api`, `services`, `infra` or any third-party SDK. It defines models,
  business rules and **ports** (`typing.Protocol`).
- `app/infra` implements ports (Redis, Postgres, OpenAI, WAHA, files). It holds no business rules.
- `app/services` orchestrates use cases through ports only, never through concrete adapters.
- `app/api` is thin: authenticate, parse, call one service, respond. It MUST NOT import from `infra`.
- All wiring lives in the composition root (`app/bootstrap`). No other module builds adapters.

Rationale: every external system (LLM, WhatsApp provider, database) can be swapped or faked without
touching business rules. `tests/unit/test_domain_purity.py` enforces the domain rule.

### II. One Responsibility per Unit

- Each class or module has one reason to change. Transport, security, translation and business rules MUST
  live in separate units. For example, webhook signature checking is a dependency of its own, never part
  of the route that handles messages.
- New behaviour is added by adding a class and registering it (filters, handlers, tools, retrievers), not by
  growing an `if`/`elif` ladder (open/closed).
- Ports stay small (interface segregation). A use case MUST NOT take more than 5 collaborators. More is a
  signal to extract a unit.
- Functions aim for under 25 lines and use intention-revealing names, with no magic numbers (use `Settings`).
- Shared resources (HTTP clients, DB engines, session factories) are created once per app, in the lifespan
  or the composition root, never per call.

Rationale: a mixed-responsibility file breaks for many unrelated reasons and can't be tested in pieces.

### III. Quality Gate (NON-NEGOTIABLE)

- Work is done only when `ruff check`, `ruff format --check`, `mypy app` (strict for `domain` and
  `services`) and `pytest` all pass, and every acceptance criterion of the issue is met.
- Unit tests use fakes of the ports (`tests/fakes.py`, fakeredis), never mocks of internals, and never the
  network.
- Code that touches Postgres or Redis behaviour has an integration test (`pytest -m integration`).
- A refactor MUST keep existing tests passing unchanged, unless a test asserted the very structure being
  removed. Behaviour stays identical.

Rationale: the project is maintained by a small team; the gate is what keeps it safe to change.

### IV. Friendliness First

- The bot MUST sound like a warm, human store assistant: short casual messages, answer first, no pushy
  selling, no repeated products, no gendered address, never offering what it can't do.
- Friendliness is **tested**, not only prompted. Prompt or reply-style changes MUST be followed by the
  conversation evals (`python -m tests.evals.run_conversations`), with all rules passing.

Rationale: friendliness is the client's top requirement for this bot.

### V. Never Lose a Message

- Postgres is the source of truth; Redis is only a cache. Anything that matters for a later visit MUST be
  written to Postgres (write-through), and a Redis miss MUST rebuild from Postgres, never start from empty.
- Every message in a chat is saved with its sender role. That includes customer text, customer media
  (as a placeholder), bot replies, system replies and messages typed by the team from the store phone
  (`staff`).
- A conversation session ends after 24 hours without a message. No other signal ends it.
- The schema changes only through Alembic migrations. No `create_all` or hand-written `ALTER` in app code.

Rationale: the transcript is the business record and the bot's memory; a hole in it means the bot
contradicts what a human promised.

### VI. Privacy and Fail-Closed Security

- Secrets live only in `.env` (never committed, never printed, never logged). Config is read only through
  `Settings`.
- Phone numbers and chat IDs are masked (`mask_chat_id`) in logs, reports and diagrams.
- Security checks fail closed: a missing key disables the endpoint (webhook HMAC, admin key), comparisons
  use `hmac.compare_digest`, and signatures are checked on the raw request bytes.
- The bot only messages numbers in the allowlist when one is configured, and never messages anyone unasked.

Rationale: the bot handles real customers' phone numbers and a store's WhatsApp account.

### VII. The Customer Never Gets Silence

- Background work (webhook handling, replies) MUST NOT raise. Expected failures are logged with a masked
  ID, and the customer gets a holding message instead of silence.
- LLM failures fall back across providers, then degrade gracefully and flag a follow-up for the team.
- Cosmetic steps (blue ticks, typing indicator) MUST never block or fail a reply.

Rationale: an unanswered customer is a lost sale; a failed cosmetic call is not.

## Technology and Data Constraints

- Stack: Python 3.11+, FastAPI, async SQLAlchemy + asyncpg, Postgres 17 with pgvector, Redis 7, WAHA for
  WhatsApp, and an OpenAI-compatible LLM behind the `LLMProvider` port.
- Domain models are dataclasses; Pydantic is used only at the edges (HTTP, LLM structured output, settings).
- Domain errors live in one module (`app/domain/errors.py`); exceptions are never swallowed silently.
- The bot replies in English only for now (prompt v3).
- New third-party dependencies require a stated reason in the issue that introduces them.

## Development Workflow

- Work is planned as numbered issues in `docs/issues/` (vertical slices, demoable on their own) and built
  one issue at a time, in dependency order. Each issue states What to build, Acceptance criteria, Blocked by
  and Notes, and the index table in `docs/issues/README.md` is kept current.
- Before building, the approach is explained and discussed with the project owner (this is also a learning
  project). Code is written when the owner asks for it.
- Commits happen only when the owner asks; history is never rewritten unasked; the owner pushes.
- Each finished issue updates the README or docs it affects (setup steps, architecture, configuration).

## Governance

- This constitution overrides other practice documents. `docs/issues/README.md` (engineering principles) and
  `docs/CODE-REVIEW-GUIDE.md` MUST stay consistent with it.
- Every issue plan and code review checks compliance with these principles. A justified exception is
  written in the issue's Notes, with the reason the simpler compliant option doesn't work.
- Amendments: propose the change and its reason, get the owner's approval, update this file and bump the
  version (semantic versioning). MAJOR means a principle is removed or redefined, MINOR means one is added
  or materially expanded, and PATCH means wording only.

**Version**: 1.0.0 | **Ratified**: 2026-11-30 | **Last Amended**: 2026-11-30
