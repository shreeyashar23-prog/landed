// Reads {data, cases} on stdin, prints the JavaScript answers as JSON.
const Remit = require("../ledgerline/static/remit.js");
let input = "";
process.stdin.on("data", (c) => (input += c));
process.stdin.on("end", () => {
  const { data, cases } = JSON.parse(input);
  const byName = Object.fromEntries(data.providers.map((p) => [p.name, p]));
  const rates = data.rates.values;
  const out = {
    compare: cases.amounts.map((a) => Remit.compare(data.providers, a, data.mid).map((r) => [r.provider, r.total_cost, r.inr_delivered])),
    splits: cases.splits.map(([a, name, mu, sigma]) => Remit.compareSplits(a, byName[name], data.mid, mu, sigma, 4, 5).map((r) => [r.expected_inr, r.sd_inr, r.fees])),
    backtests: cases.backtests.map(([a, name, n]) => Remit.backtestSplit(rates, a, byName[name], n, 5)),
    targets: cases.targets.map(([s0, t, mu, sigma, d]) => Remit.probHitTarget(s0, t, mu, sigma, d)),
    hits: cases.hits.map(([rise, d]) => Remit.empiricalHitRate(rates, rise, d)),
    rateOn: cases.dates.map((d) => Remit.rateOn(data.rates.dates, rates, d)),
  };
  process.stdout.write(JSON.stringify(out));
});
