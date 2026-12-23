# RescueLoop — Dellivery NDR Rescue

**Live deployment:** https://rescueloop-uqn0.onrender.com (Render Free, `mode=live`, `eval_enabled=true`)  
**Repository:** https://github.com/S-Eshwar-fut-dev/RescueLoop

A multilingual, verified shipment-recovery pilot for the India AI Open FDE Build challenge. It converts customer-confirmed intent into validated, read-back-verified TMS actions, preserves an encrypted audit trail, and gives operations an exception-first command center.

## Quick start

Python 3.12+ (no Node build step or external LLM key required).

**Windows PowerShell**
```powershell
cd C:\RescueLoop
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
python -m rescueloop
```

**Linux / macOS**
```bash
cd RescueLoop
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m rescueloop
```

`requirements.txt` includes `tzdata` so `Asia/Kolkata` timezone rules work reliably on Windows and slim Linux containers.

Open `http://localhost:8080` (or `http://localhost:<PORT>` if you override `PORT`). When `TMS_API_KEY` is blank, the app starts in clearly labelled **synthetic demo mode**. Choose a shipment in the queue, click **Open customer chat ↗**, and try:
- **Unreachable**: `"Tomorrow morning"`, then `"Yes, correct"` (Sundays are rejected without substitution).
- **Address**: `"Flat 12, Park Lane, near SBI ATM, pincode 60002"`, then `"600020"`, then `"Yes, correct"`.
- **COD**: `"UPI link bhej do"`, then `"Haan sahi hai"`.
- **Refused**: `"I never ordered this. Cancel it."`, then `"Yes"`.
- **STOP**: send `STOP` (or Hindi/Tamil opt-out phrases); further contact is suppressed across phone formatting variants.
- **Takeover**: click **Take over** in the console; the assistant stays silent while the operator replies.

Synthetic transport is used **only** for demo rows. Competition evaluator endpoints always call the real Dellivery sandbox with the API key supplied in the request.

## Live TMS sandbox mode
1. Run `python scripts/create_tenant.py` to create a dedicated sandbox tenant (keep the key private).
2. Generate an operator token and optional Fernet encryption key:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. Store `TMS_API_KEY`, `OPS_TOKEN`, `DATA_KEY` and `ENABLE_EVAL_API=true` in `.env` (never commit `.env`).
4. Optional webhook re-poll trigger: set `WEBHOOK_SECRET` to enable `POST /api/webhooks/tms` (constant-time `X-Webhook-Secret` header; triggers authoritative `sync()` re-poll only).
5. Restart `python -m rescueloop`, open the console, click **Access token**, and authenticate via the masked modal.

**Persistent state:** Back up both `DB_PATH` and `.encryption-key` (or `DATA_KEY`). Run **exactly one process / one replica**.

## Competition evaluator contract
```http
POST /api/eval/conversations
Content-Type: application/json

{"awb":"<sandbox AWB>","tms_api_key":"<private sandbox key>"}
```
Response: `{"conversation_id":"<opaque id>","messages":[{"text":"..."}]}`.

```http
POST /api/eval/conversations/<opaque id>/messages
Content-Type: application/json

{"text":"Tomorrow morning please"}
```
Response: `{"messages":[{"text":"..."}]}`. Replies complete confirmed TMS writes and read-back verification before returning. If unverified, a truthful pending message is returned and background retries reuse the **exact same `Idempotency-Key`**. Evaluator tenants are strictly isolated from the ops console tenant.

## Tests and evaluation
```powershell
python -m unittest discover -s tests -v
python -m compileall -q rescueloop scripts
node --check web/ops.js
node --check web/chat.js
python scripts/evaluate.py "<path-to-sample_conversations.jsonl>" --out docs/eval_report.json
```
Current suite: **41 passing unit, API, transport and adversarial tests** ([test_report.txt](docs/test_report.txt)).  
Fresh 300-sample development replay ([eval_report.json](docs/eval_report.json)): **300/300** (`100.0%`), **11/11** invalid pincodes rejected, median turn latency `51.45 ms`, p95 `120.83 ms` (Windows NTFS + real SQLite/Fernet; local fake transport, not hidden-test accuracy). Raw `.jsonl` stays excluded from Git.

Live sandbox smoke (creates 5 fresh test NDRs in a **separate** test tenant, `opt_out` runs last because the sandbox shares a placeholder phone per tenant):
```powershell
$env:SMOKE_TMS_KEY = "<private test key>"
python scripts/sandbox_smoke.py --url http://localhost:8080
```

