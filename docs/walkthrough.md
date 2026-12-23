# 20-minute FDE walkthrough

## 0–3 min — problem and scope
"Ritu wants fewer RTOs (₹150–₹200 each) without double-booking couriers. Reaching customers is only half the problem: **RescueLoop** turns confirmed customer intent into validated, verified TMS instructions with an exception-first ops desk. Pilot uses web chat (no live WhatsApp receipts or final-delivery telemetry yet)."

## 3–8 min — live demo sequence
1. Open `/health` and the ops command center. Call out **Demo mode** vs **Live sandbox** pill and sync timestamp.
2. Filter by **Address issue** or search an AWB. Open customer chat in a new tab. Send a full address with a 5-digit malformed pincode (`60002`), then send only `600020` (confirm prior house/street/landmark were preserved), then edit landmark only (`landmark changed to ...`), then confirm. Inspect **Verified address update** chip, **Timeline**, and **Write-back** (`key_prefix`, attempts, immutable payload).
3. Run a Hindi or Tamil chat (e.g., `कल सुबह` / `நாளை காலை`, or test `रविवार` / `ஞாயிறு` rejected without silently substituting a date). Repeat confirmation and show zero duplicate writes.
4. Click **Take over** on an active shipment. Customer sends a message; assistant stays silent and message lands in ops console. Send an operator reply (try mentioning "discount" to show policy guardrail rejects it!).
5. Send `STOP` from the customer chat (or Tamil `தொடர்பு கொள்ளாதீர்கள்`); input disables, status becomes `opted_out`, and future NDRs for that normalized phone number are suppressed.
6. Walk through **Pending writes** / **Exceptions** views and the **Recovery economics** cards, distinguishing verified recovery actions from confirmed final delivery.
7. Show exact evaluator API contract (`POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages`) and `docs/live_smoke.md`.

## 8–15 min — engineering defense (codebase navigation)
- **`rescueloop/store.py`**: SQLite WAL (set once on init), schema v1, Fernet-encrypted blobs for messages/events/drafts/payloads, `UNIQUE(tenant, ndr)`, `UNIQUE(conversation, kind)`, `active_for_timers()` indexed query, `action_summary()` exposing non-secret status + 12-char `key_prefix`.
- **`rescueloop/tms.py`**: Shared per-key sliding-window limiter (30/min) with **shared 429 cooldown (`penalize`)**, numeric and HTTP-date `Retry-After` parsing, bounded exponential backoff + jitter, `IncompleteRead`/empty-2xx handling, cycle-safe pagination, `reconcile()` read-back via `GET /v1/shipments/{awb}`, flexible `_matches_state()` supporting extra TMS keys.
- **`rescueloop/nlu.py`**: Local deterministic multilingual grammar (English/Hinglish/Hindi/Tamil). Separates Indic patterns from ASCII `\b` boundaries (fixes Python `re` virama/matra failure), guards negated RTO/prepaid, prevents street names like `"Morning Glory Apartments"` from hijacking into rescheduling, extracts pincodes anywhere without dropping trailing landmarks, supports month names + Indic weekdays, resists prompt injections while allowing `"ignore my previous address"`. Zero external LLM calls, zero PII egress.
- **`rescueloop/agent.py`**: Reason-specific templates and deterministic state machine. Confirmation is strictly decoupled from entity extraction; IST dates (`today..+3`, no Sunday via `tzdata`), 6-digit + serviceable pincodes, brand `allowed_actions`, abuse closes politely without RTO, no discount/refund/free-delivery promises.
- **`rescueloop/service.py`**: Single-worker 257-stripe per-customer `RLock`, normalized phone hashing for cross-format `STOP` suppression, atomic pre-commit before dispatch, retry budget (5 attempts) with `reconcile()` on previously-ambiguous errors, `STOP` blocks pending/ambiguous retries, single reminder then escalation, real-value metrics/economics.
- **`rescueloop/main.py`**: Exact competition evaluator endpoints (feature-gated by `ENABLE_EVAL_API=true`, isolated per request `tms_api_key`, never uses demo client), timing-safe `X-Ops-Token` auth, optional `WEBHOOK_SECRET`-gated `/api/webhooks/tms` (re-polls only), capability URLs for `/chat/{id}`, strict CSP & security headers, clean thread `join()` on shutdown.
- **`web/`**: Zero-build, strict-CSP ops console and customer chat using `createElement`/`textContent` (zero XSS), password-masked token modal, write-back status badges, clean key-value timeline/payload cards, responsive desktop/mobile CSS.

## Incident role-play — wrong reschedule
"Ritu, first I'd pause automated writes for the affected cohort and move those shipments to human ownership so couriers receive no further conflicting updates. Next I'd inspect the conversation's encrypted audit trail (masked for least privilege): raw customer message, parsed IST date/slot, draft, confirmed payload, stable idempotency key prefix, dispatch attempts, and TMS `next_attempt`/timeline.
- If the ledger is `ambiguous` from a lost response, I replay the **exact same key** or run `GET /v1/shipments/{awb}`—never create a second key.
- If the wrong date was actually confirmed and written (e.g., Sunday or parsing bug), I coordinate with the courier/TMS desk to amend or cancel the booked instruction, collect fresh explicit customer confirmation for the valid slot, document the resolution, and quantify every affected shipment before adding a regression test and resuming automation.
I'll send you root cause, customer impact, mitigation and prevention gates."

## Week-one rollout monitoring strategy
- **Cohort**: 1–2 consenting pilot brands, 100–200 fresh NDRs/day, matched against a manual-calling control cohort by reason, city and attempt number.
- **Daily checks**: duplicate TMS timeline events (hard stop if >0), wrong-outcome sample audit (including native Hindi/Tamil transcripts with desk leads), invalid/unserviceable pincode rejects, `STOP` compliance, escalation rate, pending/ambiguous retry age, 429/5xx rate-limit headroom, first-outreach SLA (≤30 min on fresh NDRs) and median resolution (<2 h).
- **Kill switch**: disable automated writes / pause worker on any duplicate booking, systemic date/pincode bug or >1% wrong-intent audit finding; keep ops console and manual messaging live. Expand volume only after desk sign-off.

## 15–20 min — likely questions
- **Why SQLite + single replica?** Proving atomic pre-commit, outbox durability and idempotency without a second broker keeps pilot risk low. At multi-replica scale, migrate to PostgreSQL (row/advisory locks + leased outbox) and Redis-backed shared rate limiting before adding instances.
- **Why no paid LLM?** Local grammar handles multilingual intents at ~2–5 ms with zero PII egress, zero token cost and strict mutation safety. An optional masked LLM intent fallback can be added later only with approval and blind evaluation proving accuracy gains—never with direct mutation access.
- **Lost response after TMS commit?** Payload + SHA-256 key are pre-committed before HTTP POST; retries send identical key + payload and reconcile via `GET /v1/shipments/{awb}`. Customer sees truthful pending state until verified.
- **Prepaid conversion = paid?** No. `PREPAID_PENDING` only means the TMS accepted conversion and sends the payment link; payment completion is unverified.
- **Why does `STOP` suppress subsequent synthetic sandbox NDRs?** `POST /v1/sandbox/ndr` assigns the same placeholder phone inside a tenant; RescueLoop correctly suppresses that customer across orders. Run `opt_out` last or in a dedicated test tenant.
- **What's next for production?** Consent-based WhatsApp Business adapter with delivery receipts, SSO/RBAC + audit logs, final-delivery outcome feed (to measure true RTO % and re-attempt success), blind real-world colloquial eval set, retention/deletion automation and multi-replica Postgres/Redis.
