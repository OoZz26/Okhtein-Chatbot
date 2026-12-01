# Code review guide

A complete path through the code for someone who wants to **understand every part and review it**. It tells
you what to read, in which order, what each file is responsible for, the exact functions that matter, and the
questions a senior reviewer asks at each step.

- New to the project? Read [`READING-GUIDE.md`](READING-GUIDE.md) Part 2 first (why each decision was made).
- Budget: about **8 to 10 hours** for everything, spread over 4 sessions. Each session ends with exercises.
- The app is about 4,100 lines in 83 files; the tests and load tests are about 5,600 lines. Most files are under 100 lines.

---

## Session 0: get ready (30 minutes)

### 0.1 Tools

Open the project in VS Code (or PyCharm) so you can **Ctrl+click** a name to jump to its definition and
**Shift+F12** to find every place that uses it. This is the single most useful review skill: never guess what
a function does, jump to it.

### 0.2 Run the checks once

```bash
.venv/Scripts/python -m pytest tests -q -p no:cacheprovider
```

```bash
.venv/Scripts/ruff check app tests loadtests
```

```bash
.venv/Scripts/mypy app
```

All three must be green before you review. If something fails, that is your first finding.

### 0.3 Learn the vocabulary (the 12 words you will meet everywhere)

| Word | Meaning in this project |
|---|---|
| **chat_id** | A WhatsApp conversation id, like `201001234567@c.us` (a person) or `...@lid` (a hidden-number id). |
| **handle** | A product's unique id from the store, like `the-mini-bag-black`. Links are built from it. |
| **port** | An interface (a Python `Protocol`) the business code needs: "something that can send a WhatsApp message". |
| **adapter** | A real implementation of a port: `WahaGateway` sends through WAHA, `RedisChatLock` locks in Redis. |
| **fake** | A test implementation of a port that keeps everything in memory (`tests/fakes.py`). |
| **burst** | Several messages a customer sends quickly ("hi" / "I want a bag" / "black"). |
| **debounce** | Wait until the customer stops typing (4 s of quiet), then answer the whole burst once. |
| **stage** | Where the conversation is: `greet → discover → recommend → refine → close`. |
| **profile slot** | One thing learned about the customer: for whom, occasion, category, style, colour, practicality, budget. |
| **handoff** | A person takes the chat over; the bot goes silent until released or 12 h pass. |
| **guidance** | The "Rule for this reply" that code computes each turn and puts after the customer's message. |
| **degraded** | Every LLM failed: the customer gets a polite holding message and the chat is flagged for the team. |

---

## Session 1: the map (1.5 hours)

Goal: be able to draw the system on paper from memory.

### 1.1 Read the README top to bottom

[`README.md`](../README.md). Stop at the two diagrams ("Architecture" and "One message end to end") and redraw
them by hand. Do not continue until you can.

### 1.2 The layer rule

```
app/api        HTTP in and out. Thin: parse, call one service, return.
app/services   Use cases: the order of steps for one job ("answer a message").
app/domain     Business rules and interfaces. Imports NOTHING from api, services, infra, FastAPI, Redis, SQL.
app/infra      Adapters: Redis, Postgres, OpenAI, WAHA, files.
app/core       Settings, logging, privacy masking, clock. Used by everyone.
app/bootstrap  The only package that creates real objects and plugs adapters into services.
```

Dependencies point inward: `api → services → domain ← infra`. Open
`tests/unit/test_domain_purity.py`: it fails the build if anyone breaks this rule. Read it now; it is 33 lines.

**Why it matters for review:** when you see a domain file import `redis` or `fastapi`, that is a design bug,
not a style nit.

### 1.3 The interfaces first: `app/domain/ports.py` and `app/domain/models.py`

Read both completely (about 350 lines). These are the contracts; everything else implements or uses them.

In `ports.py`, list the 19 ports on paper and group them:

