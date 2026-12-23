"""Transactional orchestration; one process with per-customer serialization."""
import os, re, statistics, threading, time
from datetime import datetime
from zoneinfo import ZoneInfo
from .store import digest, uid
from .agent import opening, decide, say, summary
from .tms import TMS, TMSError

IST = ZoneInfo("Asia/Kolkata")
RECOVERY = {"reattempt", "address_update", "prepaid"}
CLOSED = {"resolved", "opted_out", "closed_politely", "closed_external", "suppressed"}

def normalize_phone(raw, fallback):
    if raw is None:
        return str(fallback)
    digits = re.sub(r"\D", "", str(raw))
    if not digits:
        return str(fallback)
    # Normalize Indian country/trunk prefixes so STOP suppresses across formatting variants.
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits

def _safe_float(val, default=0.0):
    try:
        return float(val)
    except (ValueError, TypeError):
        return default

class Service:
    def __init__(self, store, client=TMS, clock=time.time, reminder=900, escalate=900, brands=None, chat_cost_inr=None):
        self.db, self.client, self.clock = store, client, clock
        self.reminder, self.escalate = reminder, escalate
        self.brands = brands or {}
        self.chat_cost_inr = chat_cost_inr
        self.locks = [threading.RLock() for _ in range(257)]
    def lock(self, phone):
        return self.locks[int(phone[:8], 16) % len(self.locks)]
    def today(self):
        return datetime.fromtimestamp(self.clock(), IST).date()
    def emit(self, c, s, role, text):
        s["messages"].append({"role": role, "text": text, "at": self.clock()})
        self.db.event(c, s["id"], role + "_message", {"text": text}, self.clock())
    def save(self, c, s):
        s["updated"] = self.clock()
        self.db.save(c, s)
    def start(self, key, awb):
        client = self.client(key)
        event = client.ndr(awb)
        shipment = client.shipment(awb)
        return self.ingest(key, event, shipment)
    def ingest(self, key, event, shipment=None):
        tenant = digest(key)
        customer = event.get("customer") or {}
        event_addr = event.get("address") or {}
        ship_addr = (shipment or {}).get("address") or {}
        phone = digest(tenant + ":" + normalize_phone(customer.get("phone"), event["awb"]))
        with self.lock(phone):
            old = self.db.by_ndr(tenant, event["ndr_id"])
            if old:
                return old
            t = self.clock()
            brand = event.get("brand") or "Dellivery"
            cfg = self.brands.get(brand, {})
            pref = customer.get("preferred_language")
            lang = pref if pref in ("en", "hi", "ta", "hinglish") else cfg.get("language", "en")
            if lang not in ("en", "hi", "ta", "hinglish"):
                lang = "en"
            s = {
                "id": uid(), "tenant": tenant, "key": key, "ndr_id": event["ndr_id"], "awb": event["awb"],
                "phone_hash": phone, "brand": brand, "reason": event["reason_code"], "lang": lang,
                "city": event_addr.get("city") or ship_addr.get("city") or "",
                "payment_mode": event.get("payment_mode") or (shipment or {}).get("payment_mode") or "COD",
                "cod_amount": event.get("cod_amount", 0), "attempt_no": event.get("attempt_no", 1),
                "attempted_at": event.get("attempted_at"),
                "created": t, "updated": t, "status": "active", "owner": "agent", "messages": [], "draft": None,
                "customer_replied": False, "reminded": False, "last_contact": t, "outcome": None, "verified": False,
            }
            suppressed = self.db.is_suppressed(tenant, phone) or bool((shipment or {}).get("opted_out", False))
            if suppressed:
                s["status"] = "suppressed"
            elif event.get("status") == "closed" or (shipment or {}).get("status", "NDR") != "NDR":
                s["status"] = "closed_external"
            with self.db.tx() as c:
                self.save(c, s)
                self.db.event(c, s["id"], "ndr_received", {"reason": s["reason"], "attempt": s["attempt_no"]}, t)
                if suppressed:
                    self.db.suppressed(c, tenant, phone)
                if s["status"] == "active":
                    greeting = opening(s)
                    if cfg.get("tone") == "concise":
                        greeting = greeting.split("\n", 1)[-1]
                    self.emit(c, s, "agent", greeting)
                    self.db.event(c, s["id"], "outreach", {"channel": "web_chat"}, t)
                    self.save(c, s)
            return s
    def observer(self, id):
        def observe(typ, detail):
            with self.db.tx() as c:
                self.db.event(c, id, typ, detail, self.clock())
        return observe
    def send(self, id, text):
        if not isinstance(text, str) or not text.strip():
            return []
        s = self.db.get(id)
        if not s:
            raise KeyError(id)
        with self.lock(s["phone_hash"]):
            s = self.db.get(id)
            if s["status"] in ("opted_out", "suppressed") or self.db.is_suppressed(s["tenant"], s["phone_hash"]):
                return []
            start = len(s["messages"])
            from .nlu import interpret
            intent = interpret(text, s["lang"], self.today())["intent"]
            if s["status"] in CLOSED and intent != "opt_out":
                return []
            # New incoming STOP still works under human ownership, closure or outstanding write.
            if s["owner"] == "human" and intent != "opt_out":
                with self.db.tx() as c:
                    self.emit(c, s, "customer", text)
                    s["customer_replied"] = True
                    self.save(c, s)
                return []
            if s["status"] in ("pending", "ambiguous") and intent != "opt_out":
                return []
            # Validation can hit TMS, outside the DB transaction, under the customer lock.
            client = self.client(s["key"])
            if hasattr(client, "observer"):
                client.observer = self.observer(id)
            allowed = self.brands.get(s["brand"], {}).get("allowed_actions", list(RECOVERY | {"rto"}))
            response, act, kind = decide(s, text, self.today(), client.serviceable, allowed)
            aid = None
            with self.db.tx() as c:
                self.emit(c, s, "customer", text)
                s["customer_replied"] = True
                self.db.event(c, id, "intent", {"intent": kind, "draft": s.get("draft")}, self.clock())
                if kind == "address" or (s.get("draft") or {}).get("kind") == "address_update":
                    self.db.event(c, id, "validation", {"address_ready": bool((s.get("draft") or {}).get("ready"))}, self.clock())
                if act:
                    action, payload = act
                    s["outcome"] = action
                    if action == "opt_out":
                        self.db.suppressed(c, s["tenant"], s["phone_hash"])
                        c.execute("UPDATE actions SET status='blocked',error='customer opted out' WHERE conversation=? AND status IN ('pending','ambiguous')", (id,))
                    else:
                        s["status"] = "pending"
                        s["verified"] = False
                    aid = self.db.action(c, s, action, payload)
                    self.db.event(c, id, "confirmed", {"action": action, "payload": payload}, self.clock())
                if response:
                    self.emit(c, s, "agent", response)
                self.save(c, s)
            if act and aid:
                self.execute(aid, notify=act[0] != "opt_out")
            s = self.db.get(id)
            return [{"text": m["text"]} for m in s["messages"][start:] if m["role"] == "agent"]
    def execute(self, aid, notify=True, manual=False):
        a = self.db.get_action(aid)
        if not a:
            return
        s = self.db.get(a["conversation"])
        with self.lock(s["phone_hash"]):
            a = self.db.get_action(aid)
            s = self.db.get(a["conversation"])
            if a["status"] not in ("pending", "ambiguous") and not (manual and a["status"] == "review"):
                return
            if a["kind"] != "opt_out" and self.db.is_suppressed(s["tenant"], s["phone_hash"]):
                with self.db.tx() as c:
                    c.execute("UPDATE actions SET status='blocked',error='opt-out suppression' WHERE id=?", (aid,))
                return
            if a["kind"] != "opt_out" and s["owner"] == "human" and not manual:
                return
            was_ambiguous = a["status"] == "ambiguous"
            attempt_num = a["attempts"] + 1
            # Persist dispatch attempt BEFORE network. Crash after write => replay same key.
            with self.db.tx() as c:
                c.execute("UPDATE actions SET attempts=?,status='ambiguous',next_retry=? WHERE id=?", (attempt_num, self.clock() + 60, aid))
                self.db.event(c, s["id"], "dispatch", {"action": a["kind"], "attempt": attempt_num}, self.clock())
            client = self.client(s["key"])
            if hasattr(client, "observer"):
                client.observer = self.observer(s["id"])
            result = None
            try:
                result = client.write(s["awb"], a["kind"], a["payload"], aid)
            except TMSError as e:
                # If this action was previously ambiguous, check authoritative shipment state before failing.
                if was_ambiguous and hasattr(client, "reconcile"):
                    try:
                        reconciled = client.reconcile(s["awb"], a["kind"], a["payload"])
                        if reconciled is not None:
                            result = reconciled
                    except TMSError:
                        pass
                if result is None:
                    # Do not send a new key and do not assume a failed response means no mutation.
                    pending = (e.transient or e.ambiguous or was_ambiguous) and attempt_num < 5
                    status = "ambiguous" if pending else "review"
                    backoff = min(300, max(15 * (2 ** (attempt_num - 1)), int(e.retry_after or 0)))
                    with self.db.tx() as c:
                        c.execute("UPDATE actions SET status=?,next_retry=?,error=? WHERE id=?", (status, self.clock() + backoff, str(e), aid))
                        self.db.event(c, s["id"], "write_unverified", {"status": status, "http": e.status, "attempt": attempt_num}, self.clock())
                        if a["kind"] != "opt_out":
                            s["status"] = "ambiguous" if pending else "escalated"
                            if notify and attempt_num == 1 and s["owner"] == "agent":
                                self.emit(c, s, "agent", say(s["lang"], "pending" if pending else "failed"))
                            if not pending:
                                s["owner"] = "human"
                        self.save(c, s)
                    return
            with self.db.tx() as c:
                c.execute("UPDATE actions SET status='verified',error=NULL WHERE id=?", (aid,))
                self.db.event(c, s["id"], "write_verified", {"action": a["kind"], "tms_status": (result or {}).get("status", "accepted")}, self.clock())
                if a["kind"] == "opt_out":
                    s["status"] = "opted_out"
                    s["verified"] = True
                else:
                    s["status"] = "resolved"
                    s["outcome"] = a["kind"]
                    s["verified"] = True
                    s["resolved_at"] = self.clock()
                    if notify and s["owner"] == "agent":
                        msg = say(s["lang"], "prepaid_done") if a["kind"] == "prepaid" else say(s["lang"], "saved", summary=summary(a["kind"], a["payload"], s["lang"]))
                        self.emit(c, s, "agent", msg)
                self.save(c, s)
    def tick(self):
        t = self.clock()
        for s in self.db.active_for_timers():
            if s["owner"] != "agent" or s["customer_replied"]:
                continue
            with self.lock(s["phone_hash"]):
                s = self.db.get(s["id"])
                if not s or s["status"] not in ("active", "awaiting_confirmation") or s["owner"] != "agent" or s["customer_replied"]:
                    continue
                if self.db.is_suppressed(s["tenant"], s["phone_hash"]):
                    continue
                with self.db.tx() as c:
                    if not s["reminded"] and t - s["last_contact"] >= self.reminder:
                        self.emit(c, s, "agent", say(s["lang"], "reminder"))
                        s["reminded"] = True
                        s["last_contact"] = t
                        self.db.event(c, s["id"], "reminder", {}, t)
                        self.save(c, s)
                    elif s["reminded"] and t - s["last_contact"] >= self.escalate:
                        s["status"] = "escalated"
                        s["outcome"] = "no_reply"
                        s["owner"] = "human"
                        self.db.event(c, s["id"], "no_reply_escalation", {}, t)
                        self.save(c, s)
        for aid in self.db.due(t):
            self.execute(aid)
    def takeover(self, id):
        s = self.db.get(id)
        with self.lock(s["phone_hash"]):
            s = self.db.get(id)
            if s["status"] in CLOSED:
                return s
            with self.db.tx() as c:
                s["owner"] = "human"
                self.db.event(c, id, "human_takeover", {}, self.clock())
                self.save(c, s)
            return s
    def manual(self, id, text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Message cannot be empty")
        s = self.db.get(id)
        with self.lock(s["phone_hash"]):
            s = self.db.get(id)
            if s["owner"] != "human" or s["status"] in CLOSED or self.db.is_suppressed(s["tenant"], s["phone_hash"]):
                raise ValueError("Manual contact is not permitted")
            # Pilot policy: operator cannot bypass promises restriction.
            from .nlu import interpret
            if interpret(text, s["lang"], self.today())["intent"] == "no_promise":
                raise ValueError("Discount/refund promises are not permitted")
            with self.db.tx() as c:
                self.emit(c, s, "operator", text.strip())
                self.save(c, s)
            return s
    def sync(self, key):
        count = 0
        for event in self.client(key).events():
            self.ingest(key, event)
            count += 1
        return count
    def public(self, s, detail=False, action_map=None):
        # Never serialize credentials, customer phone hash or tenant fingerprint.
        fields = (
            "id", "ndr_id", "awb", "brand", "reason", "lang", "city", "status", "owner",
            "created", "updated", "attempt_no", "attempted_at", "cod_amount", "payment_mode",
            "customer_replied", "reminded", "outcome", "verified", "resolved_at", "draft",
        )
        result = {k: s.get(k) for k in fields}
        if action_map is not None:
            result["action"] = action_map.get(s["id"])
        if detail:
            result["messages"] = s["messages"]
            result["timeline"], result["actions"] = self.db.detail(s["id"])
            if result["actions"]:
                last = result["actions"][-1]
                result["action"] = {"kind": last["kind"], "status": last["status"], "attempts": last["attempts"], "next_retry": last["next_retry"]}
        return result
    def metrics(self, rows):
        n = len(rows)
        contacted = sum(any(m["role"] == "agent" for m in s["messages"]) for s in rows)
        replies = sum(bool(s.get("customer_replied")) for s in rows)
        resolved = [s for s in rows if s.get("verified") and s.get("outcome") in RECOVERY | {"rto"}]
        rescued = sum(s["outcome"] in RECOVERY for s in resolved)
        rto_confirmed = sum(s["outcome"] == "rto" for s in resolved)
        opted_out = sum(s["status"] in ("opted_out", "suppressed") for s in rows)
        times = [(s["resolved_at"] - s["created"]) / 60 for s in resolved if s.get("resolved_at") is not None]
        unit_cost = self.chat_cost_inr if self.chat_cost_inr is not None else _safe_float(os.getenv("CHAT_COST_INR", "0"), 0.0)
        agent_msgs = sum(sum(m["role"] == "agent" for m in s["messages"]) for s in rows)
        cost = unit_cost * agent_msgs
        return {
            "total": n, "contacted": contacted, "replied": replies, "resolved": len(resolved),
            "rescued": rescued, "rto_confirmed": rto_confirmed, "opted_out": opted_out,
            "rescued_pct": round(100 * rescued / n, 1) if n else 0,
            "reply_pct": round(100 * replies / contacted, 1) if contacted else 0,
            "median_minutes": round(statistics.median(times), 1) if times else None,
            "exceptions": sum(s["status"] in ("escalated", "ambiguous", "closed_politely") or s["owner"] == "human" for s in rows),
            "pending": sum(s["status"] in ("pending", "ambiguous") for s in rows),
            "potential_low": rescued * 150, "potential_high": rescued * 200,
            "variable_cost": round(cost, 2),
            "cost_per_rescue": round(cost / rescued, 2) if rescued else None,
        }
