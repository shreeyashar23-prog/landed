// Ledgerline dashboard. Plain JS, no build step; every number comes from the API.
"use strict";

const $ = (s) => document.querySelector(s);
const cad = (v, d = 2) => "C$" + Number(v).toLocaleString("en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
const inr = (v, d = 0) => "₹" + Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (v, d = 2) => (v * 100).toFixed(d) + "%";
const num = (v, d = 4) => Number(v).toFixed(d);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ordinal = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const c of kids) if (c != null) n.append(c);
  return n;
}
const td = (text, cls = "") => el("td", { class: cls, text });

async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

const state = { market: null, providers: [], mid: null, compare: null, selected: null, horizon: "5", windowName: "3y", journalId: null };

// ------------------------------------------------------------------ header
function renderTicker() {
  const m = state.market;
  const y = m.windows["1y"];
  $("#ticker").replaceChildren(
    ...[
      ["Bank of Canada, " + m.latest.date, "₹" + num(m.latest.rate, 2) + " / C$"],
      ["Mid-market in quote snapshot", "₹" + num(state.mid, 2)],
      ["1-year range", `₹${num(y.low, 2)}–${num(y.high, 2)}`],
      ["Today vs last 12 months", ordinal(Math.round(m.percentile_1y * 100)) + " percentile"],
      ["Volatility (1y, annualised)", pct(y.annual_vol, 1)],
    ].map(([l, v]) => el("div", {}, el("b", { text: v }), l)),
  );
}

// ------------------------------------------------------- 1. where it goes
async function loadCompare() {
  const amount = Math.max(50, Number($("#amount").value) || 1000);
  document.querySelectorAll("#amount-chips button").forEach((b) => b.classList.toggle("on", Number(b.dataset.v) === amount));
  const c = await get(`/api/compare?amount=${amount}`);
  state.compare = c;
  const rows = c.rows;
  if (!state.selected || !rows.some((r) => r.provider === state.selected)) state.selected = rows[rows.length - 1].provider;
  const best = rows[0], worst = rows[rows.length - 1];
  const bank = rows.filter((r) => r.kind === "bank").sort((a, b) => a.total_cost - b.total_cost)[0];

  $("#compare-lede").innerHTML =
    `Sending <b>${cad(amount, 0)}</b>, the cheapest option is <b>${esc(best.provider)}</b> at <b>${cad(best.total_cost)}</b> all-in ` +
    `(${pct(best.total_cost_pct)}). ` +
    (bank ? `<b>${esc(bank.provider)}</b> charges no visible fee but keeps <b>${cad(bank.fx_markup_cost)}</b> in the exchange rate, so your family receives ` +
      `<b>${inr(best.inr_delivered - bank.inr_delivered)} less</b> than with ${esc(best.provider)}.` : "");

  const max = Math.max(...rows.map((r) => r.total_cost));
  const box = $("#cost-bars");
  box.replaceChildren();
  for (const r of rows) {
    const feeW = (Math.max(r.fee, 0) / max) * 100, mkW = (Math.max(r.fx_markup_cost, 0) / max) * 100;
    const track = el("div", { class: "track" },
      feeW > 0 ? el("div", { class: "seg-fee", style: `width:${feeW}%` }) : null,
      mkW > 0 ? el("div", { class: "seg-markup", style: `width:${mkW}%` }) : null);
    track.addEventListener("mousemove", (ev) => Tip.show(
      `<div>${esc(r.provider)}</div>Fee <b>${cad(r.fee)}</b><br>Hidden markup <b>${cad(r.fx_markup_cost)}</b> (${pct(r.markup_pct)})<br>Total <b>${cad(r.total_cost)}</b>`, ev));
    track.addEventListener("mouseleave", Tip.hide);
    box.append(el("div", { class: "name" }, r.provider, el("small", { text: r.kind })), track, el("div", { class: "val", text: cad(r.total_cost) }));
  }

  const tb = $("#compare-table tbody");
  tb.replaceChildren();
  for (const r of rows) {
    const tr = el("tr", { class: (r === best ? "best " : "") + (r.provider === state.selected ? "sel" : "") },
      el("td", {}, r.provider, r.notes ? el("div", { class: "small", text: r.notes }) : null),
      td(cad(r.fee), "n"), td("₹" + num(r.amount > 0 ? r.inr_delivered / (r.amount - r.fee) : 0, 2), "n"),
      td(pct(r.markup_pct), "n"), td(`${cad(r.total_cost)} (${pct(r.total_cost_pct)})`, "n"),
      td(inr(r.inr_delivered), "n"), td(r === best ? "best" : "−" + inr(best.inr_delivered - r.inr_delivered), "n" + (r === best ? " pos" : " neg")));
    tr.addEventListener("click", () => { state.selected = r.provider; renderMaths(); loadCompareSelection(); });
    tb.append(tr);
  }
  renderMaths();
  $("#compare-source").textContent = `Mid-market ₹${num(c.mid, 4)} per C$ (${c.mid_source}). Bank of Canada daily average on ${c.boc_latest.date}: ₹${num(c.boc_latest.rate, 4)}.`;
}

