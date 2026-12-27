// RupeeCheck page. Plain JS, no build step. All maths runs here (remit.js) on
// data.json, so the page works as a static site; the ledger section appears
// only when the FastAPI backend is there to book transfers.
"use strict";

const $ = (s) => document.querySelector(s);
const cad = (v, d = 2) => "C$" + Number(v).toLocaleString("en-CA", { minimumFractionDigits: d, maximumFractionDigits: d });
const inr = (v, d = 0) => "₹" + Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (v, d = 2) => (v * 100).toFixed(d) + "%";
const num = (v, d = 4) => Number(v).toFixed(d);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const debounce = (fn, ms = 200) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const longDate = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-CA", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) n.append(c);
  return n;
}
const td = (text, cls = "") => el("td", { class: cls, text });
function tile(l, v, s) { return el("div", { class: "tile" }, el("div", { class: "l", text: l }), el("div", { class: "v", text: v }), el("div", { class: "s", text: s })); }
function nearest(pts, x) { let lo = 0, hi = pts.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (pts[m][0] < x) lo = m; else hi = m; } return Math.abs(pts[lo][0] - x) < Math.abs(pts[hi][0] - x) ? pts[lo] : pts[hi]; }
const sign = (v, f) => (v > 0 ? "+" : v < 0 ? "−" : "") + f(Math.abs(v));

const S = { D: null, byName: {}, windowName: "3y", horizon: "5", journalId: null };
const muSigma = (w) => [S.D.windows[w].annual_drift / 252, S.D.windows[w].daily_vol];
const bankRows = (rows) => rows.filter((r) => r.kind === "bank");

// ------------------------------------------------------------ the answer
function renderAnswer() {
  const amount = Number($("#amount").value);
  if (!(amount >= 50)) return;
  const rows = Remit.compare(S.D.providers, amount, S.D.mid);
  const best = rows[0], banks = bankRows(rows);
  const card = $("#answer");
  card.replaceChildren(
    el("p", { class: "big" }, "Send with ", el("b", { text: best.provider }), "."),
    el("p", { class: "big" }, "Your family gets ", el("b", { class: "inr", text: inr(best.inr_delivered) }), "."),
  );
  if (banks.length) {
    const worst = banks[banks.length - 1];
    card.append(el("p", { class: "vs" }, "That's ", el("b", { text: inr(best.inr_delivered - worst.inr_delivered) + " more" }),
      ` than ${worst.provider}, which charges ${worst.fee > 0 ? `a ${cad(worst.fee)} fee and` : "no fee but"} keeps ${cad(worst.fx_markup_cost)} in the exchange rate.`));
  }
  if (amount / 2 >= S.byName[best.provider].points[0].amount) {
    const bt = Remit.backtestSplit(S.D.rates.values, amount, S.byName[best.provider], 2, 5);
    card.append(el("p", { class: "vs" }, "Send it all at once. Splitting it into two transfers a week apart came out ahead only ",
      el("b", { text: pct(bt.split_won, 0) }), " of the time since 2017."));
  }

  const max = Math.max(...rows.map((r) => r.total_cost));
  const box = $("#rows");
  box.replaceChildren();
  for (const r of rows) {
    const feeW = (Math.max(r.fee, 0) / max) * 100, mkW = (Math.max(r.fx_markup_cost, 0) / max) * 100;
    const track = el("div", { class: "track" },
      feeW > 0 ? el("div", { class: "seg-fee", style: `width:${feeW}%` }) : null,
      mkW > 0 ? el("div", { class: "seg-markup", style: `width:${mkW}%` }) : null);
    const row = el("div", { class: "row" + (r === best ? " best" : "") },
      el("div", { class: "name" }, r.provider, el("small", { text: r.kind + (r.notes ? " · " + r.notes : "") })),
      el("div", { class: "keeps" }, el("small", { text: "keeps" }), cad(r.total_cost)),
      track,
      el("div", { class: "gets" }, inr(r.inr_delivered), el("small", { text: r === best ? "most" : "−" + inr(best.inr_delivered - r.inr_delivered) })));
    row.addEventListener("mousemove", (ev) => Tip.show(
      `<div>${esc(r.provider)}</div>Fee <b>${cad(r.fee)}</b><br>Kept in the rate <b>${cad(r.fx_markup_cost)}</b><br>Their rate ₹${num(r.rate, 2)} vs real ₹${num(S.D.mid, 2)} (${pct(r.markup_pct)} worse)`, ev));
    row.addEventListener("mouseleave", Tip.hide);
    box.append(row);
  }
  renderFormula(rows[rows.length - 1]);
}

