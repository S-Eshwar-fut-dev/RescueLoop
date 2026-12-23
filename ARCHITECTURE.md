# RescueLoop — Architecture and design decisions

*Also mirrored in [docs/architecture.md](docs/architecture.md). See [docs/discovery.md](docs/discovery.md), [docs/traceability.md](docs/traceability.md), [docs/live_smoke.md](docs/live_smoke.md), and [docs/walkthrough.md](docs/walkthrough.md) for supporting evidence.*

## Product thesis
**RescueLoop** converts customer-confirmed intent into validated, auditable transport actions. The differentiator is verified recovery plus exception-first operations, not autonomous free-form tool calling.

```mermaid
flowchart LR
  T[TMS sandbox] -->|Paginated open NDR feed| I[Ingestion and dedupe]
  W[Optional webhook trigger] -->|Secret-verified re-poll only| I
  I --> S[(SQLite WAL + Fernet blobs)]
  C[Customer web chat] --> A[Conversation orchestrator]
  E[Eval API exact contract] --> A
  O[Authorized operations console] --> A
  A --> N[Local multilingual NLU]
  N --> P[Deterministic policy and confirmation]
  P --> S
  S --> Q[Persistent action ledger and retry runner]
  Q -->|Stable Idempotency-Key| T
  T -->|Read-back verification / reconcile| Q
  Q --> S
  S --> O
```

**Trust boundaries:** external sandbox bearer keys are Fernet-encrypted in the conversation record and never returned by any API. Operations uses a configured tenant and `OPS_TOKEN` (timing-safe comparison); evaluator starts with its own key and receives an unguessable 128-bit conversation capability. Customer chat shares that capability and sees only its transcript, not phone hashes, keys or global lists. Raw message content never leaves the server. SQLite stores encrypted blobs for messages, event details, drafts and immutable action payloads; indexed operational columns (`brand`, `status`, `awb`, `reason`, `lang`) remain plaintext for fast filtering. Configure a separate `DATA_KEY` and back it up separately in live mode. Terminate HTTPS at ingress. Access logs and raw upstream response/error bodies are suppressed.

## Why this stack
Python 3.12 + FastAPI + SQLite WAL + framework-free HTML/CSS/JS (+ `tzdata` for cross-platform `Asia/Kolkata` timezone resolution on Windows and slim containers): minimal install, single deploy, typed Pydantic schemas, local evaluation and straightforward code review. The SQLite durable outbox eliminates a second queue. Run exactly **one worker / one replica**; 257 per-customer striped `RLock`s serialize messages, `STOP`, takeover and writes. Transactional `UNIQUE(tenant, ndr)` and `UNIQUE(conversation, kind)` constraints prevent duplicate ingestion and ledger rows. For multi-replica production scale, migrate to PostgreSQL (advisory/row locks + leased outbox), Redis-backed per-key rate limiting, tenant-scoped queues and formal retention policies.

## Conversation and action state machine
```mermaid
stateDiagram-v2
  [*] --> active
  active --> awaiting_confirmation: required fields valid
  awaiting_confirmation --> active: correction / deny / invalid date
  awaiting_confirmation --> pending: explicit confirmation + durable ledger
  pending --> resolved: verified TMS result
  pending --> ambiguous: timeout or transient failure
  ambiguous --> resolved: same-key replay or GET reconcile verified
  ambiguous --> escalated: retry budget exhausted (5 attempts)
  active --> escalated: no reply after one reminder / request human / brand-blocked
  active --> closed_politely: abuse (never triggers RTO)
  active --> opted_out: STOP (persistent phone suppression)
  awaiting_confirmation --> opted_out: STOP
  ambiguous --> opted_out: STOP (blocks pending/ambiguous retries)
  resolved --> opted_out: STOP
```

Human ownership (`owner="human"`) is tracked independently from `status`. `STOP` is always honored—even under human ownership, after resolution or while a write is ambiguous—and immediately blocks any pending/ambiguous non-opt-out retries. Abusive customers are closed politely for ops review without ever writing RTO.

## TMS contract and reliability controls
Base: `https://d2fx6o52qv8n2b.cloudfront.net` (`Authorization: Bearer <key>`).
- Read: `GET /v1/ndr?status=open|closed&page=1&per_page=50`, `GET /v1/ndr?awb=<awb>`, `GET /v1/shipments/{awb}`, `GET /v1/pincodes/{pincode}`.
- Write (all require stable `Idempotency-Key`): `POST /v1/shipments/{awb}/reattempt`, `/address`, `/payment-mode`, `/rto`, `/opt-out`.
- Sandbox helpers: `POST /v1/sandbox/tenants`, `POST /v1/sandbox/ndr`.

