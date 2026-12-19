"""Demo data: a Toronto roommate household moving money the way students do.

Shreeya and her roommate split rent, pay each other back for groceries, and
grab coffee on Queen West. Every one of those is a payment that has to land
exactly once, in the right account, without money appearing or vanishing.
"""
import uuid

from .ledger import Ledger

DAY = 24 * 3600


def _key() -> str:
    return f"seed-{uuid.uuid4().hex[:12]}"


def seed(ledger: Ledger) -> dict[str, str]:
    now = ledger.clock()
    accounts = {
        "shreeya": ("Shreeya", 400 * DAY, 950_000),
        "maya": ("Maya (roommate)", 300 * DAY, 210_000),
        "landlord": ("Queen West Landlord", 900 * DAY, 0),
        "cafe": ("Corner Café", 700 * DAY, 15_000),
        "tuition": ("Tuition Office", 2000 * DAY, 0),
        "fresh": ("New Signup", 0, 0),
    }
    ids = {}
    for key, (name, age, opening) in accounts.items():
        ids[key] = ledger.create_account(name, "CAD", created_at=now - age)["id"]
        if opening:
            ledger.deposit(ids[key], opening, _key(), "Paycheque")

    ledger.transfer(ids["shreeya"], ids["landlord"], 120_000, _key(), "January rent (my half)")
    ledger.transfer(ids["maya"], ids["shreeya"], 4_350, _key(), "Groceries split 🛒")
    ledger.transfer(ids["cafe"], ids["maya"], 575, _key(), "Refund: double-charged latte")
    return ids
