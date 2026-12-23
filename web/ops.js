"use strict";
const $ = id => document.getElementById(id);
const reasons = {
  CUSTOMER_NOT_REACHABLE: "Unreachable",
  ADDRESS_ISSUE: "Address issue",
  FUTURE_DELIVERY_REQUESTED: "Later delivery",
  CUSTOMER_REFUSED: "Refused",
  COD_NOT_READY: "COD not ready",
};
const langs = { en: "English", hi: "Hindi", ta: "Tamil", hinglish: "Hinglish" };
const CLOSED_STATES = new Set(["resolved", "opted_out", "suppressed", "closed_external", "closed_politely"]);

let state = {
  rows: [],
  selected: null,
  page: 0,
  tab: "conversation",
  view: "all",
  token: sessionStorage.getItem("ops-token") || "",
  loading: false,
  syncing: false,
  lastActionMsg: "",
  lastActionErr: "",
  lastMsgCount: -1,
};

const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
};
const label = x => String(x || "unknown").replaceAll("_", " ");
const fmt = t =>
  t
    ? new Date(t * 1000).toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const fmtTime = t =>
  t
    ? new Date(t * 1000).toLocaleTimeString("en-IN", {
        timeZone: "Asia/Kolkata",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const statusBadge = v => el("span", "status " + v, label(v));
const isException = s => ["escalated", "ambiguous", "closed_politely"].includes(s.status) || s.owner === "human" || s.action?.status === "review";
const isPendingWrite = s => ["pending", "ambiguous"].includes(s.status) || ["pending", "ambiguous", "review"].includes(s.action?.status);

function banner(msg, tone = "warn") {
  const b = $("banner");
  b.textContent = msg || "";
  b.className = "banner" + (msg ? " " + tone : " hidden");
}

async function api(path, method = "GET", body) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers["X-Ops-Token"] = state.token;
  const r = await fetch(path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const x = await r.json().catch(() => ({}));
    const err = new Error(x.detail || `Request failed (${r.status})`);
    err.status = r.status;
    throw err;
  }
  return r.json();
}

function metricCard(lbl, value, desc, em = false) {
  const d = el("div", "metric" + (em ? " emphasis" : ""));
  d.append(el("div", "metric-label", lbl), el("div", "metric-value", String(value)), el("small", "", desc));
  return d;
}

function econCard(lbl, value, desc) {
  const d = el("div", "econ-card");
  d.append(el("h3", "", lbl), el("strong", "", value), el("p", "", desc));
  return d;
}

function renderMetrics(m) {
  $("metrics").replaceChildren(
    metricCard("NDR shipments", m.total, `${m.contacted} contacted · ${m.opted_out ?? 0} opted out`),
    metricCard("Customer reply rate", `${m.reply_pct}%`, `${m.replied} replies / ${m.contacted} contacted`),
    metricCard("Verified recovery", `${m.rescued_pct}%`, `${m.rescued} recovery actions · ${m.rto_confirmed ?? 0} RTO confirmed`, true),
    metricCard("Median resolution", m.median_minutes === null ? "—" : `${m.median_minutes} min`, `${m.resolved} verified resolutions`),
  );
  $("economics").replaceChildren(
    econCard(
      "Potential avoided RTO freight",
      `₹${m.potential_low.toLocaleString("en-IN")}–₹${m.potential_high.toLocaleString("en-IN")}`,
      "Scenario range only (₹150–₹200 per verified recovery if the shipment delivers). Excludes unverified or RTO cases.",
    ),
    econCard(
      "Variable cost / recovery",
      m.cost_per_rescue === null ? "—" : `₹${m.cost_per_rescue}`,
      `Configured CHAT_COST_INR × agent messages (total ₹${m.variable_cost.toLocaleString("en-IN")}). Excludes staffing, channel fees and hosting.`,
    ),
    econCard(
      "Queue attention & write-backs",
      `${m.exceptions} exceptions`,
      `${m.pending} pending/ambiguous writes · ${m.rto_confirmed ?? 0} confirmed RTO · ${m.opted_out ?? 0} suppressed.`,
    ),
  );
}

function updateFilterOptions(id, values, map) {
  const e = $(id);
  const current = e.value;
  const first = e.options[0].textContent;
  e.replaceChildren(new Option(first, ""));
  values.forEach(x => e.add(new Option(map?.[x] || label(x), x)));
  if (values.includes(current)) e.value = current;
}

function hasActiveFilters() {
  return Boolean($("search").value.trim() || $("reason").value || $("status").value || $("lang").value || $("brand").value);
}

function actionChip(act) {
  if (!act) return null;
  if (act.status === "ambiguous") return el("span", "chip chip-warn", `Ambiguous (${act.attempts} tries)`);
  if (act.status === "pending") return el("span", "chip chip-warn", "Write pending");
  if (act.status === "review") return el("span", "chip chip-err", "Needs retry review");
  if (act.status === "verified") return el("span", "chip chip-ok", `Verified ${label(act.kind)}`);
  if (act.status === "blocked") return el("span", "chip chip-muted", "Blocked (opt-out)");
  return null;
}

function renderQueue() {
  const q = $("search").value.trim().toLowerCase();
  const reasonVal = $("reason").value;
  const statusVal = $("status").value;
  const langVal = $("lang").value;
  const brandVal = $("brand").value;

  $("clear-filters").classList.toggle("hidden", !hasActiveFilters());

  const rows = state.rows.filter(r => {
    const hay = `${r.awb} ${r.brand} ${r.city || ""}`.toLowerCase();
    if (q && !hay.includes(q)) return false;
    if (reasonVal && r.reason !== reasonVal) return false;
    if (statusVal && r.status !== statusVal) return false;
    if (langVal && r.lang !== langVal) return false;
    if (brandVal && r.brand !== brandVal) return false;
    if (state.view === "exceptions" && !isException(r)) return false;
    if (state.view === "pending" && !isPendingWrite(r)) return false;
    if (state.view === "resolved" && r.status !== "resolved") return false;
    return true;
  });

  const rank = r =>
    r.action?.status === "review"
      ? 0
      : r.status === "ambiguous" || r.action?.status === "ambiguous"
        ? 1
        : isException(r)
          ? 2
          : r.status === "pending"
            ? 3
            : r.status === "awaiting_confirmation"
              ? 4
              : r.status === "active"
                ? 5
                : 6;

  const sortMode = $("sort").value;
  rows.sort((a, b) =>
    sortMode === "oldest"
      ? a.created - b.created
      : sortMode === "recent"
        ? b.updated - a.updated
        : rank(a) - rank(b) || (b.attempt_no || 0) - (a.attempt_no || 0) || a.created - b.created,
  );

  const pageSize = 12;
  const maxPage = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
  state.page = Math.min(state.page, maxPage);
  $("queue-sub").textContent = `${rows.length} shipment${rows.length === 1 ? "" : "s"} · auto-refreshes every 5s`;

  const tbody = $("shipments");
  tbody.replaceChildren();
  for (const r of rows.slice(state.page * pageSize, state.page * pageSize + pageSize)) {
    const tr = el("tr", r.id === state.selected ? "selected" : "");
    tr.tabIndex = 0;
    tr.setAttribute("aria-label", `Open shipment ${r.awb}`);

    const tdShip = el("td");
    tdShip.append(el("strong", "", r.awb), el("small", "", [r.brand, r.city].filter(Boolean).join(" · ")));

    const tdIssue = el("td");
    tdIssue.append(el("span", "", reasons[r.reason] || label(r.reason)), el("small", "", `Attempt ${r.attempt_no || 1}${r.cod_amount ? " · ₹" + r.cod_amount : ""}`));

    const tdState = el("td");
    const stack = el("div", "state-stack");
    stack.append(statusBadge(r.status));
    if (r.owner === "human") stack.append(el("span", "chip chip-owner", "Human owned"));
    const ac = actionChip(r.action);
    if (ac) stack.append(ac);
    tdState.append(stack);

    const tdLang = el("td");
    tdLang.append(el("span", "lang-pill", langs[r.lang] || r.lang));

    const tdTime = el("td", "col-time muted", fmtTime(r.updated));
    const tdArrow = el("td", "col-arrow muted", "›");

    tr.append(tdShip, tdIssue, tdState, tdLang, tdTime, tdArrow);
    tr.onclick = () => choose(r.id);
    tr.onkeydown = e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        choose(r.id);
      }
    };
    tbody.append(tr);
  }

  if (!rows.length) {
    const tr = el("tr");
    const td = el("td", "empty-row muted", state.rows.length ? "No shipments match the current filters." : "No NDR shipments ingested yet.");
    td.colSpan = 6;
    tr.append(td);
    tbody.append(tr);
  }

  $("pagination").textContent = `${state.page + 1} / ${maxPage + 1}`;
  $("prev").disabled = state.page === 0;
  $("next").disabled = state.page >= maxPage;
}