### Failure recovery and idempotency guarantees
1. Confirmation persists the draft, conversation `pending` state, timeline event, immutable payload and stable action key atomically (`BEGIN IMMEDIATE`). Key = `SHA256(tenant_fingerprint : ndr_id : action_kind)`.
2. Before any HTTP write, `attempts` is incremented, status becomes `ambiguous` and `next_retry` is persisted. Crashes before or after a successful `POST` trigger a background replay using the **exact same immutable payload and `Idempotency-Key`**.
3. `TMS` uses a shared per-credential sliding-window limiter (30 req/min/key) with a **shared 429 cooldown (`penalize`)** so concurrent threads respect `Retry-After` (numeric seconds and HTTP-date formats). Transient 408/429/5xx, `URLError`, `OSError`, `IncompleteRead`/HTTP exceptions and malformed/empty bodies are retried with bounded exponential backoff + jitter.
4. Verification checks the `POST` response (supporting extra fields like `note` or nested `shipment` wrappers); if inconclusive or empty, it performs a read-back `GET /v1/shipments/{awb}` via `reconcile()`. On retries of already-`ambiguous` actions, if the `POST` errors (e.g. HTTP 409), `reconcile()` checks authoritative shipment state before escalating.
5. After 5 unverified attempts, status moves to `review`/`escalated` and `owner="human"`; manual retries from the ops console reuse the **same** original key.
6. Phone numbers are normalized (digits, stripping Indian `+91`/`0` prefixes) before hashing with the tenant fingerprint so `STOP` suppresses across formatting variants (`+91 98765-43210` == `9876543210`).
7. `tick()` uses an indexed query (`active_for_timers()`) to avoid decrypting closed/resolved records every 5 seconds.
8. Optional webhook route `POST /api/webhooks/tms` is disabled unless `WEBHOOK_SECRET` is configured; it verifies `X-Webhook-Secret` in constant time and only triggers an authoritative `sync()` re-poll (never trusts unverified payloads).

## Optional LLM fallback evaluation
We evaluated adding an optional LLM-based structured intent fallback for unseen colloquial phrasing. **Decision: keep the local deterministic NLU for this pilot without introducing a paid API dependency.**
- Reasons: zero customer PII leaves the server, zero paid API cost (`CHAT_COST_INR=0`), fast local turn execution (median `51.45 ms`, p95 `120.83 ms` end-to-end with SQLite+Fernet on Windows NTFS in [docs/eval_report.json](docs/eval_report.json)), full Unicode safety for English/Hinglish/Hindi/Tamil, and zero risk of hallucinated mutations or unauthorized promises.
- If unseen-utterance evaluations later justify a fallback, keep the deterministic policy engine as the sole authority for TMS writes, require explicit user approval for any paid provider, redact PII (phone/address/AWB) before calling the model, enforce strict JSON schema validation on intent/entity proposals, disable model access to mutation endpoints, and measure blind accuracy delta before enabling by default.

## Data layout (schema v1)
- `conversations`: opaque `id`, `tenant` digest, `UNIQUE(tenant, ndr)`, `awb`, tenant-scoped normalized `phone_hash`, indexed `brand`/`reason`/`lang`/`status`, timestamps, Fernet-encrypted JSON `blob`.
- `events`: append-only `seq`, `conversation`, UTC `at`, `type`, encrypted `detail`.
- `actions`: stable SHA-256 `id` (idempotency key), `UNIQUE(conversation, kind)`, encrypted immutable `payload`, `status` (`pending`/`ambiguous`/`verified`/`review`/`blocked`), `attempts`, `next_retry`, coarse sanitized `error`. Ops API exposes only a 12-char `key_prefix`.
- `suppression`: `PRIMARY KEY(tenant, phone_hash)`.

## API boundaries
- `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages`: exact competition contract, gated by `ENABLE_EVAL_API=true`, isolated per caller's `tms_api_key`, never uses demo transport.
- `/api/ops*`: restricted to configured ops tenant and timing-safe `X-Ops-Token` (demo mode allows omitting token).
- `/api/webhooks/tms`: optional, gated by `WEBHOOK_SECRET`, triggers authoritative re-poll only.
- `/chat/{id}` and `/api/chat/{id}`: capability URL exposing only brand, language, status, owner and transcript.
- `/health`: reports `status`, `mode` (`demo`/`live`) and `eval_enabled` only.
- `/favicon.ico`: returns `204` to keep browser consoles clean.

## Metrics and recovery economics
- `contacted` = has an agent message; `replied` = customer responded; `resolved` = verified recovery or RTO; `rescued` = verified `reattempt`/`address_update`/`prepaid`.
- Potential avoided RTO freight = `rescued × ₹150` to `rescued × ₹200` (client range; explicitly a scenario assuming verified actions deliver).
- Variable cost per recovery = `(CHAT_COST_INR × agent_messages) / rescued` (excludes staffing, provider fees and hosting).
