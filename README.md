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

## Publishing to GitHub (requires your approval)
Before running `git push`, confirm `.env`, `data/`, `*.db*`, `.encryption-key`, `*.key` and `*.jsonl` do **not** appear in `git status`:
```powershell
git init
git add .
git status
git commit -m "Harden RescueLoop NDR recovery pilot"
git branch -M main
git remote add origin https://github.com/<your-user>/rescueloop.git
git push -u origin main
```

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
