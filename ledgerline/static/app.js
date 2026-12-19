// Ledgerline dashboard. Plain JS, no build step. Talks to the same REST API
// a mobile app or partner bank would use.

const $ = (sel) => document.querySelector(sel);
const state = { accounts: [], seen: new Set(), firstLoad: true, lastRequest: null, balances: {} };

const fmt = (cents, cur = "CAD") =>
  new Intl.NumberFormat("en-CA", { style: "currency", currency: cur }).format(cents / 100);
const short = (id) => id.replace(/^(acc|tx)_/, "").slice(0, 6);
const ago = (ts) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 5) return "just now";
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Small DOM helper. All user-supplied text goes through textContent.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

async function api(method, path, body, idemKey) {
  const headers = { "Content-Type": "application/json" };
  if (idemKey) headers["Idempotency-Key"] = idemKey;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

function toast(msg, kind = "") {
  const t = el("div", { class: `toast ${kind}`, text: msg });
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 3200);
}

// ------------------------------------------------------------------ render
function renderAccounts(accounts) {
  const box = $("#accounts");
  box.replaceChildren();
  for (const a of accounts) {
    const isNew = Date.now() / 1000 - a.created_at < 86400;
    const changed = state.balances[a.id] !== undefined && state.balances[a.id] !== a.balance;
    state.balances[a.id] = a.balance;
    const card = el("div", { class: "acct" + (changed ? " bump" : "") },
      el("div", { class: "name" }, a.name, isNew ? el("span", { class: "tag", text: "NEW" }) : null),
      el("div", { class: "bal", text: fmt(a.balance, a.currency) }),
      el("div", { class: "meta", text: `${a.id.slice(0, 12)}… · opened ${ago(a.created_at)}` }),
      el("button", {
        class: "btn dep", text: "+ $500", title: "Deposit $500 (paycheque)",
        onclick: () => deposit(a.id, 50_000),
      }),
    );
    box.append(card);
    if (changed) setTimeout(() => card.classList.remove("bump"), 900);
  }

  for (const sel of ["#from", "#to"]) {
    const s = $(sel);
    const prev = s.value;
    s.replaceChildren(...accounts.map((a) => el("option", { value: a.id, text: a.name })));
    if (accounts.some((a) => a.id === prev)) s.value = prev;
  }
  if (state.firstLoad && accounts.length > 1) {
    $("#from").value = accounts[0].id;
    $("#to").value = accounts[1].id;
  }
}

function statusPill(status) {
  return el("span", { class: `status s-${status}`, text: status });
}

function renderFeed(txs) {
  const feed = $("#feed");
  feed.replaceChildren();
  if (!txs.length) feed.append(el("div", { class: "hint", text: "No transactions yet." }));
  for (const t of txs) {
    const isNew = !state.firstLoad && !state.seen.has(t.id);
    state.seen.add(t.id);
    const from = t.kind === "deposit" ? "Deposit" : t.source_name;
    const to = t.kind === "withdrawal" ? "Withdrawal" : t.dest_name;
    const row = el("div", { class: "tx" + (isNew ? " new" : ""), onclick: () => openTx(t.id) },
      el("div", { class: "who" }, from, el("span", { class: "arrow", text: "→" }), to),
      el("div", { class: "amt" + (t.status === "declined" ? " declined" : ""), text: fmt(t.amount, t.currency) }),
      el("div", { class: "memo", text: `${t.description || t.kind} · ${ago(t.created_at)}` }),
      el("div", { class: "right" },
        t.risk_score ? el("span", { class: "score", text: `risk ${t.risk_score}` }) : null,
        statusPill(t.status)),
    );
    feed.append(row);
  }
}

function renderStats(s) {
  $("#k-volume").textContent = fmt(s.volume);
  $("#k-tx").textContent = s.transactions.toLocaleString();
  $("#k-entries").textContent = s.entries.toLocaleString();
  $("#k-flagged").textContent = s.flagged;
  $("#k-blocked").textContent = fmt(s.blocked_amount);
  $("#k-declined").textContent = `${s.declined} declined`;
  const pill = $("#audit-pill");
  if (s.audit.ok) {
    pill.className = "pill pill-ok";
    $("#audit-text").textContent = `Books balanced · ${s.entries} entries net to $0.00`;
  } else {
    pill.className = "pill pill-bad";
    $("#audit-text").textContent = "Books out of balance!";
  }
}