function renderHook() {
  const rows = Remit.compare(S.D.providers, 1000, S.D.mid);
  const banks = bankRows(rows);
  $("#freshness").textContent = `Canada → India · prices checked ${longDate(S.D.quotes_fetched.slice(0, 10))}`;
  $("#answer-source").textContent = `Real (mid-market) rate ₹${num(S.D.mid, 2)} per C$, from the same quotes. ` +
    `Bank of Canada on ${longDate(S.D.latest.date)}: ₹${num(S.D.latest.rate, 2)}. Hover a row for its numbers.`;
  if (!banks.length) return;
  const gap = rows[0].inr_delivered - banks[banks.length - 1].inr_delivered;
  $("#hook").replaceChildren("Send C$1,000 home through a bank and your family gets ", el("span", { class: "hl", text: inr(gap) }), " less.");
}

// ------------------------------------------------------- receipt checker
function checkReceipt(ev) {
  ev?.preventDefault();
  const date = $("#r-date").value, amount = Number($("#r-amount").value), fee = Number($("#r-fee").value) || 0, got = Number($("#r-received").value);
  const out = $("#r-result");
  out.replaceChildren();
  if (!date || !(amount > fee) || !(got > 0)) { out.append(el("p", { class: "small", text: "Fill in the date, what you sent and what arrived." })); return; }
  const day = Remit.rateOn(S.D.rates.dates, S.D.rates.values, date);
  if (!day) { out.append(el("p", { class: "small", text: `We only have rates from ${longDate(S.D.rates.dates[0])} on.` })); return; }
  const r = Remit.receipt(amount, fee, got, day.rate);
  const best = Remit.compare(S.D.providers, amount, day.rate)[0];
  const kept = r.fx_markup_cost;
  const card = el("div", { class: "card result" },
    el("p", { class: "big" }, kept > 0
      ? ["Kept from you in the exchange rate: ", el("b", { text: cad(kept) }), "."]
      : ["Your rate was ", el("b", { text: "better than the real rate" }), " that day."]),
    el("p", { text: `You got ₹${num(r.rate, 2)} per C$. The real rate on ${longDate(day.date)} was ₹${num(day.rate, 2)}` +
      (day.date !== date ? " (the last trading day on or before your date)." : ".") +
      ` All-in, this transfer cost ${cad(r.total_cost)}: ${cad(fee)} fee plus ${cad(Math.max(kept, 0))} in the rate, or ${pct(r.total_cost_pct)} of what you sent.` }));
  if (best.inr_delivered > got + 1) {
    card.append(el("p", {}, `At today's prices, ${best.provider} would have delivered `, el("b", { text: inr(best.inr_delivered) }),
      ": ", el("b", { text: inr(best.inr_delivered - got) + " more" }), " for your family."));
  }
  card.append(el("p", { class: "small", text: "The Bank of Canada publishes a daily average, so the real rate at the moment you sent can differ by a few tenths of a percent." }));
  const journal = el("table", { class: "data journal" },
    el("thead", {}, el("tr", {}, el("th", { text: "How a double-entry ledger books it" }), el("th", { class: "n", text: "CAD" }), el("th", { class: "n", text: "INR" }))),
    el("tbody", {}, [
      ["Your account", -amount, null], ["Transfer fees paid", fee, null], ["Kept in the exchange rate", kept, null],
      ["Currency conversion", amount - fee - kept, -got], ["Family in India", null, got],
    ].filter(([, c, i]) => c || i).map(([n, c, i]) => el("tr", {}, td(n), td(c == null ? "" : sign(c, cad), "n"), td(i == null ? "" : sign(i, (v) => inr(v, 2)), "n")))));
  out.append(el("div", { class: "two" }, card, el("div", {}, journal, el("p", { class: "small", text: "CAD lines sum to zero and INR lines sum to zero. The conversion line is valued at the real rate, so whatever the provider kept drops out as its own line." }))));
}

