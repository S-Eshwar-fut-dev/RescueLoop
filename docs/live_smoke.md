# Local application -> real TMS sandbox verification

23 December 2026 IST. Created isolated sandbox tenants via documented `POST /v1/sandbox/tenants` against `https://d2fx6o52qv8n2b.cloudfront.net`. No tenant key, AWB, phone number, customer data or raw transcript is recorded here.

## 1. End-to-end HTTP server smoke (`scripts/sandbox_smoke.py --url http://127.0.0.1:8081`)

Executed against the live running server (`mode="live"`, `eval_enabled=true`) using a separate ephemeral test tenant key:

| Action | Result | Duplicate / suppression check |
|---|---|---|
| `reattempt` (en) | `PASS` | Re-sent confirmation; TMS timeline unchanged |
| `address` (hi) | `PASS` | Re-sent confirmation; TMS timeline unchanged |
| `prepaid` (hinglish) | `PASS` | `PREPAID_PENDING` verified; timeline unchanged |
| `rto` (ta) | `PASS` | `RTO_CONFIRMED` verified; timeline unchanged |
| `opt_out` (en) | `PASS` | `opted_out=true`; follow-up `"hello"` returned `{"messages": []}` |

Tenant isolation verified immediately afterwards: ops tenant `/api/ops` total remained **2,000** (none of the 5 smoke-test tenant conversations appeared in ops).

## 2. In-process lost-write-response replay and pincode checks

| Check | Observed real sandbox result |
|---|---|
| `reattempt` (en), `address_update` (hi), `prepaid` (hinglish), `rto` (ta), `opt_out` (en) | All 5 verified via `GET /v1/shipments/{awb}` with `timeline=2` and zero duplicates |
| Lost write response + retry (separate tenant) | First confirm committed to sandbox then raised simulated `TMSError(0, True, True)`; API returned truthful `"not verified"` pending message and stored status `ambiguous`. Retry reused the **exact same `Idempotency-Key`** (`same_key=True`), transitioned to `resolved`, and left timeline length unchanged (`tl1=2`, `tl2=2`). |
| `GET /v1/pincodes/600020` | `serviceable=True` |
| `GET /v1/pincodes/999999` | `serviceable=False` |

## 3. Live 2,000-NDR ops console verification

- Full open NDR feed (`2,000` records, 40 pages at 50/page) synced cleanly into encrypted SQLite via `DATA_KEY`.
- Manual live UI actions confirmed in `/api/ops`: `reattempt:verified=1`, `address_update:verified=1`, `prepaid:verified=1`, `rto:verified=1`, `pending=0`, `exceptions=1` (human takeover), `median_minutes=6.9`, potential avoided RTO `₹450–₹600`.
- Subsequent poll returned `1,998` open NDRs (`error=null`), matching the 2 closed transitions (`reattempt` and `rto`).

## 4. Public HTTPS Render deployment verification (`https://rescueloop-uqn0.onrender.com`)

Executed on 23 December 2026 IST against the deployed Render Free Docker web service:

| Check | Result |
|---|---|
| `GET /health` | `HTTP 200`, `{"status":"ok","mode":"live","eval_enabled":true}` |
| Security headers | `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` all present |
| Static assets & `/favicon.ico` | `/`, `/static/ops.js`, `/static/chat.js`, `/static/style.css` all `HTTP 200`; `/favicon.ico` `HTTP 204` |
| `GET /api/ops` (unauthenticated) | `HTTP 401` |
| `scripts/sandbox_smoke.py --url https://rescueloop-uqn0.onrender.com` | `reattempt PASS`, `address PASS`, `prepaid PASS`, `rto PASS`, `opt_out PASS` (separate ephemeral test tenant, zero duplicate timeline entries) |
| `GET /api/ops` (authenticated) | `HTTP 200`, `mode=live`, `ingested=1998`, `error=null` (strictly isolated from the 5 smoke-test tenant conversations) |

*Note: Render Free uses ephemeral storage (SQLite resets on restart/redeploy) and sleeps after ~15 minutes idle.*

## Important sandbox quirk discovered

`POST /v1/sandbox/ndr` assigns the **same placeholder phone number** across multiple newly created NDRs in the same tenant (`same_phone=True`). Because RescueLoop enforces tenant-scoped phone suppression after `STOP`, running `opt_out` **before** another test case in the same sandbox tenant intentionally suppresses the subsequent NDR. Always run `opt_out` **last** (as `scripts/sandbox_smoke.py` does) or in a separate test tenant.
