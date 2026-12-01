# 018 — Refactor: webhook security as its own layer

**Status:** ✅ Done · **Estimate:** 20 min

## What to build

`app/api/webhook.py` does four jobs in one function:

1. Verifies the HMAC signature (security)
2. Parses JSON (transport)
3. Translates the WAHA payload with `map_webhook`, imported straight from `app.infra.whatsapp` (anti-corruption)
4. Schedules the use case (application)

Security mixed into the route means every new inbound route (a future Instagram or Shopify webhook) copies
it, and a test for "bad signature" has to go through the whole handler.

Split it:

- `app/api/security.py` gets a reusable **FastAPI dependency**, `verified_body(...)`. It reads the **raw**
  body once, checks the signature with a `SignatureVerifier`, and returns the bytes. It fails closed with
  401 when the key is missing or the signature is wrong.
- The `SignatureVerifier` class (HMAC-SHA512, `compare_digest`) moves to `app/infra/whatsapp/waha_signature.py`.
  It is WAHA-specific knowledge (header name, algorithm).
- The route keeps only parse → translate → dispatch:
  `async def webhook(body: Annotated[bytes, Depends(verified_body)], ...)`.
- The translation is injected (an `InboundTranslator` callable from bootstrap), so the api layer no longer
  imports infra.

## Acceptance criteria

- [x] The route function has no HMAC code and no infra import
- [x] A bad or missing signature returns 401 before any JSON parsing (test)
- [x] With no key configured, the webhook fails closed (existing behaviour, test kept)
- [x] The verifier has its own unit tests (good, tampered body, wrong key, missing header)
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): II (security separate from handling), VI (fail closed, raw bytes, compare_digest), I (api no longer imports infra), III.

## Blocked by

- None

## Notes

- **Dependency, not middleware:** a per-route dependency scopes verification to the routes that need it and
  reads the raw body only there. A middleware would read every body (health, admin, /chat) and must put the
  bytes back for the route. FastAPI's own docs and vendor SDKs (e.g. SignalWire's
  `make_webhook_validation_dependency`) use the dependency form.
- Verify the **raw bytes**, never re-serialised JSON: re-encoding changes whitespace and key order and breaks the HMAC.
- Replay protection (timestamp window) is a possible follow-up; idempotency by message id already stops
  duplicate processing.