function loadCompareSelection() {
  document.querySelectorAll("#compare-table tbody tr").forEach((tr, i) =>
    tr.classList.toggle("sel", state.compare.rows[i].provider === state.selected));
}

function renderMaths() {
  const r = state.compare.rows.find((x) => x.provider === state.selected);
  const mid = state.compare.mid;
  const rate = r.inr_delivered / (r.amount - r.fee);
  $("#maths-provider").textContent = r.provider;
  $("#maths-body").replaceChildren(el("div", { class: "eq" }));
  $("#maths-body .eq").innerHTML = [
    `<span class="c">money in, after the fee</span>    ${cad(r.amount)} − ${cad(r.fee)} = ${cad(r.amount - r.fee)}`,
    `<span class="c">rupees delivered</span>           ${cad(r.amount - r.fee)} × ₹${num(rate)} = ${inr(r.inr_delivered, 2)}`,
    `<span class="c">at the real (mid) rate</span>     ${cad(r.amount)} × ₹${num(mid)} = ${inr(r.ideal_inr, 2)}`,
    `<span class="c">markup</span>                     1 − ${num(rate)} / ${num(mid)} = ${pct(r.markup_pct, 3)}`,
    `<span class="c">hidden cost</span>                ${cad(r.amount - r.fee)} × ${pct(r.markup_pct, 3)} = ${cad(r.fx_markup_cost)}`,
    `<span class="c">total cost</span>                 ${cad(r.fee)} + ${cad(r.fx_markup_cost)} = <b>${cad(r.total_cost)}</b>  (${pct(r.total_cost_pct)} of what you sent)`,
    `<span class="c">check</span>                      ${cad(r.amount)} − ${inr(r.inr_delivered, 2)} / ${num(mid)} = ${cad(r.amount - r.inr_delivered / mid)}`,
  ].join("\n");
}

// ---------------------------------------------- 2. cheapest at every amount
async function loadCurves() {
  const c = await get("/api/curves");
  state.curves = c;
  const sel = $("#curve-provider");
  if (!sel.options.length) {
    for (const name of Object.keys(c.cost_pct)) sel.append(el("option", { value: name, text: name }));
    sel.value = "Royal Bank of Canada" in c.cost_pct ? "Royal Bank of Canada" : Object.keys(c.cost_pct)[0];
    sel.addEventListener("change", drawCurves);
  }
  drawCurves();
  $("#switches").replaceChildren(...c.switches.map((s) =>
    el("li", { text: `Around ${cad(s.amount, 0)}, the cheapest option changes from ${s.from} to ${s.to}.` })));
}

function drawCurves() {
  const c = state.curves;
  const hl = $("#curve-provider").value;
  const env = c.amounts.map((a, i) => [a, c.cost_pct[c.winner[i]][i]]);
  const series = Object.entries(c.cost_pct).filter(([n]) => n !== hl).map(([n, ys]) => ({
    name: n, points: c.amounts.map((a, i) => [a, ys[i]]), color: "#b9b3a6", width: 1, opacity: 0.9,
  }));
  series.push({ name: "Cheapest", points: env, color: "#1c1b19", width: 2.5, label: "Cheapest" });
  series.push({ name: hl, points: c.amounts.map((a, i) => [a, c.cost_pct[hl][i]]), color: "#f47230", width: 2, label: hl });
  lineChart($("#curve-chart"), {
    series, yMin: 0, yMax: Math.min(0.06, Math.max(...series.flatMap((s) => s.points.map((p) => p[1])))),
    xFmt: (v) => "$" + (v >= 1000 ? v / 1000 + "k" : v), yFmt: (v) => (v * 100).toFixed(1) + "%", rightPad: 140,
    snap: (x) => c.amounts.reduce((a, b) => (Math.abs(b - x) < Math.abs(a - x) ? b : a)),
    tooltip: (x) => {
      const i = c.amounts.indexOf(x);
      const ranked = Object.entries(c.cost_pct).map(([n, ys]) => [n, ys[i]]).sort((a, b) => a[1] - b[1]);
      return `<div>Sending <b>${cad(x, 0)}</b></div>` + ranked.map(([n, v]) =>
        `${n === hl ? "▸ " : ""}${esc(n)}: <b>${pct(v)}</b> (${cad(v * x)})`).join("<br>");
    },
  });
}

