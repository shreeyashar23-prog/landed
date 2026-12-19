// The maths behind the page, in plain JavaScript. A line-for-line port of
// ledgerline/remit/{costs,timing}.py so the page works without a server;
// tests/test_js_parity.py runs both and checks they agree.
"use strict";

(function (root) {
  // ------------------------------------------------------------- pricing
  // A provider is {name, kind, points: [{amount, fee, markup}]} sorted by amount.
  function markupAt(p, amount) {
    let chosen = p.points[0];
    for (const pt of p.points) if (pt.amount <= amount) chosen = pt;
    return chosen.markup;
  }

  // Rising fees interpolate; a fee that falls (waived above a threshold) is a step.
  function feeAt(p, amount) {
    const pts = p.points;
    if (amount <= pts[0].amount || pts.length === 1) return pts[0].fee;
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      if (amount < b.amount && b.fee < a.fee) return a.fee;
      if (amount <= b.amount) return a.fee + ((b.fee - a.fee) * (amount - a.amount)) / (b.amount - a.amount);
    }
    const a = pts[pts.length - 2], b = pts[pts.length - 1];
    return b.fee + Math.max((b.fee - a.fee) / (b.amount - a.amount), 0) * (amount - b.amount);
  }

  function cost(p, amount) {
    const fee = feeAt(p, amount);
    return fee + (amount - fee) * markupAt(p, amount);
  }

  // total cost = fee + (amount - fee) * markup = amount - delivered / mid
  function breakdown(name, amount, fee, rate, mid) {
    const net = amount - fee;
    const delivered = net * rate;
    const markup = 1 - rate / mid;
    const fxCost = net * markup;
    return {
      provider: name, amount, fee, rate, mid,
      inr_delivered: delivered, ideal_inr: amount * mid,
      fx_markup_cost: fxCost, total_cost: fee + fxCost,
      total_cost_pct: (fee + fxCost) / amount, markup_pct: markup,
      inr_lost: amount * mid - delivered,
    };
  }

  function quote(p, amount, mid) {
    const b = breakdown(p.name, amount, feeAt(p, amount), mid * (1 - markupAt(p, amount)), mid);
    b.kind = p.kind;
    b.notes = p.notes;
    return b;
  }

  function compare(providers, amount, mid) {
    return providers.filter((p) => feeAt(p, amount) < amount).map((p) => quote(p, amount, mid))
      .sort((a, b) => a.total_cost - b.total_cost);
  }

  // ----------------------------------------------------- what a receipt says
  // Given what was sent and what arrived, how much was hidden in the rate?
  function receipt(amount, fee, received, mid) {
    const rate = received / (amount - fee);
    return breakdown("your transfer", amount, fee, rate, mid);
  }

  // Bank of Canada rate on a date, or the last trading day before it.
  function rateOn(dates, values, iso) {
    let lo = 0, hi = dates.length - 1;
    if (iso < dates[0]) return null;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (dates[mid] <= iso) lo = mid; else hi = mid - 1;
    }
    return { date: dates[lo], rate: values[lo] };
  }

  // -------------------------------------------------------------- timing
  function net(p, piece) {
    return (piece - feeAt(p, piece)) * (1 - markupAt(p, piece));
  }

  // Exact lognormal mean and variance of the rupees a plan delivers.
  function planStats(plan, amount, p, s0, mu, sigma, label) {
    const a = mu + (sigma * sigma) / 2;
    const w = plan.map(([, share]) => net(p, amount * share));
    const t = plan.map(([day]) => day);
    let mean = 0, v = 0;
    for (let i = 0; i < w.length; i++) mean += w[i] * s0 * Math.exp(a * t[i]);
    for (let i = 0; i < w.length; i++)
      for (let j = 0; j < w.length; j++)
        v += w[i] * w[j] * s0 * s0 * Math.exp(a * (t[i] + t[j])) * (Math.exp(sigma * sigma * Math.min(t[i], t[j])) - 1);
    const sd = Math.sqrt(Math.max(v, 0));
    return {
      label, transfers: plan.length,
      fees: plan.reduce((s, [, share]) => s + feeAt(p, amount * share), 0),
      expected_inr: mean, sd_inr: sd, p05_inr: mean - 1.645 * sd, p95_inr: mean + 1.645 * sd,
    };
  }

  function compareSplits(amount, p, s0, mu, sigma, maxPieces = 4, gap = 5) {
    const rows = [planStats([[0, 1]], amount, p, s0, mu, sigma, "Send it all today")];
    for (let n = 2; n <= maxPieces; n++) {
      if (amount / n < p.points[0].amount) break;
      const plan = Array.from({ length: n }, (_, k) => [k * gap, 1 / n]);
      rows.push(planStats(plan, amount, p, s0, mu, sigma, `${n} transfers, ${gap} trading days apart`));
    }
    return rows;
  }

  function riskAdjustedBest(rows, z) {
    return rows.reduce((best, r) => (r.expected_inr - z * r.sd_inr > best.expected_inr - z * best.sd_inr ? r : best));
  }

  function quantile(sorted, q) {
    const pos = q * (sorted.length - 1);
    const lo = Math.floor(pos), hi = Math.ceil(pos);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
  }

  // Replay history: every start day, all at once vs n pieces.
  function backtestSplit(rates, amount, p, n, gap) {
    const span = (n - 1) * gap;
    const lump = net(p, amount), piece = net(p, amount / n);
    const diffs = [];
    for (let i = 0; i < rates.length - span; i++) {
      let split = 0;
      for (let k = 0; k < n; k++) split += piece * rates[i + k * gap];
      diffs.push(split - lump * rates[i]);
    }
    diffs.sort((a, b) => a - b);
    return {
      transfers: n, windows: diffs.length,
      split_won: diffs.filter((d) => d > 0).length / diffs.length,
      mean_diff_inr: diffs.reduce((s, d) => s + d, 0) / diffs.length,
      median_diff_inr: quantile(diffs, 0.5), p05_diff_inr: quantile(diffs, 0.05), p95_diff_inr: quantile(diffs, 0.95),
    };
  }

  function splitVarianceApprox(n, gap, sigma) {
    return (sigma * sigma * gap * (n - 1) * (2 * n - 1)) / (6 * n);
  }

  // ---------------------------------------------------- target-rate odds
  function erf(x) {
    // Abramowitz and Stegun 7.1.26 is too coarse for a parity test, so use
    // the series for small |x| and the continued fraction for large |x|.
    const s = Math.sign(x); x = Math.abs(x);
    if (x < 3) {
      let term = x, sum = x, n = 0;
      while (Math.abs(term) > 1e-17 * Math.abs(sum)) {
        n++;
        term *= (-x * x) / n;
        sum += term / (2 * n + 1);
      }
      return s * (2 / Math.sqrt(Math.PI)) * sum;
    }
    let f = 0;
    for (let k = 60; k >= 1; k--) f = (k / 2) / (x + f);
    return s * (1 - Math.exp(-x * x) / (Math.sqrt(Math.PI) * (x + f)));
  }
  const normCdf = (x) => 0.5 * (1 + erf(x / Math.SQRT2));

  function normPpf(p) {
    let lo = -10, hi = 10;
    for (let i = 0; i < 100; i++) { const m = (lo + hi) / 2; if (normCdf(m) < p) lo = m; else hi = m; }
    return (lo + hi) / 2;
  }

  // P(running max of the log rate reaches ln(target/s0) within `days`)
  function probHitTarget(s0, target, mu, sigma, days) {
    if (target <= s0) return 1;
    if (days <= 0 || sigma <= 0) return 0;
    const b = Math.log(target / s0), sd = sigma * Math.sqrt(days);
    return normCdf((mu * days - b) / sd) + Math.exp((2 * mu * b) / (sigma * sigma)) * normCdf((-b - mu * days) / sd);
  }

  function empiricalHitRate(rates, rise, days) {
    let hits = 0, total = 0;
    for (let i = 0; i < rates.length - days; i++) {
      total++;
      let mx = -Infinity;
      for (let k = i + 1; k <= i + days; k++) if (rates[k] > mx) mx = rates[k];
      if (mx >= rates[i] * (1 + rise)) hits++;
    }
    return total ? hits / total : NaN;
  }

  function cone(s0, mu, sigma, days) {
    const z50 = normPpf(0.75), z90 = normPpf(0.95);
    return Array.from({ length: days + 1 }, (_, t) => {
      const c = s0 * Math.exp(mu * t), w = sigma * Math.sqrt(t);
      return { day: t, median: c, lo50: c * Math.exp(-z50 * w), hi50: c * Math.exp(z50 * w), lo90: c * Math.exp(-z90 * w), hi90: c * Math.exp(z90 * w) };
    });
  }

  const Remit = {
    markupAt, feeAt, cost, breakdown, quote, compare, receipt, rateOn,
    planStats, compareSplits, riskAdjustedBest, backtestSplit, splitVarianceApprox,
    normCdf, normPpf, probHitTarget, empiricalHitRate, cone,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = Remit;
  else root.Remit = Remit;
})(this);