// ---------------------------------------------------- wait or split, short
function renderWhen() {
  const [mu, sigma] = muSigma("3y");
  const s0 = S.D.latest.rate;
  const model = Remit.probHitTarget(s0, s0 * 1.01, mu, sigma, 20);
  const hist = Remit.empiricalHitRate(S.D.rates.values.slice(-757), 0.01, 20);
  const scores = S.D.forecast_scores["20"];
  const beat = scores.filter((s) => s.model !== "random_walk" && s.theil_u < 1).length;
  const rows = Remit.compare(S.D.providers, 1000, S.D.mid), banks = bankRows(rows);
  const gapPct = banks.length ? banks[banks.length - 1].total_cost_pct - rows[0].total_cost_pct : 0;
  $("#when-tiles").replaceChildren(
    tile("Chance the rate rises 1% within a month", pct(hist, 0), `how often it happened in the last 3 years (model: ${pct(model, 0)})`),
    tile("Forecasting models that beat \u201cno change\u201d", `${beat} of ${scores.length - 1}`, "tested on every week since 2018"),
    tile("Typical move in a month", "±" + pct(sigma * Math.sqrt(21), 1), `the provider gap is ${pct(gapPct, 1)}`),
  );
  $("#when-text").replaceChildren("Nobody can reliably predict the rate, including us. Waiting a month for a 1% better rate is close to a coin flip, " +
    `and a typical month's move is smaller than the ${pct(gapPct, 1)} gap between the cheapest provider and the banks. ` +
    "Pick the cheapest provider and send when you need to. ",
    el("a", { href: "#maths", text: "See the maths.", onclick: () => { $("#maths").open = true; } }));
}

// ---------------------------------------------------------- the maths
function renderFormula(r) {
  $("#m-formula").innerHTML = [
    `<span class="c">rupees delivered</span>   D = (A − f) × their rate`,
    `<span class="c">markup</span>             μ = 1 − their rate / real rate`,
    `<span class="c">total cost</span>         C = f + (A − f) × μ  =  A − D / real rate`,
    ``,
    `<span class="c">e.g. ${esc(r.provider)}, sending ${cad(r.amount, 0)}</span>`,
    `  μ = 1 − ${num(r.rate)} / ${num(r.mid)} = ${pct(r.markup_pct, 3)}`,
    `  C = ${cad(r.fee)} + ${cad(r.amount - r.fee)} × ${pct(r.markup_pct, 3)} = <b>${cad(r.total_cost)}</b>`,
    `  check: ${cad(r.amount)} − ${inr(r.inr_delivered, 2)} / ${num(r.mid)} = ${cad(r.amount - r.inr_delivered / r.mid)}`,
  ].join("\n");
}

function renderCurves() {
  const amounts = Array.from({ length: 199 }, (_, i) => 100 + 50 * i);
  const curves = Object.fromEntries(S.D.providers.map((p) => [p.name, amounts.map((a) => Remit.cost(p, a) / a)]));
  const winner = amounts.map((a, i) => S.D.providers.reduce((b, p) => (curves[p.name][i] < curves[b.name][i] ? p : b)).name);
  const sel = $("#curve-provider");
  if (!sel.options.length) {
    for (const n of Object.keys(curves)) sel.append(el("option", { value: n, text: n }));
    sel.value = bankRows(Remit.compare(S.D.providers, 1000, S.D.mid))[0]?.provider || Object.keys(curves)[0];
    sel.addEventListener("change", renderCurves);
  }
  const hl = sel.value;
  const series = Object.entries(curves).filter(([n]) => n !== hl).map(([n, ys]) => ({ name: n, points: amounts.map((a, i) => [a, ys[i]]), color: "#b9b3a6", width: 1 }));
  series.push({ name: "Cheapest", points: amounts.map((a, i) => [a, curves[winner[i]][i]]), color: "#1c1b19", width: 2.5, label: "Cheapest" });
  series.push({ name: hl, points: amounts.map((a, i) => [a, curves[hl][i]]), color: "#f47230", width: 2, label: hl });
  lineChart($("#curve-chart"), {
    series, yMin: 0, yMax: 0.05, rightPad: 140,
    xFmt: (v) => "$" + (v >= 1000 ? v / 1000 + "k" : v), yFmt: (v) => (v * 100).toFixed(1) + "%",
    snap: (x) => amounts.reduce((a, b) => (Math.abs(b - x) < Math.abs(a - x) ? b : a)),
    tooltip: (x) => {
      const i = amounts.indexOf(x);
      const ranked = Object.entries(curves).map(([n, ys]) => [n, ys[i]]).sort((a, b) => a[1] - b[1]);
      return `<div>Sending <b>${cad(x, 0)}</b></div>` + ranked.map(([n, v]) => `${n === hl ? "▸ " : ""}${esc(n)}: <b>${pct(v)}</b> (${cad(v * x)})`).join("<br>");
    },
  });
  $("#switches").replaceChildren(...S.D.switches.map((s) => el("li", { text: `Around ${cad(s.amount, 0)}, the cheapest option changes from ${s.from} to ${s.to}.` })));
}