| Group | Ports |
|---|---|
| Talking to the customer | `MessagingGateway`, `RateLimiter`, `IdempotencyStore` |
| Bursts and order | `MessageBuffer`, `ChatLock` |
| Memory | `ShortTermMemory`, `ConversationStore`, `ConversationMemory`, `SessionStore`, `LongTermProfileStore`, `ProfileSummarizer` |
| Thinking | `LLMProvider`, `ProductRepository`, `StoreInfoSource`, `Embedder`, `VectorIndex` |
| People | `HandoffStore`, `StaffNotifier`, `FollowUpStore` |

In `models.py`, notice that almost every class is `@dataclass(frozen=True)` (only `AgentReply` is not). Immutable data means a function cannot
change something behind your back; new state is always a new object. Remember this when you read
`DiscoveryPolicy.update`.

Then read `app/domain/errors.py` (41 lines). The error tree is a design decision:

```
OkhteinError
├── LLMError
│   ├── TransientLLMError      retry it (timeout, 429, 5xx)
│   ├── PermanentLLMError      don't retry, try the next provider (bad key, bad request)
│   └── AllProvidersFailedError
├── MessagingError             WAHA failed
├── ConfigurationError         bad settings: refuse to start
├── InvalidTransitionError     illegal handoff move
└── RetrievalError             vector search unavailable: fall back to keyword
```

Services catch `OkhteinError` (expected failures) separately from `Exception` (bugs, database down).

### 1.4 Configuration: `app/core/config.py`

Every tunable value is here, with its default. Skim it and note the numbers you will see again:
debounce 4 s, history 20 messages, session 24 h, 5 discovery questions, lock 120 s, 60 sends per minute,
handoff 12 h, 2 tool rounds. Settings are the **only** place that reads environment variables.

### Session 1 exercises

1. Without looking, write the 6 folders of `app/` and what each may import.
2. Pick `ChatLock` in `ports.py`. Find its real adapter (`app/infra/cache/redis_lock.py`) and its fake
   (`tests/fakes.py`). Compare them: the fake is what the tests believe Redis does.
3. Find where `debounce_seconds` is used (Shift+F12 on it). You should land in `app/bootstrap/services.py`.

---

## Session 2: follow one message (3 hours)

Goal: trace a real customer message from WhatsApp to the reply, line by line. This is the core of the review.

Keep this picture open:

```
WAHA ──POST /webhook──▶ webhook.py ──background──▶ IncomingMessageService.handle
                                                     │ filter, dedupe, staff check
                                                     ▼
                                                 Debouncer.submit ──(4 s quiet, lock)──▶ ReplyService.reply
                                                                                          │ typing on
                                                                                          ▼
                                                                                      ChatService.handle_message
                                                                                          │ handoff? history,
                                                                                          │ returning customer,
                                                                                          │ rule for this reply
                                                                                          ▼
                                                                                      SalesAgent.respond
                                                                                          │ LLM + search tool
                                                                                          ▼
                                                                                      DiscoveryPolicy.update
                                                                                          ▼
                                                                                      ReplySender.send
                                                                                        bubbles, then cards
```

### Step 1. `app/main.py` (61 lines)

`create_app` builds FastAPI, registers routers and two error handlers. Note:

- `load_test_mode` adds the debug router only when fakes are wired.
- `_misconfigured` logs the details and returns a generic message (callers must not see settings or paths).

### Step 2. `app/api/webhook.py` and `app/api/security.py`

Read `verified_body` in `security.py` first, then `webhook`. The signature check is a FastAPI dependency of
the webhook route (issue 018); `WahaSignatureVerifier` (`app/infra/whatsapp/waha_signature.py`) does the math
behind the `WebhookVerifier` port, so the api layer imports no infra.

- The HMAC-SHA512 is computed over the **raw body bytes**, before JSON parsing. Parsing first and
  re-serialising would change the bytes and break the signature.
- No key configured means **reject everything** (fail closed).
- It answers WAHA at once and pushes the work to `BackgroundTasks`, because WAHA retries slow webhooks and
  retries cause duplicate replies.

Also read `app/infra/whatsapp/waha_mapper.py` (42 lines): it turns WAHA's JSON into an `IncomingMessage` and
decides `from_me`, `is_group`, `from_phone`, `has_media`.

**Ask yourself:** what happens if WAHA sends the same message twice? (Answer in the next step.)

