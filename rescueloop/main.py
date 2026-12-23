"""ASGI boundary. Eval traffic uses the supplied sandbox tenant; ops sees only its own."""
import json, os, secrets, threading, time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from .demo import Demo
from .service import Service
from .store import Store, digest
from .tms import TMS, TMSError

ROOT = Path(__file__).resolve().parents[1]
OPS_KEY = os.getenv("TMS_API_KEY", "").strip()
DEMO_KEY = "rescueloop-local-demo"
DEMO_MODE = not bool(OPS_KEY)
OPS_KEY = OPS_KEY or DEMO_KEY
OPS_TOKEN = os.getenv("OPS_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
ENABLE_EVAL = os.getenv("ENABLE_EVAL_API", "false").lower() == "true"
if not DEMO_MODE and not OPS_TOKEN:
    raise RuntimeError("OPS_TOKEN must be configured with a live TMS key")

DB = Store(os.getenv("DB_PATH", str(ROOT / "data" / "rescueloop.db")))
demo = Demo()
def client(key):
    return demo.client(key) if key == DEMO_KEY else TMS(key)

brands_path = Path(os.getenv("BRAND_CONFIG", str(ROOT / "brands.json")))
SERVICE = Service(
    DB,
    client,
    reminder=int(os.getenv("REMINDER_SECONDS", "900")),
    escalate=int(os.getenv("ESCALATION_SECONDS", "900")),
    brands=json.loads(brands_path.read_text(encoding="utf-8")),
)
TENANT = digest(OPS_KEY)
sync_state = {"running": False, "last_sync": None, "count": 0, "error": None}
sync_lock = threading.Lock()

def sync():
    if not sync_lock.acquire(blocking=False):
        return
    sync_state.update(running=True, error=None)
    try:
        n = SERVICE.sync(OPS_KEY)
        sync_state.update(count=n, last_sync=time.time())
    except (TMSError, ValueError):
        sync_state["error"] = "TMS sync interrupted; next poll will reconcile"
    finally:
        sync_state["running"] = False
        sync_lock.release()

def background(stop):
    while not stop.wait(5):
        try:
            SERVICE.tick()
        except Exception:  # No raw exception/log content: errors may contain customer data.
            sync_state["worker_error"] = "Background task failed; review configuration"

def poll(stop):
    while not stop.is_set():
        sync()
        stop.wait(int(os.getenv("POLL_SECONDS", "120")))

def seed_demo():
    examples = [
        ("CUSTOMER_NOT_REACHABLE", "en", "Demo Studio"),
        ("ADDRESS_ISSUE", "hi", "Demo Studio"),
        ("COD_NOT_READY", "hinglish", "Northstar"),
        ("FUTURE_DELIVERY_REQUESTED", "ta", "Northstar"),
        ("CUSTOMER_REFUSED", "en", "Demo Studio"),
        ("ADDRESS_ISSUE", "ta", "Northstar"),
        ("CUSTOMER_NOT_REACHABLE", "hinglish", "Demo Studio"),
        ("COD_NOT_READY", "en", "Northstar"),
    ]
    for i, (reason, lang, brand) in enumerate(examples, 1):
        demo.add(DEMO_KEY, f"DEMO-{1000 + i}", reason, lang, brand)
    sync()

@asynccontextmanager
async def lifespan(app):
    if DEMO_MODE:
        seed_demo()
    stop = threading.Event()
    threads = [threading.Thread(target=background, args=(stop,), daemon=True)]
    if not DEMO_MODE:
        threads.append(threading.Thread(target=poll, args=(stop,), daemon=True))
    for t in threads:
        t.start()
    yield
    stop.set()
    for t in threads:
        t.join(timeout=5)

app = FastAPI(title="RescueLoop", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)

@app.middleware("http")
async def headers(request, call_next):
    try:
        r = await call_next(request)
    except Exception:
        r = JSONResponse({"detail": "Unexpected server error"}, status_code=500)
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return r

@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)

@app.exception_handler(TMSError)
async def tms_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503 if exc.transient else (404 if exc.status == 404 else 400))

@app.exception_handler(Exception)
async def unexpected(request, exc):
    return JSONResponse({"detail": "Unexpected server error"}, status_code=500)

