"""The headline numbers in your terminal, no server needed.

    python scripts/demo.py [amount]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ledgerline.db import connect  # noqa: E402
from ledgerline.ledger import Ledger  # noqa: E402
from ledgerline.remit import service  # noqa: E402

amount = float(sys.argv[1]) if len(sys.argv) > 1 else 1000.0

c = service.compare_amount(amount)
print(f"\nSending C${amount:,.2f} to India (mid-market Rs {c['mid']:.4f} per C$)\n")
print(f"{'provider':22} {'fee':>9} {'hidden':>9} {'total':>9} {'recipient gets':>16}")
for r in c["rows"]:
    print(f"{r['provider']:22} {r['fee']:9.2f} {r['fx_markup_cost']:9.2f} {r['total_cost']:9.2f} "
          f"{r['inr_delivered']:16,.0f}")

m = service.market()
print(f"\nVolatility: {m['windows']['1y']['annual_vol']:.1%} a year (last 12 months), "
      f"{m['windows']['all']['annual_vol']:.1%} over ten years")

t = service.timing_analysis(2 * amount, "Wise", 3, 5, "3y")
print(f"\nC${2 * amount:,.0f} with Wise, send now or split? -> {t['recommended']}")
for b in t["backtests"]:
    print(f"  {b['transfers']} transfers: split won {b['split_won']:.0%} of {b['windows']:,} start days, "
          f"average {b['mean_diff_inr']:+,.0f} rupees")

ledger = Ledger(connect(":memory:"))
fam = ledger.create_account("Family", "CAD")["id"]
rel = ledger.create_account("Relatives", "INR")["id"]
ledger.deposit(fam, 100_000, "dep")
best = c["rows"][0]
rate = best["inr_delivered"] / (best["amount"] - best["fee"])
r = ledger.send_remittance(fam, rel, 100_000, round(best["fee"] * 100), f"{rate:.4f}",
                           f"{c['mid']:.4f}", best["provider"], "demo")
print(f"\nBooked C$1,000 via {best['provider']}: entries")
for e in ledger.get_transaction(r["id"])["entries"]:
    print(f"  {e['account_name']:38} {e['currency']} {e['amount'] / 100:>12,.2f}")
print("Audit:", "balanced" if ledger.verify()["ok"] else "NOT balanced")
