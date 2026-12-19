"""Sample data so the dashboard has something to show on first load.

A clearly labelled example, not anyone's real history: $500 a month sent
from Canada to India through a big bank for the last 12 months. Each
transfer uses the Bank of Canada rate on that day as the mid-market rate and
the bank's markup from the quote snapshot, so the costs are realistic.
"""
from datetime import datetime, time as dtime, timezone

from .ledger import Ledger
from .remit import service

SAMPLE_PROVIDER = "TD Bank"
MONTHLY_CENTS = 50_000


def seed(ledger: Ledger) -> dict[str, str]:
    s = service.series()
    bank = service.provider(SAMPLE_PROVIDER)
    # the first trading day on or after the 1st of each of the last 12 months
    months, seen = [], set()
    for d, r in zip(s.dates, s.rates):
        key = (d.year, d.month)
        if key not in seen:
            seen.add(key)
            months.append((d, r))
    months = months[-12:]

    start = _ts(months[0][0]) - 30 * 86400
    cad = ledger.create_account("Family account (sample)", "CAD", created_at=start)["id"]
    inr = ledger.create_account("Relatives in India (sample)", "INR", created_at=start)["id"]
    for i, (d, mid) in enumerate(months):
        ts = _ts(d)
        ledger.deposit(cad, MONTHLY_CENTS, f"seed-dep-{i}", "Savings set aside")
        rate = mid * (1 - bank.markup_at(MONTHLY_CENTS / 100))
        ledger.send_remittance(
            cad, inr, MONTHLY_CENTS, round(bank.fee(MONTHLY_CENTS / 100) * 100),
            f"{rate:.4f}", f"{mid:.4f}", SAMPLE_PROVIDER, f"seed-rem-{i}",
            f"Monthly support, {d:%b %Y}", created_at=ts,
        )
    return {"cad": cad, "inr": inr}


def _ts(d) -> float:
    return datetime.combine(d, dtime(15, 0), tzinfo=timezone.utc).timestamp()