function updateNavCounts() {
  $("all-count").textContent = state.rows.length;
  $("exception-count").textContent = state.rows.filter(isException).length;
  $("pending-count").textContent = state.rows.filter(isPendingWrite).length;
  $("resolved-count").textContent = state.rows.filter(r => r.status === "resolved").length;
}

async function refresh() {
  if (state.loading) return;
  state.loading = true;
  try {
    const data = await api("/api/ops");
    state.rows = data.shipments;

    const isDemo = data.mode === "demo";
    $("mode").textContent = isDemo ? "Synthetic demo" : "Live TMS";
    $("mode-dot").className = isDemo ? "dot-demo" : data.sync.error || data.sync.worker_error ? "dot-err" : "dot-live";
    $("mode-pill").textContent = isDemo ? "Demo mode" : "Live sandbox";
    $("mode-pill").className = "mode-pill " + (isDemo ? "pill-demo" : "pill-live");
    $("last-sync").textContent = data.sync.last_sync ? `Synced ${fmtTime(data.sync.last_sync)} (${data.sync.count} seen)` : isDemo ? "Seeded locally" : "Waiting for first sync";

    if (data.sync.error || data.sync.worker_error) {
      banner(data.sync.error || data.sync.worker_error, "err");
    } else if (data.sync.running) {
      banner("Syncing paginated TMS NDR feed…", "info");
    } else if (isDemo) {
      banner("Demo mode · synthetic shipments and local mock transport. Configure TMS_API_KEY and OPS_TOKEN in .env for the live sandbox.", "warn");
    } else {
      banner("");
    }

    updateNavCounts();
    renderMetrics(data.metrics);
    for (const [id, key, map] of [
      ["reason", "reason", reasons],
      ["status", "status", null],
      ["lang", "lang", langs],
      ["brand", "brand", null],
    ]) {
      updateFilterOptions(id, [...new Set(state.rows.map(r => r[key]).filter(Boolean))].sort(), map);
    }
    renderQueue();
    if (state.selected && !document.activeElement?.classList.contains("manual-input")) {
      await loadDetail();
    }
  } catch (e) {
    $("mode").textContent = "Auth required";
    $("mode-dot").className = "dot-err";
    $("mode-pill").textContent = "Disconnected";
    $("mode-pill").className = "mode-pill pill-err";
    banner(e.status === 401 ? "Operator token required. Click Access token to authenticate." : `${e.message} · check server status or operator access.`, "err");
  } finally {
    state.loading = false;
  }
}