// ------------------------------------------------------------- 3. risk
function renderRisk() {
  const m = state.market;
  const w = m.windows[state.windowName];
  $("#risk-tiles").replaceChildren(
    tile("Annualised volatility", pct(w.annual_vol, 1), `daily σ = ${pct(w.daily_vol, 3)}; × √252`),
    tile("EWMA volatility (now)", pct(m.ewma_annual_vol, 1), "recent days weigh more"),
    tile("Drift per year", (w.annual_drift >= 0 ? "+" : "") + pct(w.annual_drift, 1), w.annual_drift >= 0 ? "rupee weakening: more ₹ per C$" : "rupee strengthening: fewer ₹ per C$"),
    tile("Worst fall from a peak", "−" + pct(w.max_drawdown, 1), "in ₹ per C$, over this window"),
  );
  const start = Date.parse(w.start);
  const pts = m.history.filter(([d]) => Date.parse(d) >= start).map(([d, r]) => [Date.parse(d), r]);
  lineChart($("#history-chart"), {
    series: [{ name: "INR per CAD", points: pts, color: "#257de0", width: 1.5 }],
    xDate: true, rightPad: 20,
    xFmt: (t) => { const d = new Date(t); return pts.length > 600 ? String(d.getUTCFullYear()) : d.toLocaleDateString("en-CA", { month: "short", year: "2-digit", timeZone: "UTC" }); },
    yFmt: (v) => "₹" + v.toFixed(0),
    snap: (x) => nearest(pts, x)[0],
    tooltip: (x) => { const p = nearest(pts, x); return `${new Date(p[0]).toISOString().slice(0, 10)}<br><b>₹${p[1].toFixed(2)}</b> per C$`; },
  });
  const h = m.returns_histogram;
  $("#kurt").textContent = `Excess kurtosis is ${h.excess_kurtosis.toFixed(1)} (a normal distribution has 0): big days happen more often than a bell curve expects.`;
  histogram($("#hist-chart"), {
    ...h, overlay: h.normal, xFmt: (v) => (v * 100).toFixed(1) + "%",
    tooltip: (i) => `Daily move ${((h.lo + i * h.width) * 100).toFixed(2)}% to ${((h.lo + (i + 1) * h.width) * 100).toFixed(2)}%<br><b>${h.counts[i]}</b> days (normal predicts ${h.normal[i].toFixed(0)})`,
  });
  const rv = m.rolling_vol.map(([d, v]) => [Date.parse(d), v]);
  lineChart($("#rollvol-chart"), {
    series: [{ name: "vol", points: rv, color: "#257de0", width: 1.2 }], xDate: true, rightPad: 10, yMin: 0,
    xFmt: (t) => String(new Date(t).getUTCFullYear()), yFmt: (v) => (v * 100).toFixed(0) + "%",
    snap: (x) => nearest(rv, x)[0],
    tooltip: (x) => { const p = nearest(rv, x); return `${new Date(p[0]).toISOString().slice(0, 10)}<br><b>${pct(p[1], 1)}</b> annualised`; },
  });
}

function tile(l, v, s) { return el("div", { class: "tile" }, el("div", { class: "l", text: l }), el("div", { class: "v", text: v }), el("div", { class: "s", text: s })); }
function nearest(pts, x) { let lo = 0, hi = pts.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (pts[m][0] < x) lo = m; else hi = m; } return Math.abs(pts[lo][0] - x) < Math.abs(pts[hi][0] - x) ? pts[lo] : pts[hi]; }