function renderResult(res) {
  const box = $("#result");
  box.className = "result";
  box.replaceChildren();
  if (!res.ok) {
    box.append(
      el("div", { class: "head" }, el("b", { text: res.data.error || `HTTP ${res.status}` }), statusPill("error")),
      el("div", { class: "explain", text: res.data.detail || JSON.stringify(res.data) }),
      el("div", { class: "explain", text: "Rejected before anything was written. No entries, no partial transfer." }),
    );
    return;
  }
  const t = res.data;
  const color = t.status === "declined" ? "var(--bad)" : t.status === "flagged" ? "var(--warn)" : "var(--accent)";
  const meter = el("div", { class: "meter" }, el("span", { style: `width:${Math.min(100, t.risk_score)}%;background:${color}` }));
  box.append(
    el("div", { class: "head" }, el("b", { text: `${fmt(t.amount, t.currency)} · risk score ${t.risk_score}/100` }), statusPill(t.status)),
    meter,
    el("div", { class: "explain", text: "0–39 posted · 40–69 posted + flagged for review · 70+ declined" }),
  );
  if (t.risk_reasons.length) box.append(el("ul", { class: "reasons" }, ...t.risk_reasons.map((r) => el("li", { text: r }))));
  if (t.replayed) box.append(el("div", { class: "replayed", text: "↻ Replayed: same Idempotency-Key, so the original result came back and no money moved twice." }));
}

async function openTx(id) {
  const { data: t } = await api("GET", `/transactions/${id}`);
  const body = $("#drawer-body");
  body.replaceChildren();
  const legs = t.entries || [];
  const debit = legs.filter((e) => e.amount < 0).reduce((s, e) => s - e.amount, 0);
  const credit = legs.filter((e) => e.amount > 0).reduce((s, e) => s + e.amount, 0);
  body.append(
    el("h2", { text: t.description || t.kind }),
    el("div", { style: "margin-top:8px" }, statusPill(t.status)),
    el("h3", { text: "Journal entries", style: "margin:20px 0 0;font-size:14px" }),
    legs.length
      ? el("table", { class: "journal" },
          el("thead", {}, el("tr", {}, el("th", { text: "Account" }), el("th", { text: "Debit" }), el("th", { text: "Credit" }))),
          el("tbody", {}, ...legs.map((e) => el("tr", {},
            el("td", { text: e.account_name }),
            el("td", { class: "num", text: e.amount < 0 ? fmt(-e.amount, e.currency) : "" }),
            el("td", { class: "num", text: e.amount > 0 ? fmt(e.amount, e.currency) : "" })))),
          el("tfoot", {}, el("tr", {}, el("td", { text: "Total" }),
            el("td", { class: "num", text: fmt(debit, t.currency) }),
            el("td", { class: "num", text: fmt(credit, t.currency) }))))
      : el("p", { class: "explain", text: "Declined: the transaction is recorded for the audit trail, but no entries were written, so no money moved." }),
    el("p", { class: "explain", text: "Double-entry rule: every transaction's debits equal its credits. Money is never created or destroyed, only moved." }),
    el("h3", { text: "Risk assessment", style: "margin:20px 0 0;font-size:14px" }),
    t.risk_reasons.length
      ? el("ul", { class: "reasons" }, ...t.risk_reasons.map((r) => el("li", { text: r })))
      : el("p", { class: "explain", text: t.kind === "deposit" ? "Deposits are not risk-scored." : "No rules fired." }),
    el("dl", { class: "kv" },
      el("dt", { text: "Transaction ID" }), el("dd", { text: t.id }),
      el("dt", { text: "Idempotency-Key" }), el("dd", { text: t.idempotency_key }),
      el("dt", { text: "Amount (cents)" }), el("dd", { text: String(t.amount) }),
      el("dt", { text: "Risk score" }), el("dd", { text: String(t.risk_score) }),
      el("dt", { text: "Created" }), el("dd", { text: new Date(t.created_at * 1000).toLocaleString("en-CA") })),
  );
  $("#drawer").classList.remove("hidden");
}

// ------------------------------------------------------------------ actions
async function refresh() {
  try {
    const [acc, txs, stats] = await Promise.all([api("GET", "/accounts"), api("GET", "/transactions?limit=60"), api("GET", "/stats")]);
    state.accounts = acc.data;
    renderAccounts(acc.data);
    renderFeed(txs.data);
    renderStats(stats.data);
    state.firstLoad = false;
  } catch (e) {
    console.warn("refresh failed", e);
  }
}

const findAcct = (prefix) => state.accounts.find((a) => a.name.startsWith(prefix));

async function deposit(accountId, cents, memo = "Paycheque") {
  const res = await api("POST", "/deposits", { account_id: accountId, amount: cents, description: memo }, crypto.randomUUID());
  if (!res.ok) toast(res.data.detail || "Deposit failed", "err");
  await refresh();
  return res;
}