async function choose(id) {
  state.selected = id;
  state.tab = "conversation";
  state.lastActionMsg = "";
  state.lastActionErr = "";
  state.lastMsgCount = -1;
  renderQueue();
  await loadDetail();
}

function makeBtn(text, fn, cls = "quiet") {
  const b = el("button", cls, text);
  b.type = "button";
  b.onclick = fn;
  return b;
}

async function runAction(path, body, okMsg) {
  state.lastActionErr = "";
  state.lastActionMsg = "";
  try {
    await api(`/api/ops/conversations/${state.selected}${path}`, "POST", body);
    state.lastActionMsg = okMsg || "";
    await refresh();
    await loadDetail();
  } catch (e) {
    state.lastActionErr = e.message;
    await loadDetail();
  }
}

function kvGrid(obj, exclude = []) {
  const entries = Object.entries(obj || {}).filter(([k, v]) => !exclude.includes(k) && v !== null && v !== undefined && v !== "");
  if (!entries.length) return el("span", "muted", "No details");
  const g = el("div", "kv-grid");
  for (const [k, v] of entries) {
    const row = el("div", "kv-item");
    const val = typeof v === "object" ? Object.entries(v).filter(([, iv]) => iv !== null && iv !== undefined && iv !== "").map(([ik, iv]) => `${label(ik)}: ${iv}`).join(" · ") : String(v);
    row.append(el("span", "kv-key", label(k)), el("span", "kv-val", val));
    g.append(row);
  }
  return g;
}

function verificationText(s) {
  const act = s.action;
  if (s.verified) return "TMS verified";
  if (act?.status === "ambiguous") return "Ambiguous — retrying same key";
  if (act?.status === "pending") return "Pending TMS write-back";
  if (act?.status === "review") return "Unverified — manual review required";
  if (act?.status === "blocked") return "Blocked by opt-out";
  return "Not yet verified";
}