// ------------------------------------------------------------- 4. timing
async function loadTiming() {
  const q = new URLSearchParams({
    amount: $("#t-amount").value, provider: $("#t-provider").value, pieces: $("#t-pieces").value,
    gap: $("#t-gap").value, window: $("#t-window").value, z: $("#t-z").value,
  });
  let t;
  try { t = await get("/api/timing?" + q); } catch { $("#t-verdict").textContent = "Check the inputs: that combination is out of range."; return; }
  const now = t.plans[0];
  const rec = t.plans.find((p) => p.label === t.recommended);
  const z = Number(t.z);
  const zText = z === 0 ? "the average outcome" : z === 1 ? "a one-standard-deviation bad case" : "the 1-in-20 bad case";
  const drift = pct(Math.abs(t.mu_daily) * 252, 1);
  $("#t-verdict").innerHTML = rec === now
    ? `<b>Send it all today.</b> Judged on ${zText}, no split beats locking in today's rate with ${esc(t.provider)}. ` +
      (t.mu_daily >= 0
        ? `The rupee has been weakening by about ${drift} a year over this window, which favours waiting, but that edge is too small to pay for the extra risk and fees.`
        : `The rupee has been strengthening by about ${drift} a year over this window, so waiting is expected to cost you, on top of the extra risk and fees.`)
    : `<b>${esc(rec.label)}</b> comes out ahead on ${zText}: expected ${inr(rec.expected_inr)} vs ${inr(now.expected_inr)} today, ` +
      `because the rupee has been weakening by about ${drift} a year over this window. That is a bet on the trend continuing.`;
  const tb = $("#t-table tbody");
  tb.replaceChildren(...t.plans.map((p) => el("tr", { class: p.label === t.recommended ? "best" : "" },
    td(p.label), td(cad(p.fees), "n"), td(inr(p.expected_inr), "n"), td(p.sd_inr ? "±" + inr(p.sd_inr) : "none", "n"),
    td(inr(p.p05_inr), "n"), td(inr(p.p95_inr), "n"))));
  lineChart($("#t-fan"), {
    series: [{ name: "expected", points: t.plans.map((p) => [p.transfers, p.expected_inr]), color: "#1c1b19", width: 2, label: "Expected" }],
    bands: [{ lo: t.plans.map((p) => [p.transfers, p.p05_inr]), hi: t.plans.map((p) => [p.transfers, p.p95_inr]), color: "#257de0", opacity: 0.18 }],
    hline: { y: now.expected_inr, label: "Send today" },
    xFmt: (v) => (Number.isInteger(v) ? v + (v === 1 ? " transfer" : " transfers") : ""), yFmt: (v) => "₹" + (v / 1000).toFixed(1) + "k",
    snap: (x) => Math.min(Math.max(Math.round(x), 1), t.plans.length),
    tooltip: (x) => { const p = t.plans[x - 1]; return `${esc(p.label)}<br>expected <b>${inr(p.expected_inr)}</b><br>90% range ${inr(p.p05_inr)} to ${inr(p.p95_inr)}`; },
  });
  $("#bt-table tbody").replaceChildren(...t.backtests.map((b) => el("tr", {},
    td(`${b.transfers} transfers`), td(b.windows.toLocaleString(), "n"), td(pct(b.split_won, 0), "n"),
    td((b.mean_diff_inr >= 0 ? "+" : "") + inr(b.mean_diff_inr), "n " + (b.mean_diff_inr >= 0 ? "pos" : "neg")),
    td(inr(b.p05_diff_inr), "n neg"), td("+" + inr(b.p95_diff_inr), "n pos"))));
  const n = t.plans.length;
  $("#t-maths").replaceChildren(el("div", { class: "eq" }));
  $("#t-maths .eq").innerHTML = [
    `<span class="c">model</span>        ln S(t) = ln S(0) + μt + σW(t)    μ = ${t.mu_daily.toExponential(2)}/day, σ = ${pct(t.sigma_daily, 3)}/day (${esc(t.window)})`,
    `<span class="c">mean</span>         E[S(t)] = S(0)·exp((μ + σ²/2)t)`,
    `<span class="c">covariance</span>   Cov(S(s), S(t)) = S(0)²·exp((μ + σ²/2)(s+t))·(exp(σ²·min(s,t)) − 1)`,
    `<span class="c">a plan</span>       ₹ = Σ wₖ·S(tₖ),  wₖ = (piece − fee(piece))·(1 − markup)`,
    `<span class="c">spread</span>       Var = Σᵢ Σⱼ wᵢwⱼ·Cov(S(tᵢ), S(tⱼ))      <span class="c">(exact, not simulated)</span>`,
    `<span class="c">intuition</span>    for n equal pieces Δ days apart, Var(avg log rate) ≈ σ²Δ(n−1)(2n−1)/(6n)`,
    `             ${t.variance_formula.map((v) => `n=${v.transfers}: ±${pct(v.sd_pct, 2)}`).join("   ")}`,
    `<span class="c">decision</span>     pick the plan with the highest E − z·SD,  z = ${z}`,
  ].join("\n");
}

