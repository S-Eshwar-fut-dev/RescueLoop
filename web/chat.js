"use strict";
const $ = id => document.getElementById(id);
const id = location.pathname.split("/").pop();
let sending = false;
let lastKey = "";

const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
};

function showError(msg) {
  $("chat-error").textContent = msg || "";
  $("chat-error").classList.toggle("hidden", !msg);
}

async function load(body) {
  try {
    const r = await fetch(
      "/api/chat/" + encodeURIComponent(id),
      body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined,
    );
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || "Unable to load conversation");
    }
    const s = await r.json();
    $("title").textContent = `${s.brand} · Dellivery`;
    $("subtitle").textContent = s.owner === "human" ? "Operations desk" : "Delivery assistant";
    $("connection").textContent = s.status.replaceAll("_", " ");
    $("connection").className = "chat-status " + (s.status === "resolved" ? "cs-ok" : ["opted_out", "suppressed", "closed_politely", "closed_external"].includes(s.status) ? "cs-muted" : ["pending", "ambiguous", "escalated"].includes(s.status) ? "cs-warn" : "");

    const renderKey = `${s.messages.length}:${s.messages[s.messages.length - 1]?.at || 0}`;
    if (renderKey !== lastKey) {
      const box = $("chat-messages");
      box.replaceChildren();
      if (!s.messages.length) {
        box.append(el("p", "muted pad-sm", "No messages yet."));
      }
      for (const msg of s.messages) {
        const b = el("div", "bubble " + msg.role);
        b.append(
          el("div", "bubble-text", msg.text),
          el("small", "", `${msg.role === "operator" ? "Support" : msg.role === "agent" ? "Assistant" : "You"} · ${new Date(msg.at * 1000).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" })}`),
        );
        box.append(b);
      }
      box.scrollTop = box.scrollHeight;
      lastKey = renderKey;
    }

    const closed = ["opted_out", "suppressed", "closed_politely", "closed_external"].includes(s.status);
    $("chat-input").disabled = closed;
    $("chat-send").disabled = closed || sending;
    $("chat-input").placeholder = closed ? "Conversation closed" : "Type a message in English, हिंदी, தமிழ் or Hinglish…";
    showError("");
  } catch (e) {
    showError(e.message || "Connection interrupted. Please try again.");
  }
}

$("chat-form").onsubmit = async e => {
  e.preventDefault();
  if (sending) return;
  const text = $("chat-input").value.trim();
  if (!text) return;
  sending = true;
  $("chat-send").disabled = true;
  $("chat-send").textContent = "Sending…";
  $("chat-input").value = "";
  await load({ text });
  sending = false;
  $("chat-send").textContent = "Send ↗";
  await load();
};

load();
setInterval(() => {
  if (!sending) load();
}, 3500);