### Step 3. `app/services/incoming_message_service.py` and `app/services/inbound/`

The service is a short coordinator (issue 019): filters → idempotency → pick a handler → handle.

1. `inbound/filters.py` (Chain of Responsibility): groups, status broadcasts, our own API messages, and
   numbers not in `ALLOWED_NUMBERS`. The first filter that returns a reason wins; the order is set in bootstrap.
2. `idempotency.claim(message_id)` is a Redis `SET NX`: only the first delivery wins. That answers the
   duplicate question.
3. `inbound/handlers.py` (Strategy): `from_me` and `from_phone` means a staff member typed on the business
   phone: `StaffMessageHandler` saves it with role `staff` and the bot steps back (`staff_took_over`).
4. Blue ticks (`_mark_seen`) are cosmetic: a failure there is logged and the message is still answered.
5. `MediaMessageHandler`: voice notes and images are saved as a placeholder and get a polite "please type it"
   reply; `TextMessageHandler` sends text to the debouncer.

**Ask yourself:** the method never raises. Why? (It runs in the background; there is no caller to catch it.)

### Step 4. `app/services/debouncer.py` (112 lines): the hardest file

Read slowly, then read `tests/unit/test_debouncer.py` beside it. The idea:

- `submit` pushes the text into a Redis list and gets a **sequence number** (1, 2, 3...), then starts a task.
- Each task sleeps 4 s (`_consume`), then asks "am I still the latest message?" If not, it exits: the newer
  message's task will answer for the whole burst. That is the whole trick, with no timers to cancel.
- The latest task takes the **per-chat lock** (`_acquire_lock`), drains the buffer atomically, and calls
  `process` (which is `ReplyService.reply`).
- While replying, `_keep_lock` renews the lock every 40 s so a slow LLM never outlives it.
- After replying, `_pick_up_messages_sent_meanwhile` checks whether new messages arrived during the reply.
- `_finished` logs a task that crashed (for example Redis down), otherwise the failure would be invisible.

Then read the two Redis adapters it uses:

- `app/infra/cache/redis_buffer.py`: `push` and `drain` run in a `MULTI/EXEC` transaction so nothing pushed
  between reading and deleting is lost.
- `app/infra/cache/redis_lock.py`: `SET key token NX PX ttl`. Release and extend compare the token first
  (`WATCH`), so a process never frees a lock that expired and now belongs to someone else.

**Draw it:** three messages at t = 0 s, 1 s and 2 s. Write down which tasks wake, which exit, and when the
single reply happens (answer: at t = 6 s, by the third task).

### Step 5. `app/services/reply_service.py` (60 lines)

`reply` calls `chat.begin(chat_id)`, shows typing only if `turn.bot_owns`, calls `chat.answer(turn, ...)`,
sends the result, and always clears typing in `finally`. One handoff lookup per message (issue 020).

The two `except` blocks are a deliberate policy:

- `OkhteinError`: an expected failure that is already handled lower down. Log it.
- `Exception`: something unexpected (Postgres down). Log it **and send the holding message**: the customer
  must never get silence.

### Step 6. `app/services/chat_service.py` and `app/services/turn.py`: the heart

Read `TurnContextBuilder.begin`, then `ChatService.answer`, and number the steps on paper:

1. Load the discovery state (stage, profile, questions asked, shown products) of the current session:
   Redis first, the `conversation_sessions` row on a miss (`DiscoveryStateService`).
2. **Handoff check in the same step:** if a person owns the chat, the turn is `bot_owns=False`; `answer`
   stores the message for them and returns `silent`.
3. Read the history of this session **before** recording the new message, so it holds earlier turns only.
4. `ReturningCustomerService.context_for`: on a new session (`session.is_new`), the last session summaries.
5. Record the customer's message (Postgres, then Redis).
6. Build `AgentContext`, including `guidance` from `DiscoveryPolicy.guidance`.
7. Call the agent. If every LLM fails, `_degrade`: flag a follow-up and return the holding message.
8. `cards_to_send` removes products already shown; `update` computes the next session state.
9. Save state, update the long-term profile, build links **in code** with `product_url`.
10. Record the assistant's reply; hand off if the agent asked to.
11. Log one structured line: outcome, stage, products, latency.