function renderRisk() {
  const w = S.D.windows[S.windowName];
  $("#risk-tiles").replaceChildren(
    tile("Annualised volatility", pct(w.annual_vol, 1), `daily σ = ${pct(w.daily_vol, 3)}, × √252`),
    tile("EWMA volatility (now)", pct(S.D.ewma_annual_vol, 1), "recent days weigh more"),
    tile("Drift per year", (w.annual_drift >= 0 ? "+" : "") + pct(w.annual_drift, 1), w.annual_drift >= 0 ? "rupee weakening: more ₹ per C$" : "rupee strengthening: fewer ₹ per C$"),
    tile("Worst fall from a peak", "−" + pct(w.max_drawdown, 1), "₹ per C$, this window"),
  );
  const { dates, values } = S.D.rates;
  const pts = [];
  for (let i = 0; i < dates.length; i++) if (dates[i] >= w.start) pts.push([Date.parse(dates[i]), values[i]]);
  lineChart($("#history-chart"), {
    series: [{ name: "INR per CAD", points: pts, color: "#257de0", width: 1.5 }], xDate: true, rightPad: 20,
    xFmt: (t) => { const d = new Date(t); return pts.length > 600 ? String(d.getUTCFullYear()) : d.toLocaleDateString("en-CA", { month: "short", year: "2-digit", timeZone: "UTC" }); },
    yFmt: (v) => "₹" + v.toFixed(0), snap: (x) => nearest(pts, x)[0],
    tooltip: (x) => { const p = nearest(pts, x); return `${new Date(p[0]).toISOString().slice(0, 10)}<br><b>₹${p[1].toFixed(2)}</b> per C$`; },
  });
  const h = S.D.returns_histogram;
  $("#kurt").textContent = `Excess kurtosis is ${h.excess_kurtosis.toFixed(1)} (a normal distribution has 0): big days happen more often than a bell curve expects.`;
  histogram($("#hist-chart"), {
    ...h, overlay: h.normal, xFmt: (v) => (v * 100).toFixed(1) + "%",
    tooltip: (i) => `Daily move ${((h.lo + i * h.width) * 100).toFixed(2)}% to ${((h.lo + (i + 1) * h.width) * 100).toFixed(2)}%<br><b>${h.counts[i]}</b> days (normal predicts ${h.normal[i].toFixed(0)})`,
  });
  const rv = S.D.rolling_vol.map(([d, v]) => [Date.parse(d), v]);
  lineChart($("#rollvol-chart"), {
    series: [{ name: "vol", points: rv, color: "#257de0", width: 1.2 }], xDate: true, rightPad: 10, yMin: 0,
    xFmt: (t) => String(new Date(t).getUTCFullYear()), yFmt: (v) => (v * 100).toFixed(0) + "%", snap: (x) => nearest(rv, x)[0],
    tooltip: (x) => { const p = nearest(rv, x); return `${new Date(p[0]).toISOString().slice(0, 10)}<br><b>${pct(p[1], 1)}</b> annualised`; },
  });
}

