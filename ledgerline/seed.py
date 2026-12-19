"""Demo data so the dashboard has something to show on first load.

Everyday peer-to-peer payments: paying rent, splitting a grocery bill, a café
refund. Each one has to land exactly once, in the right account, without
money appearing or vanishing.
"""
import uuid

from .ledger import Ledger

DAY = 24 * 3600


def _key() -> str:
    return f"seed-{uuid.uuid4().hex[:12]}"


def seed(ledger: Ledger) -> dict[str, str]:
    now = ledger.clock()
    accounts = {
        "alice": ("Alice", 400 * DAY, 950_000),
        "bob": ("Bob", 300 * DAY, 210_000),
        "landlord": ("Landlord Co.", 900 * DAY, 0),
        "cafe": ("Corner Café", 700 * DAY, 15_000),
        "tuition": ("Tuition Office", 2000 * DAY, 0),
        "fresh": ("New Signup", 0, 0),
    }
    ids = {}
    for key, (name, age, opening) in accounts.items():
        ids[key] = ledger.create_account(name, "USD", created_at=now - age)["id"]
        if opening:
            ledger.deposit(ids[key], opening, _key(), "Paycheck")

    ledger.transfer(ids["alice"], ids["landlord"], 120_000, _key(), "Monthly rent")
    ledger.transfer(ids["bob"], ids["alice"], 4_350, _key(), "Groceries split 🛒")
    ledger.transfer(ids["cafe"], ids["bob"], 575, _key(), "Refund: double-charged latte")
    return ids