// ------------------------------------------------------------- 5. target
async function loadTarget() {
  const g = await get(`/api/target?rise_pct=${$("#g-rise").value}&days=${$("#g-days").value}&window=${$("#g-window").value}`);
  $("#g-tiles").replaceChildren(
    tile("Target rate", "₹" + num(g.target, 2), `${g.rise_pct}% above today's ₹${num(g.s0, 2)}`),
    tile("Model: chance it gets there", pct(g.model_probability, 0), `within ${g.days} trading days`),
    tile("History: how often it did", pct(g.historical_hit_rate, 0), "across every start day in the window"),
    tile("Chance you wait and it never comes", pct(1 - g.model_probability, 0), "and you send at whatever the rate is then"),
  );
  const c = g.cone;
  lineChart($("#cone-chart"), {
    series: [{ name: "median", points: c.map((r) => [r.day, r.median]), color: "#1c1b19", width: 1.5, dash: "4 3", label: "Median path" }],
    bands: [
      { lo: c.map((r) => [r.day, r.lo90]), hi: c.map((r) => [r.day, r.hi90]), color: "#257de0", opacity: 0.12 },
      { lo: c.map((r) => [r.day, r.lo50]), hi: c.map((r) => [r.day, r.hi50]), color: "#257de0", opacity: 0.22 },
    ],
    hline: { y: g.target, label: "Target" }, rightPad: 90,
    xFmt: (v) => "day " + v, yFmt: (v) => "₹" + v.toFixed(1),
    snap: (x) => Math.max(0, Math.min(c.length - 1, Math.round(x))),
    tooltip: (x) => { const r = c[x]; return `Trading day ${x}<br>50% range ₹${r.lo50.toFixed(2)}–${r.hi50.toFixed(2)}<br>90% range ₹${r.lo90.toFixed(2)}–${r.hi90.toFixed(2)}`; },
  });
  $("#g-maths").replaceChildren(el("div", { class: "eq" }));
  $("#g-maths .eq").innerHTML = [
    `<span class="c">barrier</span>      b = ln(target / today) = ln(${num(g.target, 2)} / ${num(g.s0, 2)}) = ${num(Math.log(g.target / g.s0), 5)}`,
    `<span class="c">first passage</span> P(max over T days ≥ b) = Φ((μT − b)/(σ√T)) + exp(2μb/σ²)·Φ((−b − μT)/(σ√T))`,
    `<span class="c">why</span>          reflection principle for Brownian motion, with a change of measure for the drift`,
    `<span class="c">inputs</span>       μ = ${g.mu_daily.toExponential(2)}/day, σ = ${pct(g.sigma_daily, 3)}/day, T = ${g.days}`,
    `<span class="c">cone</span>         ln S(t) ~ Normal(ln S(0) + μt, σ²t): 50% band is ±0.674σ√t, 90% band ±1.645σ√t`,
  ].join("\n");
}

// ----------------------------------------------------------- 6. forecast
const MODEL_INFO = {
  random_walk: ["No change", "tomorrow looks like today"],
  drift_252d: ["Trend", "last year's average daily move continues"],
  ar1_252d: ["AR(1)", "today's move predicts tomorrow's"],
  moving_avg_20d: ["Mean reversion", "rate returns to its 20-day average"],
};
function renderForecast() {
  const scores = state.market.forecast_scores[state.horizon];
  const best = scores.reduce((a, b) => (a.rmse < b.rmse ? a : b));
  $("#f-lede").innerHTML = best.model === "random_walk"
    ? `We tested four forecasting rules on every week since 2018. <b>None beat "the rate won't change"</b> over ${state.horizon} trading days. ` +
      `That's the textbook result (Meese and Rogoff, 1983), and it's why this page talks about risk ranges, not predictions.`
    : `Over ${state.horizon} trading days, <b>${esc(MODEL_INFO[best.model][0])}</b> had the lowest error, but only by ${pct(1 - best.theil_u, 1)}: too small to trade on.`;
  $("#f-table tbody").replaceChildren(...scores.map((s) => el("tr", { class: s === best ? "best" : "" },
    td(MODEL_INFO[s.model][0]), td(MODEL_INFO[s.model][1]), td("₹" + s.mae.toFixed(3), "n"), td("₹" + s.rmse.toFixed(3), "n"),
    td(s.direction_hit == null ? "n/a" : pct(s.direction_hit, 0), "n"), td(s.theil_u.toFixed(3), "n " + (s.theil_u > 1 ? "neg" : "")))));
}

