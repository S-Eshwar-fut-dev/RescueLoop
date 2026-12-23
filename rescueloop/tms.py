"""Documented Dellivery API, with bounded retries, shared cooldown and stable write keys."""
from __future__ import annotations
import collections, email.utils, hashlib, http.client, json, random, threading, time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
ENDPOINTS = {"reattempt":"reattempt", "address_update":"address", "prepaid":"payment-mode", "rto":"rto", "opt_out":"opt-out"}

class TMSError(Exception):
    def __init__(self, status: int, transient: bool, ambiguous: bool = False, retry_after: float = 0.0):
        super().__init__(f"TMS HTTP {status}" if status else "TMS transport failure")
        self.status, self.transient, self.ambiguous, self.retry_after = status, transient, ambiguous, max(0.0, float(retry_after or 0.0))

def parse_retry_after(value) -> float:
    if value is None:
        return 0.0
    text = str(value).strip()
    if not text:
        return 0.0
    try:
        return max(0.0, float(text))
    except (ValueError, TypeError):
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0.0

class Limit:
    """Shared by every client instance in a single worker, per credential."""
    def __init__(self, count=30, window=60):
        self.count, self.window = count, window
        self.hits = collections.deque()
        self.blocked_until = 0.0
        self.lock = threading.Lock()
    def penalize(self, delay: float):
        if delay <= 0:
            return
        with self.lock:
            self.blocked_until = max(self.blocked_until, time.monotonic() + min(delay, 120.0))
    def acquire(self):
        while True:
            with self.lock:
                now = time.monotonic()
                if self.blocked_until > now:
                    delay = self.blocked_until - now
                else:
                    while self.hits and now - self.hits[0] >= self.window:
                        self.hits.popleft()
                    if len(self.hits) < self.count:
                        self.hits.append(now)
                        return
                    delay = self.window - (now - self.hits[0])
            time.sleep(max(0.01, delay))

_limits = {}
_limits_lock = threading.Lock()
def limiter(key):
    fingerprint = hashlib.sha256(key.encode()).hexdigest()
    with _limits_lock:
        return _limits.setdefault(fingerprint, Limit())

def _extract_shipment(state):
    if not isinstance(state, dict):
        return {}
    nested = state.get("shipment")
    return nested if isinstance(nested, dict) else state

def _matches_state(state, action, payload) -> bool:
    s = _extract_shipment(state)
    if not s:
        return False
    if action == "reattempt":
        na = s.get("next_attempt")
        return isinstance(na, dict) and str(na.get("date") or "").strip() == str(payload["date"]).strip() and str(na.get("slot") or "").strip().casefold() == str(payload["slot"]).strip().casefold()
    if action == "address_update":
        addr = s.get("address")
        if not isinstance(addr, dict):
            return False
        keys = ("line1", "landmark", "pincode") + (("city",) if str(payload.get("city") or "").strip() else ())
        return all(str(addr.get(k) or "").strip() == str(payload.get(k) or "").strip() for k in keys)
    if action == "prepaid":
        return str(s.get("payment_mode") or "").upper() in ("PREPAID", "PREPAID_PENDING")
    if action == "rto":
        return str(s.get("status") or "").upper() == "RTO_CONFIRMED"
    if action == "opt_out":
        return s.get("opted_out") is True
    return False

class TMS:
    def __init__(self, key, base=BASE, attempts=4, timeout=8, sleep=time.sleep, limit=None, observer=None):
        self.key, self.base, self.attempts, self.timeout = key, base.rstrip("/"), attempts, timeout
        self.sleep, self.limit, self.observer = sleep, limit or limiter(key), observer or (lambda *_:None)
    def request(self, method, path, payload=None, idem=None):
        if method == "POST" and path.startswith("/v1/shipments/") and not idem:
            raise ValueError("Shipment mutations require an idempotency key")
        ambiguous = False
        for attempt in range(self.attempts):
            self.limit.acquire()
            headers = {"Authorization": f"Bearer {self.key}", "Accept": "application/json"}
            body = None
            if payload is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(payload).encode("utf-8")
            req = Request(self.base + path, data=body, headers=headers, method=method)
            if idem:
                req.add_header("Idempotency-Key", idem)
            retry_after = 0.0
            try:
                with urlopen(req, timeout=self.timeout) as res:
                    raw = res.read().decode("utf-8").strip()
                    return json.loads(raw) if raw else {}
            except HTTPError as e:
                status = e.code
                # Never record upstream bodies (they may contain private customer data).
                transient = status == 429 or status >= 500 or status == 408
                ambiguous |= method == "POST" and status != 429 and transient
                retry_after = parse_retry_after(e.headers.get("Retry-After") if e.headers else None)
                if status == 429 and retry_after > 0:
                    self.limit.penalize(retry_after)
            except (OSError, URLError, http.client.HTTPException, ValueError):
                status, transient = 0, True
                ambiguous |= method == "POST"
            self.observer("tms_attempt", {"attempt": attempt + 1, "http_status": status, "retryable": transient, "ambiguous": ambiguous})
            if not transient or attempt + 1 == self.attempts:
                raise TMSError(status, transient, ambiguous, retry_after)
            # If throttle requests a very long wait, persist work for the background runner.
            if retry_after > 60:
                raise TMSError(status, True, ambiguous, retry_after)
            backoff = min(8.0, 0.4 * (2 ** attempt) + random.random() * 0.3)
            self.sleep(max(retry_after, backoff))
    def page(self, page=1, awb=None, status="open"):
        q = {"page": page, "per_page": 50}
        if status:
            q["status"] = status
        if awb:
            q["awb"] = awb
        return self.request("GET", "/v1/ndr?" + urlencode(q))
    def events(self):
        page, seen = 1, set()
        while page:
            if page in seen:
                raise ValueError("TMS pagination loop")
            seen.add(page)
            data = self.page(page)
            rows = data.get("data")
            if not isinstance(rows, list):
                raise ValueError("Malformed TMS NDR response")
            yield from rows
            page = data.get("next_page")
    def shipment(self, awb):
        return self.request("GET", "/v1/shipments/" + quote(awb, safe=""))
    def ndr(self, awb):
        # Do not assume a shipment is on the first feed page.
        for status in ("open", "closed", None):
            page, seen = 1, set()
            while page:
                if page in seen:
                    raise ValueError("TMS pagination loop")
                seen.add(page)
                result = self.page(page, awb, status)
                rows = result.get("data")
                if not isinstance(rows, list):
                    raise ValueError("Malformed TMS NDR response")
                for row in rows:
                    if row.get("awb") == awb:
                        return row
                page = result.get("next_page")
        raise TMSError(404, False)
    def serviceable(self, pin):
        return bool(self.request("GET", "/v1/pincodes/" + quote(pin, safe="")).get("serviceable"))
    def reconcile(self, awb, action, payload):
        """Read-back check against GET /v1/shipments/{awb}."""
        state = self.shipment(awb)
        if _matches_state(state, action, payload):
            self.observer("reconciled", {"action": action})
            return state
        return None
    def write(self, awb, action, payload, idem):
        result = self.request("POST", "/v1/shipments/" + quote(awb, safe="") + "/" + ENDPOINTS[action], payload, idem)
        # A 2xx is not sufficient if the response cannot establish the expected state.
        if _matches_state(result, action, payload):
            return result
        try:
            reconciled = self.reconcile(awb, action, payload)
            if reconciled is not None:
                return reconciled
        except TMSError as e:
            raise TMSError(e.status, True, True, e.retry_after) from None
        raise TMSError(0, True, True)
