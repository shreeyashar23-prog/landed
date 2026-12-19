import pytest

from ledgerline.ledger import IdempotencyConflict, InsufficientFunds, LedgerError


@pytest.fixture
def family(ledger, clock):
    cad = ledger.create_account("Family (CAD)", "CAD")
    inr = ledger.create_account("Relatives in India (INR)", "INR")
    ledger.deposit(cad["id"], 500_000, "seed-cad")
    clock.advance(30 * 24 * 3600)
    return cad["id"], inr["id"]


def test_docstring_example_books_exactly(ledger, family):
    cad, inr = family
    r = ledger.send_remittance(cad, inr, 100_000, 500, "63.36", "64.00", "Example", "r1")
    assert r["delivered"] == 6_304_320          # INR 63,043.20 in paise
    assert r["markup_cost"] == 995              # $9.95
    assert r["total_cost"] == 1_495
    assert ledger.balance(inr) == 6_304_320
    assert ledger.balance("sys_fees_cad") == 500
    assert ledger.balance("sys_fxmarkup_cad") == 995
    assert ledger.balance("sys_fx_cad") * 64 == pytest.approx(-ledger.balance("sys_fx_inr"), abs=64)
    assert ledger.verify()["ok"] is True


def test_every_currency_nets_to_zero_per_transaction(ledger, family):
    cad, inr = family
    for i, (amt, fee, rate) in enumerate([(12_345, 199, "63.6400"), (77_777, 0, "62.0386"),
                                          (300_001, 1_933, "64.0668")]):
        ledger.send_remittance(cad, inr, amt, fee, rate, "64.0668", "P", f"k{i}")
    rows = ledger.conn.execute(
        "SELECT transaction_id, currency, SUM(amount) FROM entries GROUP BY 1, 2").fetchall()
    assert all(r[2] == 0 for r in rows)
    assert ledger.verify()["ok"]


def test_rate_better_than_mid_books_negative_markup(ledger, family):
    cad, inr = family
    r = ledger.send_remittance(cad, inr, 10_000, 0, "64.50", "64.00", "Promo", "p")
    assert r["markup_cost"] < 0
    assert ledger.verify()["ok"]


def test_replay_returns_same_transfer(ledger, family):
    cad, inr = family
    a = ledger.send_remittance(cad, inr, 50_000, 0, "63.7", "64.0", "WU", "same")
    b = ledger.send_remittance(cad, inr, 50_000, 0, "63.7", "64.0", "WU", "same")
    assert a["id"] == b["id"] and b["replayed"] is True
    assert ledger.balance(inr) == a["delivered"]
    with pytest.raises(IdempotencyConflict):
        ledger.send_remittance(cad, inr, 50_000, 0, "63.9", "64.0", "WU", "same")


def test_rejects_bad_input(ledger, family):
    cad, inr = family
    with pytest.raises(InsufficientFunds):
        ledger.send_remittance(cad, inr, 10_000_000, 0, "63", "64", "X", "big")
    with pytest.raises(LedgerError):
        ledger.send_remittance(cad, inr, 1_000, 1_000, "63", "64", "X", "fee")
    with pytest.raises(LedgerError):
        ledger.send_remittance(cad, cad, 1_000, 0, "63", "64", "X", "same-ccy")
    with pytest.raises(LedgerError):
        ledger.send_remittance(cad, inr, 1_000, 0, "abc", "64", "X", "nan")
    # nothing half-written
    assert ledger.balance(inr) == 0 and ledger.verify()["ok"]


def test_totals_come_from_the_books(ledger, family):
    cad, inr = family
    ledger.send_remittance(cad, inr, 100_000, 0, "62.0386", "64.0668", "TD Bank", "a")
    ledger.send_remittance(cad, inr, 100_000, 780, "64.0668", "64.0668", "Wise", "b")
    t = ledger.remittance_totals()
    fees = sum(p["fees"] for p in t["by_provider"])
    markup = sum(p["markup"] for p in t["by_provider"])
    assert t["system_balances"]["sys_fees_cad"] == fees == 780
    assert t["system_balances"]["sys_fxmarkup_cad"] == markup
    td = next(p for p in t["by_provider"] if p["provider"] == "TD Bank")
    assert td["markup"] == pytest.approx(3_166, abs=2)   # 3.17% of $1,000