**Ask yourself:** why does the chat service, and not the agent, decide which product cards to send?
(The agent is pure thinking; "what this customer already saw" is session state, which lives in services.)

### Step 7. `app/domain/discovery.py` (209 lines): the sales rules in code

This is pure logic with no I/O, so it is easy to test and to review. Read it in this order:

1. `CustomerProfile`: the 7 slots. `apply` returns a **new** profile (immutable).
2. `CHECKLIST`: the 5 discovery topics in the order a stylist asks them.
3. `_ASKS_US` and `asks_us_something`: a regex that detects a question **to us** ("price range and colours"
   has no question mark but is still a question).
4. `SessionState`: everything remembered per session.
5. `DiscoveryPolicy.guidance`: chooses the rule for this turn, in priority order: question limit reached,
   customer dodged twice, still greeting (`_connect_note`), or discovering (`_checklist_note`).
6. `DiscoveryPolicy.update`: computes the next state. Note `_next_stage` refuses illegal moves and refuses
   `recommend` when no product was actually shown.
7. `cards_to_send` and `_remember_shown`: no product card twice per session.

Read `tests/unit/test_discovery.py` next to it; each test name is one rule in plain English.

### Step 8. `app/domain/agent/sales_agent.py` (242 lines) and the prompt

First skim `app/domain/agent/prompts/system_v4.md` (the persona and rules the model reads). Then the code:

- `REPLY_SCHEMA`: the model must answer in strict JSON with `message`, `product_handles`, `stage`,
  `profile_updates`, `handoff_reason`, `handoff_summary`. No free text to parse.
- `respond`: builds the messages in this order: system prompt, history, the customer's message, then the
  **Rule for this reply** last (`_rule_for_this_reply`). Then up to 2 tool rounds; then it forces a final
  answer without tools.
- `_run_tools`: all searches of one round run in parallel (`asyncio.gather`).
- `_mark_shown`: search results the customer already saw are flagged `already_shown`.
- `_system_message`: the prompt, store knowledge, catalog overview and session notes. The WhatsApp display
  name is cleaned and labelled **untrusted** (prompt injection defence).
- `_validate`: **trust nothing the model says.** Bad JSON becomes an `LLMError`; URLs are stripped; unknown
  handles are dropped; Arabic words and dashes are cleaned (`reply_style.py`).

### Step 9. Search: `app/domain/tools/` and `app/domain/retrieval/`

Read in this order: `tools/base.py` (the tool interface and registry), `tools/search_products.py` (the one
tool the model can call), `retrieval/base.py`, `retrieval/keyword.py`, `retrieval/retrievers.py`,
`retrieval/grouping.py`.

- Strategy pattern: `KeywordRetriever`, `VectorRetriever`, `HybridRetriever` share one `search` interface;
  `RETRIEVER` in settings picks one in `bootstrap.build_retriever`.
- `HybridRetriever` ranks by meaning (embeddings) and adds a small boost when the query names the product
  or its colour.
- `FallbackRetriever`: if vectors fail (`RetrievalError`), keyword search answers, and a warning is logged.
- `group_variants`: the same bag in 4 colours is one result with `other_colours`, not 4 results.

### Step 10. The LLM chain: `app/domain/llm/fallback_chain.py` and `app/infra/llm/openai_provider.py`

- `FallbackLLMProvider.chat` tries each provider in order (OpenAI, then OpenRouter).
- `_call_with_retries` retries **only** `TransientLLMError`, with exponential backoff plus jitter.
- The OpenAI adapter maps HTTP errors to transient or permanent. Check its status-code rules.
- `sleep` and `jitter` are injected, so tests run instantly and deterministically.

### Step 11. Sending like a person: `reply_sender.py`, `bubbles.py`, `reply_style.py`, `product_cards.py`

- `split_into_bubbles`: at most 3 messages.
- `_typing_pause`: typing time proportional to length, capped at 3 s.
- `_wait_for_rate_limit`: a global 60-per-minute limit (fixed window in Redis) to protect the number from bans.
- `_send_card`: an image with a caption; if the image fails, the same text goes as a link.