function renderTiming() {
  const amount = Number($("#t-amount").value), p = S.byName[$("#t-provider").value];
  const pieces = Math.min(Math.max(Math.round(Number($("#t-pieces").value)) || 4, 2), 8);
  const gap = Math.min(Math.max(Math.round(Number($("#t-gap").value)) || 5, 1), 30);
  const z = Number($("#t-z").value);
  if (!(amount > 0) || !p) return;
  const [mu, sigma] = muSigma($("#t-window").value);
  const plans = Remit.compareSplits(amount, p, S.D.mid, mu, sigma, pieces, gap);
  const rec = Remit.riskAdjustedBest(plans, z), now = plans[0];
  const zText = z === 0 ? "the average outcome" : z === 1 ? "a one-standard-deviation bad case" : "the 1-in-20 bad case";
  const drift = pct(Math.abs(mu) * 252, 1);
  $("#t-verdict").innerHTML = rec === now
    ? `<b>Send it all today.</b> Judged on ${zText}, no split beats locking in today's rate with ${esc(p.name)}. ` +
      (mu >= 0 ? `The rupee has been weakening by about ${drift} a year over this window, which favours waiting, but that edge is too small to pay for the extra risk and fees.`
               : `The rupee has been strengthening by about ${drift} a year over this window, so waiting is expected to cost you, on top of the extra risk and fees.`)
    : `<b>${esc(rec.label)}</b> comes out ahead on ${zText}: expected ${inr(rec.expected_inr)} vs ${inr(now.expected_inr)} today, because the rupee has been weakening by about ${drift} a year over this window. That's a bet on the trend continuing.`;
  $("#t-table tbody").replaceChildren(...plans.map((r) => el("tr", { class: r === rec ? "best" : "" },
    td(r.label), td(cad(r.fees), "n"), td(inr(r.expected_inr), "n"), td(r.sd_inr ? "±" + inr(r.sd_inr) : "none", "n"), td(inr(r.p05_inr), "n"), td(inr(r.p95_inr), "n"))));
  lineChart($("#t-fan"), {
    series: [{ name: "expected", points: plans.map((r) => [r.transfers, r.expected_inr]), color: "#1c1b19", width: 2, label: "Expected" }],
    bands: [{ lo: plans.map((r) => [r.transfers, r.p05_inr]), hi: plans.map((r) => [r.transfers, r.p95_inr]), color: "#257de0", opacity: 0.18 }],
    hline: { y: now.expected_inr, label: "Send today" },
    xFmt: (v) => (Number.isInteger(v) ? v + (v === 1 ? " transfer" : " transfers") : ""), yFmt: (v) => "₹" + (v / 1000).toFixed(1) + "k",
    snap: (x) => Math.min(Math.max(Math.round(x), 1), plans.length),
    tooltip: (x) => { const r = plans[x - 1]; return `${esc(r.label)}<br>expected <b>${inr(r.expected_inr)}</b><br>90% range ${inr(r.p05_inr)} to ${inr(r.p95_inr)}`; },
  });
  const bts = plans.slice(1).map((r) => Remit.backtestSplit(S.D.rates.values, amount, p, r.transfers, gap));
  $("#bt-table tbody").replaceChildren(...bts.map((b) => el("tr", {},
    td(`${b.transfers} transfers`), td(b.windows.toLocaleString(), "n"), td(pct(b.split_won, 0), "n"),
    td((b.mean_diff_inr >= 0 ? "+" : "") + inr(b.mean_diff_inr), "n " + (b.mean_diff_inr >= 0 ? "pos" : "neg")),
    td(inr(b.p05_diff_inr), "n neg"), td("+" + inr(b.p95_diff_inr), "n pos"))));
  $("#t-maths").innerHTML = [
    `<span class="c">model</span>        ln S(t) = ln S(0) + μt + σW(t)    μ = ${mu.toExponential(2)}/day, σ = ${pct(sigma, 3)}/day`,
    `<span class="c">mean</span>         E[S(t)] = S(0)·exp((μ + σ²/2)t)`,
    `<span class="c">covariance</span>   Cov(S(s), S(t)) = S(0)²·exp((μ + σ²/2)(s+t))·(exp(σ²·min(s,t)) − 1)`,
    `<span class="c">a plan</span>       ₹ = Σ wₖ·S(tₖ),  wₖ = (piece − fee(piece))·(1 − markup)`,
    `<span class="c">spread</span>       Var = Σᵢ Σⱼ wᵢwⱼ·Cov(S(tᵢ), S(tⱼ))      <span class="c">(exact, not simulated)</span>`,
    `<span class="c">intuition</span>    n equal pieces Δ days apart: Var(avg log rate) ≈ σ²Δ(n−1)(2n−1)/(6n)`,
    `             ${plans.map((r) => `n=${r.transfers}: ±${pct(Math.sqrt(Remit.splitVarianceApprox(r.transfers, gap, sigma)), 2)}`).join("   ")}`,
    `<span class="c">decision</span>     the plan with the highest E − z·SD,  z = ${z}`,
  ].join("\n");
}