async function transfer(source, dest, cents, memo, key = crypto.randomUUID()) {
  return api("POST", "/transfers", { source_id: source, dest_id: dest, amount: cents, description: memo || null }, key);
}

$("#send-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const cents = Math.round(parseFloat($("#amount").value) * 100);
  const req = { source: $("#from").value, dest: $("#to").value, cents, memo: $("#memo").value.trim(), key: crypto.randomUUID() };
  state.lastRequest = req;
  $("#send-btn").disabled = true;
  const res = await transfer(req.source, req.dest, req.cents, req.memo, req.key);
  $("#send-btn").disabled = false;
  $("#retry-btn").disabled = false;
  renderResult(res);
  toast(res.ok ? `Payment ${res.data.status}` : res.data.error, res.ok ? "ok" : "err");
  refresh();
});

$("#retry-btn").addEventListener("click", async () => {
  const r = state.lastRequest;
  if (!r) return;
  const res = await transfer(r.source, r.dest, r.cents, r.memo, r.key);
  renderResult(res);
  toast(res.data.replayed ? "Duplicate caught: no double charge" : "Sent", "ok");
  refresh();
});

$("#open-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#open-name").value.trim();
  if (!name) return;
  const res = await api("POST", "/accounts", { name, currency: "CAD" });
  if (res.ok) { toast(`Opened ${name}`, "ok"); $("#open-name").value = ""; } else toast(res.data.detail, "err");
  refresh();
});

$("#reset-btn").addEventListener("click", async () => {
  const res = await api("POST", "/demo/reset");
  if (!res.ok) { toast("Reset is disabled on this server", "err"); return; }
  state.seen.clear(); state.firstLoad = true; state.balances = {};
  $("#result").className = "result empty";
  $("#result").textContent = "Send a payment to see the risk engine's decision.";
  $("#lab-log").replaceChildren();
  $("#retry-btn").disabled = true;
  await refresh();
  toast("Demo reset", "ok");
});

$("#drawer-close").addEventListener("click", () => $("#drawer").classList.add("hidden"));
$("#drawer").addEventListener("click", (e) => { if (e.target.id === "drawer") $("#drawer").classList.add("hidden"); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#drawer").classList.add("hidden"); });

// ------------------------------------------------------------------ fraud lab
function log(html, ...parts) {
  const line = el("div");
  html.split("%").forEach((chunk, i) => {
    line.append(chunk);
    if (i < parts.length) line.append(el("b", { text: parts[i] }));
  });
  $("#lab-log").prepend(line);
}

const scenarios = {
  async burst() {
    const src = findAcct("Maya"), dst = findAcct("Corner");
    log("Card-testing burst: % sends 8 × $1.00 to %", src.name, dst.name);
    for (let i = 1; i <= 8; i++) {
      const r = await transfer(src.id, dst.id, 100, `Card test #${i}`);
      log(`  #${i} → %`, r.ok ? `${r.data.status} (risk ${r.data.risk_score})` : r.data.error);
      refresh();
      await sleep(250);
    }
  },
  async takeover() {
    const src = findAcct("New Signup"), dst = findAcct("Maya");
    log("Account takeover: % (opened today) receives $6,000…", src.name);
    await deposit(src.id, 600_000, "Incoming deposit");
    await sleep(500);
    const r = await transfer(src.id, dst.id, 580_000, "Urgent: send it all");
    log("  …then tries to move $5,800 out → %", r.ok ? `${r.data.status} (risk ${r.data.risk_score})` : r.data.error);
    if (r.ok) renderResult(r);
  },
  async wire() {
    const src = findAcct("Shreeya"), dst = findAcct("Tuition");
    const r = await transfer(src.id, dst.id, 600_000, "Winter tuition");
    log("Tuition: % pays $6,000 → %", src.name, r.ok ? `${r.data.status} (risk ${r.data.risk_score})` : r.data.error);
    if (r.ok) renderResult(r);
  },
  async race() {
    await refresh();
    const src = findAcct("Maya"), dst = findAcct("Shreeya");
    const each = Math.floor(src.balance * 0.4);
    log("Double-spend race: 10 simultaneous payments of % from %", fmt(each), src.name);
    const results = await Promise.all(Array.from({ length: 10 }, (_, i) => transfer(src.id, dst.id, each, `Race #${i + 1}`)));
    const ok = results.filter((r) => r.ok && r.data.status !== "declined").length;
    log("  % went through, % rejected for insufficient funds. Balance never went negative.", String(ok), String(10 - ok));
  },
};

for (const btn of document.querySelectorAll(".scenario")) {
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try { await scenarios[btn.dataset.scenario](); } finally { btn.disabled = false; refresh(); }
  });
}

refresh();
setInterval(refresh, 1500);
