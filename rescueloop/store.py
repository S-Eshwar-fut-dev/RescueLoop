"""SQLite WAL, encrypted operational records, atomic outbox."""
import hashlib, json, os, sqlite3, time, uuid
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken

def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def uid(): return uuid.uuid4().hex
def now(): return time.time()

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
 id TEXT PRIMARY KEY, tenant TEXT NOT NULL, ndr TEXT NOT NULL, awb TEXT NOT NULL,
 phone_hash TEXT NOT NULL, brand TEXT NOT NULL, reason TEXT NOT NULL, lang TEXT NOT NULL,
 status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
 blob BLOB NOT NULL, UNIQUE(tenant,ndr));
CREATE INDEX IF NOT EXISTS queue ON conversations(tenant,status,updated);
CREATE TABLE IF NOT EXISTS actions(
 id TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id),
 kind TEXT NOT NULL, payload BLOB NOT NULL, status TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, next_retry REAL NOT NULL DEFAULT 0,
 created REAL NOT NULL, error TEXT, UNIQUE(conversation,kind));
CREATE INDEX IF NOT EXISTS outbox ON actions(status,next_retry);
CREATE TABLE IF NOT EXISTS suppression(tenant TEXT,phone_hash TEXT, PRIMARY KEY(tenant,phone_hash));
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, conversation TEXT NOT NULL REFERENCES conversations(id),
 at REAL NOT NULL, type TEXT NOT NULL, detail BLOB NOT NULL);
PRAGMA user_version=1;
"""

class Store:
    def __init__(self, path, secret=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        keyfile = self.path.parent / ".encryption-key"
        secret = secret or os.getenv("DATA_KEY")
        if isinstance(secret, str):
            secret = secret.strip() or None
        if not secret:
            try:
                fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(Fernet.generate_key())
            except FileExistsError:
                pass
            secret = keyfile.read_bytes().strip()
        self.crypt = Fernet(secret)
        with self.conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            sample = c.execute("SELECT blob FROM conversations LIMIT 1").fetchone()
        if sample:
            try:
                self.dec(sample[0])
            except InvalidToken as exc:
                raise RuntimeError(
                    "DATA_KEY / .encryption-key does not match the existing database at "
                    f"{self.path}. Restore the original key or reset DB_PATH."
                ) from exc
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        try:
            yield c
        finally:
            c.close()
    @contextmanager
    def tx(self):
        with self.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.commit()
            except BaseException:
                c.rollback()
                raise
    def enc(self, obj):
        return self.crypt.encrypt(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    def dec(self, blob):
        return json.loads(self.crypt.decrypt(blob).decode("utf-8"))
    def get(self, id):
        with self.conn() as c:
            row = c.execute("SELECT blob FROM conversations WHERE id=?", (id,)).fetchone()
        return self.dec(row[0]) if row else None
    def by_ndr(self, tenant, ndr):
        with self.conn() as c:
            row = c.execute("SELECT blob FROM conversations WHERE tenant=? AND ndr=?", (tenant, ndr)).fetchone()
        return self.dec(row[0]) if row else None
    def save(self, c, s):
        c.execute(
            """INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET lang=excluded.lang,status=excluded.status,updated=excluded.updated,blob=excluded.blob""",
            (s["id"], s["tenant"], s["ndr_id"], s["awb"], s["phone_hash"], s["brand"], s["reason"], s["lang"], s["status"], s["created"], s["updated"], self.enc(s)),
        )
    def event(self, c, id, type, detail, at=None):
        c.execute("INSERT INTO events(conversation,at,type,detail) VALUES(?,?,?,?)", (id, at if at is not None else now(), type, self.enc(detail)))
    def is_suppressed(self, tenant, phone):
        with self.conn() as c:
            return bool(c.execute("SELECT 1 FROM suppression WHERE tenant=? AND phone_hash=?", (tenant, phone)).fetchone())
    def suppressed(self, c, tenant, phone):
        c.execute("INSERT OR IGNORE INTO suppression VALUES(?,?)", (tenant, phone))
    def action(self, c, s, kind, payload):
        action_id = digest(s["tenant"] + ":" + s["ndr_id"] + ":" + kind)
        c.execute(
            "INSERT OR IGNORE INTO actions(id,conversation,kind,payload,status,created) VALUES(?,?,?,?,?,?)",
            (action_id, s["id"], kind, self.enc(payload), "pending", s["updated"]),
        )
        return action_id
    def get_action(self, id):
        with self.conn() as c:
            row = c.execute("SELECT * FROM actions WHERE id=?", (id,)).fetchone()
        return self.action_row(row) if row else None
    def action_row(self, r):
        a = dict(r)
        a["payload"] = self.dec(a["payload"])
        return a
    def due(self, t):
        with self.conn() as c:
            return [r[0] for r in c.execute("SELECT id FROM actions WHERE status IN ('pending','ambiguous') AND next_retry<=? ORDER BY created LIMIT 30", (t,))]
    def active_for_timers(self):
        with self.conn() as c:
            rows = c.execute("SELECT blob FROM conversations WHERE status IN ('active','awaiting_confirmation')").fetchall()
        return [self.dec(r[0]) for r in rows]
    def action_summary(self, tenant=None):
        """Non-secret latest action status per conversation for queue indicators."""
        with self.conn() as c:
            if tenant:
                rows = c.execute(
                    "SELECT a.conversation, a.kind, a.status, a.attempts, a.next_retry FROM actions a JOIN conversations v ON v.id=a.conversation WHERE v.tenant=? ORDER BY a.created",
                    (tenant,),
                ).fetchall()
            else:
                rows = c.execute("SELECT conversation, kind, status, attempts, next_retry FROM actions ORDER BY created").fetchall()
        summary = {}
        for r in rows:
            summary[r["conversation"]] = {"kind": r["kind"], "status": r["status"], "attempts": r["attempts"], "next_retry": r["next_retry"]}
        return summary
    def rows(self, tenant=None):
        with self.conn() as c:
            rows = c.execute("SELECT blob FROM conversations WHERE tenant=? ORDER BY updated DESC", (tenant,)) if tenant else c.execute("SELECT blob FROM conversations")
            return [self.dec(r[0]) for r in rows]
    def detail(self, id):
        with self.conn() as c:
            events = [{"at": r["at"], "type": r["type"], "detail": self.dec(r["detail"])} for r in c.execute("SELECT * FROM events WHERE conversation=? ORDER BY seq", (id,))]
            actions = []
            for r in c.execute("SELECT * FROM actions WHERE conversation=? ORDER BY created", (id,)):
                a = self.action_row(r)
                a["key_prefix"] = a.pop("id")[:12]
                actions.append(a)
        return events, actions