// ------------------------------------------------------------- 7. ledger
async function loadLedger() {
  const [data, accounts, audit] = await Promise.all([get("/remittances"), get("/accounts"), get("/audit")]);
  state.accounts = accounts;
  const rows = data.remittances.filter((r) => r.status !== "declined");
  const sent = rows.reduce((a, r) => a + r.amount, 0) / 100;
  const fees = (data.totals.system_balances.sys_fees_cad || 0) / 100;
  const markup = (data.totals.system_balances.sys_fxmarkup_cad || 0) / 100;
  const wi = data.what_if;
  $("#l-tiles").replaceChildren(
    tile("Sent", cad(sent, 0), `${rows.length} transfers`),
    tile("Visible fees paid", cad(fees), "balance of the fees account"),
    tile("Hidden markup paid", cad(markup), "balance of the FX markup account"),
    tile(`Same transfers with ${wi.best_provider}`, cad(wi.by_provider[wi.best_provider] ?? 0), `would have saved ${cad(wi.could_have_saved)} (at today's quoted fees and markups)`),
  );
  const tb = $("#l-table tbody");
  tb.replaceChildren(...data.remittances.map((r) => {
    const tr = el("tr", { class: r.id === state.journalId ? "sel" : "" },
      td(new Date(r.created_at * 1000).toISOString().slice(0, 10)), td(r.provider + (r.status !== "posted" ? ` (${r.status})` : "")),
      td(cad(r.amount / 100), "n"), td(cad(r.fee / 100), "n"), td(cad(r.markup_cost / 100), "n"),
      td(inr(r.delivered / 100), "n"), td(pct(r.total_cost / r.amount), "n"));
    tr.addEventListener("click", () => showJournal(r.id));
    return tr;
  }));
  $("#l-audit").textContent = audit.ok
    ? `Audit: every transaction balances in every currency (${Object.entries(audit.totals_by_currency).map(([c, v]) => `${c} total ${v}`).join(", ")}).`
    : "Audit FAILED: " + JSON.stringify(audit);
  if (!state.journalId && data.remittances.length) showJournal(data.remittances[0].id);
}

async function showJournal(id) {
  state.journalId = id;
  const tx = await get(`/transactions/${id}`);
  $("#j-title").textContent = `· ${tx.description || tx.id}`;
  $("#journal tbody").replaceChildren(...tx.entries.map((e) => el("tr", {},
    td(e.account_name), td(e.currency === "CAD" ? sign(e.amount / 100, cad) : "", "n"),
    td(e.currency === "INR" ? sign(e.amount / 100, (v) => inr(v, 2)) : "", "n"))));
  const by = {};
  for (const e of tx.entries) by[e.currency] = (by[e.currency] || 0) + e.amount;
  $("#j-check").textContent = "Each currency sums to zero: " + Object.entries(by).map(([c, v]) => `${c} ${v}`).join(", ");
  document.querySelectorAll("#l-table tbody tr").forEach((tr) => tr.classList.remove("sel"));
}
const sign = (v, f) => (v > 0 ? "+" : v < 0 ? "−" : "") + f(Math.abs(v));

function prefillForm() {
  const p = state.providers.find((x) => x.name === $("#l-provider").value);
  const amount = Number($("#l-amount").value) || 500;
  // same reading rules as the server: markup is the band at or below the amount; fee is interpolated
  const pts = p.points;
  let band = pts[0];
  for (const pt of pts) if (pt.amount <= amount) band = pt;
  $("#l-fee").value = feeAt(pts, amount).toFixed(2);
  $("#l-rate").value = (state.mid * (1 - band.markup)).toFixed(4);
  $("#l-mid").value = state.mid.toFixed(4);
}
function feeAt(pts, x) {
  if (x <= pts[0].amount || pts.length === 1) return pts[0].fee;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    if (x < b.amount && b.fee < a.fee) return a.fee;
    if (x <= b.amount) return a.fee + ((b.fee - a.fee) * (x - a.amount)) / (b.amount - a.amount);
  }
  const a = pts[pts.length - 2], b = pts[pts.length - 1];
  return b.fee + Math.max((b.fee - a.fee) / (b.amount - a.amount), 0) * (x - b.amount);
}