async function loadDetail() {
  const id = state.selected;
  if (!id) return;
  let s;
  try {
    s = await api(`/api/ops/conversations/${id}`);
  } catch (e) {
    banner(e.message, "err");
    return;
  }
  if (id !== state.selected) return;

  const d = $("detail");
  const oldContent = d.querySelector(".detail-content");
  const oldScroll = oldContent ? oldContent.scrollTop : 0;
  const oldInput = d.querySelector(".manual-input");
  const draftText = oldInput ? oldInput.value : "";

  const h = el("div", "detail-header");
  const top = el("div", "detail-top");
  const titleWrap = el("div");
  titleWrap.append(el("h2", "", s.awb), el("p", "detail-sub", `${s.brand} · ${reasons[s.reason] || label(s.reason)}`));
  top.append(titleWrap, statusBadge(s.status));
  h.append(top);

  const meta = el("div", "meta-chips");
  if (s.city) meta.append(el("span", "meta-chip", s.city));
  meta.append(el("span", "meta-chip", langs[s.lang] || s.lang));
  meta.append(el("span", "meta-chip", `Attempt ${s.attempt_no || 1}`));
  meta.append(el("span", "meta-chip", s.cod_amount ? `${s.payment_mode} · ₹${s.cod_amount}` : s.payment_mode || "COD"));
  meta.append(el("span", "meta-chip", `Created ${fmt(s.created)}`));
  h.append(meta);

  const actions = el("div", "actions");
  const link = el("a", "quiet", "Open customer chat ↗");
  link.href = `/chat/${id}`;
  link.target = "_blank";
  link.rel = "noopener";
  actions.append(link);

  if (s.owner === "agent" && !CLOSED_STATES.has(s.status)) {
    actions.append(makeBtn("Take over", () => runAction("/takeover", undefined, "Conversation transferred to operations.")));
  }
  const retryable = s.actions.filter(a => ["pending", "ambiguous", "review"].includes(a.status));
  if (retryable.length) {
    const tries = retryable[0].attempts || 0;
    actions.append(makeBtn(`Retry same action${tries ? ` (${tries})` : ""}`, () => runAction("/retry", undefined, "Retry dispatched using the same idempotency key."), "primary"));
  }
  h.append(actions);

  if (state.lastActionErr) h.append(el("div", "inline-alert err", state.lastActionErr));
  else if (state.lastActionMsg) h.append(el("div", "inline-alert ok", state.lastActionMsg));

  const context = el("div", "context");
  const ctxHead = el("div", "ctx-head");
  ctxHead.append(
    el("span", "chip " + (s.owner === "human" ? "chip-owner" : "chip-muted"), `Owner: ${label(s.owner)}`),
    el("span", "chip " + (s.verified ? "chip-ok" : s.action?.status === "review" ? "chip-err" : s.action ? "chip-warn" : "chip-muted"), verificationText(s)),
  );
  context.append(ctxHead);
  const outcomeRow = el("div", "ctx-outcome");
  outcomeRow.append(el("strong", "", "Outcome: "), el("span", "", label(s.outcome || s.draft?.kind || "not collected")));
  context.append(outcomeRow);
  if (s.draft?.payload && Object.keys(s.draft.payload).length) {
    context.append(kvGrid(s.draft.payload, ["note"]));
  }

  const tabs = el("div", "detail-tabs");
  const tabLabels = {
    conversation: `Conversation (${s.messages.length})`,
    timeline: `Timeline (${s.timeline.length})`,
    "write-back": `Write-back (${s.actions.length})`,
  };
  for (const k of ["conversation", "timeline", "write-back"]) {
    const b = el("button", "tab" + (state.tab === k ? " active" : ""), tabLabels[k]);
    b.type = "button";
    b.onclick = () => {
      state.tab = k;
      loadDetail();
    };
    tabs.append(b);
  }

  const content = el("div", "detail-content");
  if (state.tab === "conversation") {
    if (!s.messages.length) {
      content.append(el("p", "muted pad-sm", "No messages exchanged yet."));
    }
    for (const m of s.messages) {
      const b = el("div", "bubble " + m.role);
      b.append(el("div", "bubble-text", m.text), el("small", "", `${label(m.role)} · ${fmt(m.at)}`));
      content.append(b);
    }
  } else if (state.tab === "timeline") {
    const timeline = el("div", "timeline");
    for (const e of s.timeline) {
      const v = el("div", "event");
      const eHead = el("div", "event-head");
      eHead.append(el("strong", "", label(e.type)), el("span", "", fmt(e.at)));
      v.append(eHead, kvGrid(e.detail));
      timeline.append(v);
    }
    content.append(timeline);
  } else {
    if (!s.actions.length) {
      content.append(el("p", "muted pad-sm", "No TMS write-back has been initiated for this shipment."));
    }
    for (const a of s.actions) {
      const card = el("div", "action-card");
      const head = el("div", "action-card-head");
      head.append(el("strong", "", label(a.kind)), statusBadge(a.status === "verified" ? "resolved" : a.status === "review" ? "escalated" : a.status === "blocked" ? "opted_out" : a.status));
      const metaRow = el("div", "action-meta");
      metaRow.append(
        el("span", "meta-chip mono", `key: ${a.key_prefix || "—"}…`),
        el("span", "meta-chip", `${a.attempts} attempt${a.attempts === 1 ? "" : "s"}`),
      );
      if (["pending", "ambiguous"].includes(a.status) && a.next_retry) {
        metaRow.append(el("span", "meta-chip", `Next retry ${fmtTime(a.next_retry)}`));
      }
      card.append(head, metaRow, kvGrid(a.payload));
      if (a.error) card.append(el("div", "inline-alert err", `Last error: ${a.error}`));
      content.append(card);
    }
  }

  d.replaceChildren(h, context, tabs, content);

  if (s.owner === "human" && !CLOSED_STATES.has(s.status)) {
    const f = el("form", "manual");
    const i = el("input", "manual-input");
    i.placeholder = "Send an operator message (no discounts/refunds)…";
    i.required = true;
    i.maxLength = 2000;
    i.value = draftText;
    const b = el("button", "primary", "Send");
    b.type = "submit";
    f.append(i, b);
    f.onsubmit = async e => {
      e.preventDefault();
      const val = i.value.trim();
      if (!val) return;
      b.disabled = true;
      i.value = "";
      await runAction("/messages", { text: val }, "Operator message sent.");
      b.disabled = false;
    };
    d.append(f);
  } else if (CLOSED_STATES.has(s.status)) {
    d.append(el("div", "detail-foot", `Conversation ${label(s.status)}. Automated and manual outreach are stopped.`));
  }

  if (state.tab === "conversation" && state.lastMsgCount !== s.messages.length) {
    content.scrollTop = content.scrollHeight;
    state.lastMsgCount = s.messages.length;
  } else {
    content.scrollTop = oldScroll;
  }
}