## Docker deployment (single replica)
```bash
cp .env.example .env
docker compose up --build -d
docker compose logs -f
```
Recommended hosts: **Render** ([render.yaml](render.yaml) is preconfigured for `plan: free` — zero cost, **no persistent disk**, so SQLite resets on restarts/redeploys and the service sleeps after ~15 min idle; for durable SQLite persistence across restarts, switch to `plan: starter` and attach a disk at `/app/data`) or **Railway** (single web service from `Dockerfile` with a volume at `/app/data`). Always run **one replica** with `DB_PATH=/app/data/rescueloop.db`, `ENABLE_EVAL_API=true`, secrets `TMS_API_KEY`, `OPS_TOKEN`, `DATA_KEY`, health check `/health`, and managed HTTPS.

## Test access and logins
- **Automated evaluator API (`/api/eval/conversations`, `/api/eval/conversations/{id}/messages`):** no operator login required. Pass your own sandbox `tms_api_key` in the request body; each tenant is isolated.
- **Local demo mode (`TMS_API_KEY` blank):** no login required. Opens immediately with 8 synthetic demo shipments (`DEMO-1001`–`DEMO-1008`).
- **Live ops console (`https://rescueloop-uqn0.onrender.com`):** protected by a private `OPS_TOKEN` (never committed to Git). Click **Access token** in the header and paste the operator token when running a live demo.
- **Customer chat (`/chat/{conversation_id}`):** unguessable capability URL generated per conversation; requires no operator token and exposes only that shipment's transcript.

## Feature status
| Area | Status | Notes |
|---|---|---|
| Discovery & pilot metrics plan | Complete | [docs/discovery.md](docs/discovery.md), [docs/dataset.md](docs/dataset.md) |
| Dellivery TMS integration | Complete & live-verified | Shared 30/min limiter, 429 cooldown, HTTP-date `Retry-After`, pagination, reconciliation |
| Multilingual chat (EN / Hinglish / HI / TA) | Complete | Deterministic local NLU + policy gate; 300/300 dev replay, 11/11 invalid pincodes rejected |
| Confirmed write-back & idempotency | Complete & live-verified | Stable SHA-256 keys, immutable payloads, lost-write replay verified with zero duplicates |
| Competition evaluator API | Complete & live-verified | Exact contract; 5/5 passed on Render (`reattempt`, `address`, `prepaid`, `rto`, `opt_out`) |
| Ops console & customer chat UI | Complete | Queue filters, write-back badges, timeline, takeover, manual reply, masked token modal |
| Safety & encryption | Complete | Normalized phone `STOP` suppression, abuse ≠ RTO, no promises, Fernet-encrypted SQLite |
| Brand configuration | Basic | `brands.json` tone/language/allowed actions (no admin UI) |
| Optional webhook re-poll trigger | Complete | Disabled unless `WEBHOOK_SECRET` is configured; triggers authoritative re-poll only |
| WhatsApp / voice / SSO / final-delivery feed | Deferred | Out of pilot scope; documented under Honest limitations |

See [docs/traceability.md](docs/traceability.md) and [docs/live_smoke.md](docs/live_smoke.md) for full evidence.

## AI usage log
- **Runtime application:** uses **zero** external LLM API calls. All intent parsing, validation, policy enforcement, and responses run locally and deterministically so no customer PII leaves the server.
- **Development workflow:** AI coding assistance (Gemini/Antigravity) was used to audit the existing repository, harden TMS retry/reconciliation and Unicode regex edge cases, expand unit/adversarial tests, polish the operations console UI, configure Docker/Render deployment, and update documentation. Every change was inspected, executed against real unit tests (`41/41`), the 300-sample replay (`300/300`), and the live Dellivery TMS sandbox (local + deployed Render HTTPS) before being committed.

## File map
| Path | Purpose |
|---|---|
| `rescueloop/nlu.py` | Local multilingual normalization, Unicode-safe intent, date/slot and address extraction |
| `rescueloop/agent.py` | Reason-specific templates, deterministic confirmation and validation policy |
| `rescueloop/tms.py` | Dellivery TMS client, shared limiter + 429 cooldown, HTTP-date `Retry-After`, reconciliation |
| `rescueloop/store.py` | SQLite WAL, Fernet-encrypted records, durable outbox, suppression, timer index |
| `rescueloop/service.py` | Ingestion, phone normalization, locking, retries, reminders, takeover, metrics |
| `rescueloop/main.py` | FastAPI exact eval contract, ops tenant auth, optional webhook trigger, CSP headers |
| `web/` | Strict-CSP ops command center & multilingual customer chat (zero build step) |
| `tests/` | `test_core.py`, `test_api.py`, `test_adversarial.py` (41 tests) |
| `scripts/` | `create_tenant.py`, `evaluate.py`, `sandbox_smoke.py` |
| `docs/` | Discovery, dataset analysis, architecture, traceability, walkthrough, test/smoke reports |

## Honest limitations
Single-process pilot with deterministic local grammar (no paid external LLM, no WhatsApp/voice connector, no final-delivery telemetry). Pilot auth uses a shared `OPS_TOKEN` (not enterprise SSO/RBAC). Verified recovery actions indicate **potential recovery**, not confirmed delivery or realized freight savings.