### Step 12. Handoff: `app/domain/handoff.py`, `app/services/handoff_service.py`

- `HandoffState` is a two-state machine. Illegal moves raise `InvalidTransitionError`.
- `is_handed_off` also **expires** old handoffs (12 h) lazily, on read: no scheduler needed.
- `staff_took_over` restarts the clock on every staff message, so the bot never interrupts a live human chat.
- `app/infra/cache/redis_handoff_cache.py` caches the state in Redis because it is checked on every message.
- `app/api/admin.py` + `app/api/auth.py`: the release endpoint, protected by `X-Admin-Key`.

### Step 13. Memory: `memory_service.py`, `returning_customer_service.py`

- `MemoryService.record` is **write-through**: Postgres first (never lose a message), then Redis.
- `MemoryService.context` is **cache-aside**: Redis first; on a miss, rebuild from this session's rows in
  Postgres (`messages WHERE session_id = ...`).
- `SessionService.current`: the open session, or a new one if the last message is more than 24 h old (lazy
  expiry; the only session boundary, issue 016).
- `SessionSweeper` + `SessionSummaryService` (issue 017): every 15 min, close idle sessions and write one
  summary per session. `ReturningCustomerService.context_for` reads the last 3; a pending one is summarised
  within the time budget, otherwise the reply goes out without it.
- `remember`: profile slots and shown products are saved to Postgres every turn (`customers.profile`).

### Step 14. The rest of the adapters (skim, 30 minutes)

`app/infra/cache/*` (each Redis key pattern), `app/infra/db/*` (tables: `customers`, `conversation_sessions`,
`messages`, `follow_ups`, `handoffs`, `product_embeddings`; schema changes only through Alembic in
`app/infra/db/migrations/`), `app/infra/catalog/*` (products JSON and the knowledge file),
`app/infra/whatsapp/*` (WAHA HTTP calls and staff alerts), `app/infra/loadtest/fakes.py`.

For each adapter, check only: does it do what its port promises, and does it turn library errors into the
project's own errors?

### Step 15. `app/bootstrap/` (one module per area): read it last

Now every class is familiar. Follow `build_incoming_message_service` upward and you will see the whole object
graph being assembled. Note:

- `@lru_cache` makes each builder a singleton: one Redis client, one DB engine, one LLM chain.
- `build_llm` skips providers with no key and refuses to start with none.
- Load-test mode swaps the LLM and gateway for fakes; nothing else changes.

### Session 2 exercises

1. Put a breakpoint (or a `logger.info`) in `ChatService.handle_message`, send one message over `/chat`, and
   watch the order of calls.
2. In `DiscoveryPolicy.update`, explain each of the 7 fields of the returned `SessionState` in one sentence.
3. Find all the places that can send the holding message. (Hint: search for `HOLDING_MESSAGE`.)

---

## Session 3: the tests as the specification (1.5 hours)

1. `tests/fakes.py`: one in-memory fake per port. Read the fakes for `ChatLock`, `MessageBuffer` and
   `MessagingGateway`; the debouncer and reply tests depend on them behaving like Redis and WAHA.
2. Unit tests to read fully: `test_debouncer.py`, `test_discovery.py`, `test_handoff.py`,
   `test_graceful_failure.py`, `test_sales_agent.py`, `test_fallback_chain.py`.
3. Integration tests (`tests/integration/`, marked `integration`): these use real Redis and Postgres.
   Run them with Docker up: `pytest -m integration`.
4. Evals (`tests/evals/`): 21 scripted customers in `scenarios.json`, scored against `rubric.md`. `checks.py` holds the hard rules checked in code;
   `judge.py` asks a second LLM to score warmth. `docs/eval-report-latest.md` has the last results.

**How to review a test:** read only its name and its asserts. If the name does not tell you the rule, or the
asserts don't prove the name, that is a finding.

---

## Session 4: do the review (2 hours)

### 4.1 The checklist

Go through each file of Session 2 again with these questions. Write every "no" as a finding.