for (const id of ["search", "reason", "status", "lang", "brand", "sort"]) {
  $(id).addEventListener(id === "search" ? "input" : "change", () => {
    state.page = 0;
    renderQueue();
  });
}
$("clear-filters").onclick = () => {
  $("search").value = "";
  for (const id of ["reason", "status", "lang", "brand"]) $(id).value = "";
  state.page = 0;
  renderQueue();
};
$("prev").onclick = () => {
  state.page = Math.max(0, state.page - 1);
  renderQueue();
};
$("next").onclick = () => {
  state.page++;
  renderQueue();
};

const views = {
  all: "Recovery queue",
  exceptions: "Exceptions",
  pending: "Pending & ambiguous writes",
  resolved: "Resolved recoveries",
};
for (const k of Object.keys(views)) {
  $(`${k}-nav`).onclick = () => {
    state.view = k;
    state.page = 0;
    for (const v of Object.keys(views)) $(`${v}-nav`).classList.toggle("active", v === k);
    $("queue-title").textContent = views[k];
    renderQueue();
  };
}

$("sync").onclick = async () => {
  if (state.syncing) return;
  state.syncing = true;
  $("sync").disabled = true;
  $("sync").textContent = "Syncing…";
  try {
    await api("/api/ops/sync", "POST");
    banner("TMS sync requested. Refreshing queue…", "info");
    setTimeout(refresh, 700);
  } catch (e) {
    banner(e.message, "err");
  } finally {
    state.syncing = false;
    $("sync").disabled = false;
    $("sync").textContent = "↻ Sync TMS";
  }
};

function openTokenModal() {
  $("token-input").value = "";
  $("token-modal").classList.remove("hidden");
  $("token-input").focus();
}
function closeTokenModal() {
  $("token-modal").classList.add("hidden");
  $("token-input").value = "";
}
$("token").onclick = openTokenModal;
$("token-close").onclick = closeTokenModal;
$("token-modal").onclick = e => {
  if (e.target === $("token-modal")) closeTokenModal();
};
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !$("token-modal").classList.contains("hidden")) closeTokenModal();
});
$("token-clear").onclick = () => {
  state.token = "";
  sessionStorage.removeItem("ops-token");
  closeTokenModal();
  refresh();
};
$("token-form").onsubmit = e => {
  e.preventDefault();
  const val = $("token-input").value.trim();
  state.token = val;
  if (val) sessionStorage.setItem("ops-token", val);
  else sessionStorage.removeItem("ops-token");
  closeTokenModal();
  refresh();
};

refresh();
setInterval(refresh, 5000);