function renderTarget() {
  const rise = Number($("#g-rise").value), days = Math.round(Number($("#g-days").value)), wn = $("#g-window").value;
  if (!(rise > 0) || !(days > 0)) return;
  const [mu, sigma] = muSigma(wn);
  const s0 = S.D.latest.rate, target = s0 * (1 + rise / 100);
  const n = { "1y": 253, "3y": 757, "5y": 1261 }[wn];
  const hist = Remit.empiricalHitRate(n ? S.D.rates.values.slice(-n) : S.D.rates.values, rise / 100, days);
  const model = Remit.probHitTarget(s0, target, mu, sigma, days);
  $("#g-tiles").replaceChildren(
    tile("Target rate", "₹" + num(target, 2), `${rise}% above ₹${num(s0, 2)}`),
    tile("Model: chance it gets there", pct(model, 0), `within ${days} trading days`),
    tile("History: how often it did", pct(hist, 0), "every start day in the window"),
    tile("Chance you wait and it never comes", pct(1 - model, 0), "then you send at whatever it is"),
  );
  const c = Remit.cone(s0, mu, sigma, days);
  lineChart($("#cone-chart"), {
    series: [{ name: "median", points: c.map((r) => [r.day, r.median]), color: "#1c1b19", width: 1.5, dash: "4 3", label: "Median path" }],
    bands: [
      { lo: c.map((r) => [r.day, r.lo90]), hi: c.map((r) => [r.day, r.hi90]), color: "#257de0", opacity: 0.12 },
      { lo: c.map((r) => [r.day, r.lo50]), hi: c.map((r) => [r.day, r.hi50]), color: "#257de0", opacity: 0.22 },
    ],
    hline: { y: target, label: "Target" }, rightPad: 90, xFmt: (v) => "day " + v, yFmt: (v) => "₹" + v.toFixed(1),
    snap: (x) => Math.max(0, Math.min(c.length - 1, Math.round(x))),
    tooltip: (x) => { const r = c[x]; return `Trading day ${x}<br>50% range ₹${r.lo50.toFixed(2)}–${r.hi50.toFixed(2)}<br>90% range ₹${r.lo90.toFixed(2)}–${r.hi90.toFixed(2)}`; },
  });
  $("#g-maths").innerHTML = [
    `<span class="c">barrier</span>       b = ln(target / today) = ${num(Math.log(target / s0), 5)}`,
    `<span class="c">first passage</span> P(max over T days ≥ b) = Φ((μT − b)/(σ√T)) + exp(2μb/σ²)·Φ((−b − μT)/(σ√T))`,
    `<span class="c">why</span>           reflection principle for Brownian motion, plus a change of measure for the drift`,
    `<span class="c">cone</span>          ln S(t) ~ Normal(ln S(0) + μt, σ²t): 50% band ±0.674σ√t, 90% band ±1.645σ√t`,
  ].join("\n");
}

const MODEL_INFO = {
  random_walk: ["No change", "tomorrow looks like today"],
  drift_252d: ["Trend", "last year's average daily move continues"],
  ar1_252d: ["AR(1)", "today's move predicts tomorrow's"],
  moving_avg_20d: ["Mean reversion", "rate returns to its 20-day average"],
};
function renderForecast() {
  const scores = S.D.forecast_scores[S.horizon];
  const best = scores.reduce((a, b) => (a.rmse < b.rmse ? a : b));
  const ahead = S.horizon === "5" ? "a week" : "a month";
  $("#f-lede").innerHTML = best.model === "random_walk"
    ? `Four forecasting rules, tested on every week since 2018. <b>None beat "the rate won't change"</b> ${ahead} ahead. That's the textbook result (Meese and Rogoff, 1983).`
    : `${ahead[0].toUpperCase() + ahead.slice(1)} ahead, <b>${esc(MODEL_INFO[best.model][0])}</b> had the lowest error, but only by ${pct(1 - best.theil_u, 1)}: too small to act on.`;
  $("#f-table tbody").replaceChildren(...scores.map((s) => el("tr", { class: s === best ? "best" : "" },
    td(MODEL_INFO[s.model][0]), td(MODEL_INFO[s.model][1]), td("₹" + s.mae.toFixed(3), "n"), td("₹" + s.rmse.toFixed(3), "n"),
    td(s.direction_hit == null ? "n/a" : pct(s.direction_hit, 0), "n"), td(s.theil_u.toFixed(3), "n " + (s.theil_u > 1 ? "neg" : "")))));
}