class Start(BaseModel):
    awb: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    tms_api_key: str = Field(min_length=1, max_length=256)
    @field_validator("tms_api_key")
    @classmethod
    def non_blank_key(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("API key required")
        return v

class Message(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    @field_validator("text")
    @classmethod
    def non_blank_text(cls, v):
        if not v.strip():
            raise ValueError("Message required")
        return v

def ops(token):
    if OPS_TOKEN and not secrets.compare_digest(token or "", OPS_TOKEN):
        raise HTTPException(401, "Operator token required")

def get(id, operator=False):
    s = DB.get(id)
    if not s or (operator and s["tenant"] != TENANT):
        raise HTTPException(404, "Conversation not found")
    return s

def eval_allowed():
    if not ENABLE_EVAL:
        raise HTTPException(404, "Not found")

@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)

@app.get("/health")
def health():
    return {"status": "ok", "mode": "demo" if DEMO_MODE else "live", "eval_enabled": ENABLE_EVAL}

@app.post("/api/eval/conversations")
def eval_start(body: Start):
    eval_allowed()
    if body.tms_api_key == DEMO_KEY:
        raise HTTPException(400, "Use a sandbox API key")
    s = SERVICE.start(body.tms_api_key, body.awb)
    suppressed = s["status"] in ("opted_out", "suppressed") or DB.is_suppressed(s["tenant"], s["phone_hash"])
    return {"conversation_id": s["id"], "messages": [] if suppressed else [{"text": m["text"]} for m in s["messages"] if m["role"] == "agent"]}

@app.post("/api/eval/conversations/{id}/messages")
def eval_send(id: str, body: Message):
    eval_allowed()
    s = get(id)
    if s["tenant"] == digest(DEMO_KEY):
        raise HTTPException(404, "Conversation not found")
    return {"messages": SERVICE.send(id, body.text)}

@app.post("/api/webhooks/tms")
def webhook(x_webhook_secret: str | None = Header(None)):
    # Never trust unverified payloads; re-poll authoritative TMS when secret matches.
    if not WEBHOOK_SECRET:
        raise HTTPException(404, "Not found")
    if not secrets.compare_digest(x_webhook_secret or "", WEBHOOK_SECRET):
        raise HTTPException(401, "Invalid webhook secret")
    threading.Thread(target=sync, daemon=True).start()
    return {"accepted": True}

@app.get("/api/ops")
def queue(x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    rows = DB.rows(TENANT)
    action_map = DB.action_summary(TENANT)
    return {
        "mode": "demo" if DEMO_MODE else "live",
        "shipments": [SERVICE.public(s, action_map=action_map) for s in rows],
        "metrics": SERVICE.metrics(rows),
        "sync": sync_state,
    }

@app.get("/api/ops/conversations/{id}")
def details(id: str, x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    return SERVICE.public(get(id, True), True)

@app.post("/api/ops/conversations/{id}/takeover")
def take(id: str, x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    get(id, True)
    return SERVICE.public(SERVICE.takeover(id), True)

@app.post("/api/ops/conversations/{id}/messages")
def manual(id: str, body: Message, x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    get(id, True)
    try:
        return SERVICE.public(SERVICE.manual(id, body.text), True)
    except ValueError as e:
        raise HTTPException(409, str(e))

@app.post("/api/ops/conversations/{id}/retry")
def retry(id: str, x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    get(id, True)
    with DB.conn() as c:
        rows = c.execute("SELECT id FROM actions WHERE conversation=? AND status IN ('ambiguous','review','pending')", (id,)).fetchall()
    for r in rows:
        SERVICE.execute(r[0], manual=True)
    return SERVICE.public(get(id, True), True)

@app.post("/api/ops/sync")
def reload(x_ops_token: str | None = Header(None)):
    ops(x_ops_token)
    threading.Thread(target=sync, daemon=True).start()
    return {"accepted": True}

@app.get("/api/chat/{id}")
def chat(id: str):
    s = get(id)
    return {"brand": s["brand"], "lang": s["lang"], "status": s["status"], "messages": s["messages"], "owner": s["owner"]}

@app.post("/api/chat/{id}")
def talk(id: str, body: Message):
    get(id)
    SERVICE.send(id, body.text)
    return chat(id)

@app.get("/chat/{id}")
def chat_page(id: str):
    get(id)
    return FileResponse(ROOT / "web" / "chat.html")

@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html")

app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")
