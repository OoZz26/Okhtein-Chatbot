# 014 — Database migrations with Alembic (prefactor)

**Status:** ✅ Done · **Estimate:** 25 min

## What to build

Today the schema is created by `Base.metadata.create_all` at startup, plus a hand-written
`ALTER TABLE customers ADD COLUMN IF NOT EXISTS profile` in `app/infra/db/session.py`.
`create_all` never alters a table that already exists. Every column we add from now on (sessions,
`session_id`, …) would need another hand-written `ALTER`. That doesn't scale and can't be rolled back.

Add **Alembic** with the async template (`alembic init -t async`). Migrations become the only way the
schema changes:

- `migrations/env.py` reads the URL from `Settings` (never from `alembic.ini`, so no secret lands in git).
  It uses `target_metadata = Base.metadata`, so `--autogenerate` works.
- Migration `0001_baseline` creates today's tables exactly as they are: customers (+ profile), messages,
  follow_ups and handoffs. A fresh database and the existing database end up identical. The pgvector
  table keeps its own idempotent setup (`ensure_vector_support`).
- Startup runs `alembic upgrade head` from a worker thread. Alembic is synchronous and must not run
  inside the running event loop. `create_tables` and the hand-written `ALTER` are deleted.
- A database that already has the tables but no `alembic_version` is stamped as `0001` automatically.
  It is never re-created.

## Acceptance criteria

- [x] `alembic upgrade head` on an empty database creates every table the app uses
- [x] On the existing dev database, startup stamps `0001` and changes nothing
- [x] `create_tables` and the `ALTER TABLE … IF NOT EXISTS` are gone; startup runs the migrations
- [x] The database URL comes only from `Settings`; `alembic.ini` holds no credentials
- [x] README explains `alembic revision --autogenerate -m "…"` and `alembic upgrade head`
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): V (schema only through Alembic), III.

## Blocked by

- None (prefactor for 016)

## Notes

- **Why Alembic and not more `IF NOT EXISTS`:** migrations are versioned, ordered, reviewable in git and
  reversible (`downgrade`). `create_all` is fine for throwaway test databases and nothing else.
- **Async:** Alembic has no async API. The async template opens an async engine and hands the synchronous
  migration function to `connection.run_sync(...)`, with a `NullPool` (no pooling for a one-off run).
  Source: Alembic cookbook, "Using Asyncio with Alembic".