function segmented(box, options, current, onPick) {
  box.replaceChildren(...options.map(([v, label]) => {
    const b = el("button", { text: label, class: v === current ? "on" : "", type: "button" });
    b.addEventListener("click", () => { box.querySelectorAll("button").forEach((x) => x.classList.remove("on")); b.classList.add("on"); onPick(v); });
    return b;
  }));
}

let mathsDrawn = false;
function drawMaths() {
  renderCurves(); renderRisk(); renderTiming(); renderTarget(); renderForecast();
  mathsDrawn = true;
}

// --------------------------------------------- ledger (server mode only)
async function getJSON(path) { const r = await fetch(path); if (!r.ok) throw new Error(path + ": " + r.status); return r.json(); }

async function loadLedger() {
  const [data, accounts, audit] = await Promise.all([getJSON("remittances"), getJSON("accounts"), getJSON("audit")]);
  S.accounts = accounts;
  const rows = data.remittances.filter((r) => r.status !== "declined");
  const fees = (data.totals.system_balances.sys_fees_cad || 0) / 100, markup = (data.totals.system_balances.sys_fxmarkup_cad || 0) / 100;
  const wi = data.what_if;
  $("#sample-tag").hidden = !accounts.some((a) => a.name.includes("(sample)"));
  $("#l-tiles").replaceChildren(
    tile("Sent", cad(rows.reduce((a, r) => a + r.amount, 0) / 100, 0), `${rows.length} transfers`),
    tile("Fees paid", cad(fees), "balance of the fees account"),
    tile("Kept in the exchange rate", cad(markup), "balance of the FX markup account"),
    tile(`Same transfers with ${wi.best_provider}`, cad(wi.by_provider[wi.best_provider] ?? 0), `would have saved ${cad(wi.could_have_saved)} at today's prices`),
  );
  $("#l-table tbody").replaceChildren(...data.remittances.map((r) => {
    const tr = el("tr", { class: r.id === S.journalId ? "sel" : "" },
      td(new Date(r.created_at * 1000).toISOString().slice(0, 10)), td(r.provider + (r.status !== "posted" ? ` (${r.status})` : "")),
      td(cad(r.amount / 100), "n"), td(cad(r.fee / 100), "n"), td(cad(r.markup_cost / 100), "n"), td(inr(r.delivered / 100), "n"), td(pct(r.total_cost / r.amount), "n"));
    tr.addEventListener("click", () => showJournal(r.id));
    return tr;
  }));
  $("#l-audit").textContent = audit.ok ? "Audit: every transaction balances in every currency." : "Audit FAILED: " + JSON.stringify(audit);
  if (!S.journalId && data.remittances.length) showJournal(data.remittances[0].id);
}

async function showJournal(id) {
  S.journalId = id;
  const tx = await getJSON(`transactions/${id}`);
  $("#j-title").textContent = "· " + (tx.description || tx.id);
  $("#journal tbody").replaceChildren(...tx.entries.map((e) => el("tr", {},
    td(e.account_name), td(e.currency === "CAD" ? sign(e.amount / 100, cad) : "", "n"), td(e.currency === "INR" ? sign(e.amount / 100, (v) => inr(v, 2)) : "", "n"))));
  const by = {};
  for (const e of tx.entries) by[e.currency] = (by[e.currency] || 0) + e.amount;
  $("#j-check").textContent = "Each currency sums to zero: " + Object.entries(by).map(([c, v]) => `${c} ${v}`).join(", ");
}

function prefillForm() {
  const p = S.byName[$("#l-provider").value], amount = Number($("#l-amount").value) || 500;
  $("#l-fee").value = Remit.feeAt(p, amount).toFixed(2);
  $("#l-rate").value = (S.D.mid * (1 - Remit.markupAt(p, amount))).toFixed(4);
  $("#l-mid").value = S.D.mid.toFixed(4);
}