**Correctness**
- What input, timing or failure makes this line wrong? (empty text, Redis down, two messages at once)
- Is every `await` there? Is every background task's failure logged?
- Can two replies to the same chat ever run at the same time?

**Failure handling**
- If this call fails, does the customer still get an answer? Is the failure logged with a masked chat id?
- Is `Exception` caught only where silence would be worse than a generic reply?

**Security and privacy**
- Is anything from the model or the customer trusted without checking? (URLs, handles, display names)
- Does any log line print a full phone number, a key, or a message to a stranger?
- Are team-only endpoints behind `require_admin`?

**Design**
- Does every file stay in its layer? Does `domain` import anything outside it?
- Is a rule in the prompt only, where code could enforce it?
- Is there duplicated logic that already exists somewhere? (Search before you accept new helpers.)

**Tests**
- Does each behaviour change have a test whose name states the rule?
- Is time, randomness or sleep injected so the test is deterministic?

### 4.2 Questions worth discussing (good review practice)

Look at each and decide: real issue, acceptable trade-off, or not an issue. Write your reasoning.

1. **In-process background work.** `BackgroundTasks` and the debouncer's tasks live in the app process. What
   happens to a buffered burst if the app restarts during the 4 s wait? (`Debouncer._consume`)
2. **Lock give-up.** If `_acquire_lock` waits 90 s and gives up, the buffered messages stay in Redis. When are
   they answered? (`Debouncer._consume`, `_pick_up_messages_sent_meanwhile`)
3. **Two handoff checks.** `ReplyService.reply` and `ChatService.handle_message` both call
   `is_handed_off`. Is the second check needed? What could change between the two?
4. **Degraded path and history.** When every LLM fails, the holding message is sent but is it recorded in the
   conversation history? Does that matter for the next turn? (`ChatService._degrade`)
5. **Counting questions.** `DiscoveryPolicy._is_question` counts any `?` in the reply. An answer like
   "It comes in black and gold, would you like to see them?" counts as a discovery question. Fair?
6. **Rate limiter.** `RedisRateLimiter` is a fixed window: up to 120 sends can happen across a minute
   boundary. Is that a problem for ban protection?
7. **Cache rebuild.** `MemoryService.context` re-appends up to 20 messages to Redis one call at a time.
   Would one pipeline be better?
8. **No migrations.** Tables are created at startup (`init_storage`), with a manual `ALTER TABLE` patch for
   `customers.profile`. What happens the first time a column changes in production?
9. **One WAHA client per call.** Check how `WahaGateway` creates its HTTP client. Is connection reuse worth it
   at 60 messages per minute?

### 4.3 Write the review

For every finding, write four lines:

```
File and function:
What is wrong (one sentence):
When it happens (concrete input or timing):
Suggested fix (or "accept, because ..."):
```

Sort findings by severity: customer gets no reply or a wrong reply, then data or privacy, then design, then
cleanup.

---

## Cheat sheet: where is the code for...

| I want to understand... | Open |
|---|---|
| Why a message was ignored | `IncomingMessageService._ignore_reason` |
| Why the bot waited before answering | `Debouncer._consume` |
| Why the bot asked a question instead of showing products | `DiscoveryPolicy.guidance` |
| What the model actually received | `SalesAgent._system_message` and `_rule_for_this_reply` |
| Why a product link was removed | `SalesAgent._validate` (`_known_handles`, `_strip_urls`) |
| Why the same bag was not shown again | `DiscoveryPolicy.cards_to_send`, `SalesAgent._mark_shown` |
| Why the bot went silent | `HandoffService.is_handed_off` |
| Why the reply came in 3 bubbles | `split_into_bubbles`, `ReplySender.send` |
| Why the customer got "I need a moment" | `ChatService._degrade` or `ReplyService.reply` (`except Exception`) |
| Which model answered and how long it took | log lines `llm_call` and `chat_reply` in `uvicorn.log` |
| Where a setting comes from | `app/core/config.py`, then `app/bootstrap/` |
| How a part was built and why | its issue in `docs/issues/` and its commit (`git log --reverse --oneline`) |