async function submitTransfer(ev) {
  ev.preventDefault();
  const src = state.accounts.find((a) => a.currency === "CAD"), dst = state.accounts.find((a) => a.currency === "INR");
  const amount = Math.round(Number($("#l-amount").value) * 100);
  const body = {
    source_id: src.id, recipient_id: dst.id, amount, fee: Math.round(Number($("#l-fee").value) * 100),
    rate: $("#l-rate").value.trim(), mid_rate: $("#l-mid").value.trim(), provider: $("#l-provider").value,
    description: `${$("#l-provider").value}, recorded ${new Date().toISOString().slice(0, 10)}`,
  };
  // top up first so the sample account can always cover the transfer
  await fetch("/deposits", { method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
    body: JSON.stringify({ account_id: src.id, amount, description: "Savings set aside" }) });
  const r = await fetch("/remittances", { method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) { $("#l-msg").textContent = "Not booked: " + (data.detail?.[0]?.msg || data.detail || r.status); return; }
  $("#l-msg").textContent = `Booked. Fee ${cad(data.fee / 100)} + hidden markup ${cad(data.markup_cost / 100)} = ${cad(data.total_cost / 100)}.`;
  state.journalId = data.id;
  await loadLedger();
  showJournal(data.id);
}

// ---------------------------------------------------------------- start
function segmented(box, options, current, onPick) {
  box.replaceChildren(...options.map(([v, label]) => {
    const b = el("button", { text: label, class: v === current ? "on" : "", type: "button" });
    b.addEventListener("click", () => { box.querySelectorAll("button").forEach((x) => x.classList.remove("on")); b.classList.add("on"); onPick(v); });
    return b;
  }));
}

async function main() {
  const [market, prov] = await Promise.all([get("/api/market"), get("/api/providers")]);
  state.market = market; state.providers = prov.providers; state.mid = prov.mid;
  renderTicker();

  $("#amount-chips").replaceChildren(...[200, 500, 1000, 2500, 5000].map((v) => {
    const b = el("button", { text: cad(v, 0), type: "button" }); b.dataset.v = v;
    b.addEventListener("click", () => { $("#amount").value = v; loadCompare(); });
    return b;
  }));
  $("#amount").addEventListener("input", debounce(loadCompare));

  for (const s of ["#t-provider", "#l-provider"]) {
    $(s).replaceChildren(...state.providers.map((p) => el("option", { value: p.name, text: p.name })));
  }
  $("#t-provider").value = "Wise";
  $("#l-provider").value = "Western Union";
  for (const id of ["#t-amount", "#t-provider", "#t-pieces", "#t-gap", "#t-window", "#t-z"]) $(id).addEventListener("input", debounce(loadTiming));
  for (const id of ["#g-rise", "#g-days", "#g-window"]) $(id).addEventListener("input", debounce(loadTarget));
  $("#l-provider").addEventListener("change", prefillForm);
  $("#l-amount").addEventListener("input", prefillForm);
  $("#l-form").addEventListener("submit", submitTransfer);

  segmented($("#window-seg"), [["1y", "1 year"], ["3y", "3 years"], ["5y", "5 years"], ["all", "10 years"]], state.windowName,
    (v) => { state.windowName = v; renderRisk(); });
  segmented($("#h-seg"), [["5", "1 week ahead"], ["20", "1 month ahead"]], state.horizon, (v) => { state.horizon = v; renderForecast(); });

  prefillForm();
  renderRisk();
  renderForecast();
  await Promise.all([loadCompare(), loadCurves(), loadTiming(), loadTarget(), loadLedger()]);
  window.addEventListener("resize", debounce(() => { drawCurves(); renderRisk(); loadTiming(); loadTarget(); }, 200));
}

main().catch((e) => { document.body.prepend(el("p", { class: "verdict", text: "Could not load data: " + e.message })); });