async function submitTransfer(ev) {
  ev.preventDefault();
  const src = S.accounts.find((a) => a.currency === "CAD"), dst = S.accounts.find((a) => a.currency === "INR");
  const amount = Math.round(Number($("#l-amount").value) * 100);
  const headers = () => ({ "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() });
  await fetch("deposits", { method: "POST", headers: headers(), body: JSON.stringify({ account_id: src.id, amount, description: "Savings set aside" }) });
  const r = await fetch("remittances", { method: "POST", headers: headers(), body: JSON.stringify({
    source_id: src.id, recipient_id: dst.id, amount, fee: Math.round(Number($("#l-fee").value) * 100),
    rate: $("#l-rate").value.trim(), mid_rate: $("#l-mid").value.trim(), provider: $("#l-provider").value,
    description: `${$("#l-provider").value}, ${new Date().toISOString().slice(0, 10)}` }) });
  const data = await r.json();
  if (!r.ok) { $("#l-msg").textContent = "Not booked: " + (data.detail?.[0]?.msg || data.detail || r.status); return; }
  $("#l-msg").textContent = `Booked. Fee ${cad(data.fee / 100)} + kept in the rate ${cad(data.markup_cost / 100)} = ${cad(data.total_cost / 100)}.`;
  S.journalId = data.id;
  await loadLedger();
  showJournal(data.id);
}

async function setupLedger() {
  if (!S.D.ledger) return; // static site: no backend, so no ledger section
  $("#ledger").hidden = false;
  $("#l-provider").replaceChildren(...S.D.providers.map((p) => el("option", { value: p.name, text: p.name })));
  $("#l-provider").value = Remit.compare(S.D.providers, 500, S.D.mid)[0].provider;
  $("#l-provider").addEventListener("change", prefillForm);
  $("#l-amount").addEventListener("input", prefillForm);
  $("#l-form").addEventListener("submit", submitTransfer);
  prefillForm();
  await loadLedger();
}

// ---------------------------------------------------------------- start
async function main() {
  S.D = await getJSON("data.json");
  S.byName = Object.fromEntries(S.D.providers.map((p) => [p.name, p]));
  renderHook();
  renderAnswer();
  $("#amount").addEventListener("input", debounce(renderAnswer, 120));
  $("#ask").addEventListener("submit", (e) => { e.preventDefault(); renderAnswer(); });

  // receipt example: a C$1,000 bank transfer about a month ago
  const dates = S.D.rates.dates;
  const ago = dates[Math.max(0, dates.length - 22)];
  const bank = bankRows(Remit.compare(S.D.providers, 1000, S.D.mid))[0];
  const then = Remit.rateOn(dates, S.D.rates.values, ago).rate;
  Object.assign($("#r-date"), { value: ago, max: dates[dates.length - 1], min: dates[0] });
  $("#r-received").value = Math.round(1000 * then * (1 - (bank ? bank.markup_pct : 0.03)));
  $("#receipt").addEventListener("submit", checkReceipt);
  checkReceipt();

  renderWhen();

  $("#t-provider").replaceChildren(...S.D.providers.map((p) => el("option", { value: p.name, text: p.name })));
  $("#t-provider").value = S.byName["Wise"] ? "Wise" : S.D.providers[0].name;
  for (const id of ["#t-amount", "#t-provider", "#t-pieces", "#t-gap", "#t-window", "#t-z"]) $(id).addEventListener("input", debounce(renderTiming));
  for (const id of ["#g-rise", "#g-days", "#g-window"]) $(id).addEventListener("input", debounce(renderTarget));
  segmented($("#window-seg"), [["1y", "1 year"], ["3y", "3 years"], ["5y", "5 years"], ["all", "10 years"]], S.windowName, (v) => { S.windowName = v; renderRisk(); });
  segmented($("#h-seg"), [["5", "1 week ahead"], ["20", "1 month ahead"]], S.horizon, (v) => { S.horizon = v; renderForecast(); });
  // charts measure their box, so draw them once the section is open
  $("#maths").addEventListener("toggle", () => { if ($("#maths").open) drawMaths(); });
  if (location.hash === "#maths") $("#maths").open = true;
  window.addEventListener("resize", debounce(() => { if (mathsDrawn && $("#maths").open) drawMaths(); }, 200));

  await setupLedger();
}

main().catch((e) => document.body.prepend(el("p", { class: "verdict", text: "Could not load data: " + e.message })));
