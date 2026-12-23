"use strict";

const chatEl = document.getElementById("chat");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendBtn = document.getElementById("send");
const statusEl = document.getElementById("status");
const suggestionsEl = document.getElementById("suggestions");

let sessionId = null;

const SAMPLES = [
  "Which hubs in the Midwest are most exposed to winter disruption?",
  "Compare Miami and Houston on hurricane and flood exposure.",
  "What percentage of days in Denver last year had snowfall?",
  "Why is the Dallas hub's weather disruption risk high?",
];

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function scrollDown() { chatEl.scrollTop = chatEl.scrollHeight; }

function addUser(text) {
  chatEl.appendChild(el("div", "msg user", text));
  scrollDown();
}

function addThinking() {
  const m = el("div", "msg agent thinking");
  m.innerHTML = 'Analyzing <span class="dot">.</span><span class="dot">.</span><span class="dot">.</span>';
  chatEl.appendChild(m);
  scrollDown();
  return m;
}

function renderAgent(container, data, toolCalls) {
  container.className = "msg agent";
  container.textContent = data.answer || "(no answer)";

  const meta = el("div", "meta");

  if (data.metrics_cited && data.metrics_cited.length) {
    const chips = el("div", "chips");
    data.metrics_cited.forEach((m) => {
      const label = m.hub ? `${m.hub}: ${m.label} = ${m.value}` : `${m.label} = ${m.value}`;
      chips.appendChild(el("span", "chip metric-chip", label));
    });
    meta.appendChild(chips);
  }

  if (data.assumptions && data.assumptions.length) {
    const d = el("details");
    d.appendChild(el("summary", null, "Assumptions & uncertainty"));
    const ul = el("ul");
    data.assumptions.forEach((a) => ul.appendChild(el("li", null, a)));
    d.appendChild(ul);
    meta.appendChild(d);
  }

  if (toolCalls && toolCalls.length) {
    const d = el("details", "trace");
    d.appendChild(el("summary", null, `Tool trace (${toolCalls.length})`));
    const ul = el("ul");
    toolCalls.forEach((c) => {
      const li = el("li");
      li.appendChild(el("code", null, c.tool));
      const hasArgs = c.args && Object.keys(c.args).length;
      const argsText = hasArgs
        ? " " + Object.entries(c.args)
            .map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")
        : " (no args)";
      li.appendChild(el("span", "trace-args", argsText)); // textContent = safe
      ul.appendChild(li);
    });
    d.appendChild(ul);
    meta.appendChild(d);
  }

  if (data.follow_ups && data.follow_ups.length) {
    const f = el("div", "followups");
    data.follow_ups.forEach((q) => {
      const b = el("button", "followup", q);
      b.onclick = () => submitMessage(q);
      f.appendChild(b);
    });
    meta.appendChild(f);
  }

  container.appendChild(meta);
  scrollDown();
}

async function submitMessage(text) {
  if (!text.trim()) return;
  input.value = "";
  sendBtn.disabled = true;
  addUser(text);
  const thinking = addThinking();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: sessionId }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      thinking.className = "msg error";
      thinking.textContent = "⚠️ " + (err.detail || "Request failed");
      return;
    }
    const data = await res.json();
    sessionId = data.session_id;
    renderAgent(thinking, data.response, data.tool_calls);
  } catch (e) {
    thinking.className = "msg error";
    thinking.textContent = "⚠️ Network error: " + e.message;
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  submitMessage(input.value);
});

SAMPLES.forEach((q) => {
  const b = el("button", "suggestion", q);
  b.onclick = () => submitMessage(q);
  suggestionsEl.appendChild(b);
});

(async function init() {
  try {
    const h = await (await fetch("/api/health")).json();
    if (h.llm_configured) {
      statusEl.textContent = "● " + h.model;
      statusEl.className = "status ok";
    } else {
      statusEl.textContent = "⚠ no API key";
      statusEl.className = "status warn";
    }
  } catch {
    statusEl.textContent = "offline";
    statusEl.className = "status warn";
  }
  chatEl.appendChild(
    el("div", "msg agent",
      "Hi! I assess weather-disruption risk across 12 US distribution hubs. " +
      "Ask me to rank hubs, compare two, look up a weather stat, or explain why a " +
      "hub is risky. Try a suggestion below to get started.")
  );
})();
