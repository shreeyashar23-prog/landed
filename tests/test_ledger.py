import threading

import pytest

from ledgerline.db import connect
from ledgerline.ledger import (IdempotencyConflict, InsufficientFunds, Ledger,
                               LedgerError, NotFound)


def test_deposit_credits_account_and_balances_books(ledger):
    acc = ledger.create_account("Alice", "usd")
    assert acc["currency"] == "USD"
    ledger.deposit(acc["id"], 2_500, "k1")
    assert ledger.balance(acc["id"]) == 2_500
    audit = ledger.verify()
    assert audit["ok"] and audit["totals_by_currency"] == {"USD": 0}


def test_transfer_moves_money(ledger, funded):
    a, b = funded
    tx = ledger.transfer(a, b, 30_000, "t1", "rent")
    assert tx["status"] == "posted"
    assert ledger.balance(a) == 70_000
    assert ledger.balance(b) == 30_000
    assert ledger.verify()["ok"]


def test_insufficient_funds_rejected_and_nothing_written(ledger, funded):
    a, b = funded
    with pytest.raises(InsufficientFunds):
        ledger.transfer(a, b, 100_001, "t1")
    assert ledger.balance(a) == 100_000
    # The key was not consumed, so the client can retry after topping up.
    ledger.deposit(a, 1, "top-up")
    assert ledger.transfer(a, b, 100_001, "t1")["status"] in {"posted", "flagged"}


def test_idempotent_replay_returns_same_transaction(ledger, funded):
    a, b = funded
    first = ledger.transfer(a, b, 1_000, "same-key")
    second = ledger.transfer(a, b, 1_000, "same-key")
    assert second["id"] == first["id"] and second["replayed"] is True
    assert ledger.balance(b) == 1_000          # money moved once, not twice


def test_idempotency_key_reuse_with_different_body_conflicts(ledger, funded):
    a, b = funded
    ledger.transfer(a, b, 1_000, "k")
    with pytest.raises(IdempotencyConflict):
        ledger.transfer(a, b, 2_000, "k")


@pytest.mark.parametrize("amount", [0, -5, 10.5, True])
def test_invalid_amounts(ledger, funded, amount):
    a, b = funded
    with pytest.raises(LedgerError):
        ledger.transfer(a, b, amount, "k")


def test_currency_mismatch(ledger, funded):
    a, _ = funded
    eur = ledger.create_account("Euro", "EUR")
    with pytest.raises(LedgerError, match="currency mismatch"):
        ledger.transfer(a, eur["id"], 100, "k")


def test_unknown_account(ledger, funded):
    a, _ = funded
    with pytest.raises(NotFound):
        ledger.transfer(a, "acc_nope", 100, "k")


def test_withdrawal(ledger, funded):
    a, _ = funded
    ledger.withdraw(a, 40_000, "w1")
    assert ledger.balance(a) == 60_000
    assert ledger.verify()["ok"]


def test_statement_has_running_balance(ledger, funded):
    a, b = funded
    ledger.transfer(a, b, 10_000, "t1")
    ledger.transfer(a, b, 5_000, "t2")
    stmt = ledger.statement(a)
    assert [s["running_balance"] for s in stmt] == [85_000, 90_000, 100_000]


def test_concurrent_transfers_never_overdraw(tmp_path, clock):
    """20 threads race to spend $10 each from a $100 account: exactly 10 win."""
    ledger = Ledger(connect(str(tmp_path / "race.db")), clock=clock)
    ledger.risk.velocity_max = 10_000           # isolate the race from fraud rules
    ledger.risk.drain_ratio = 2.0
    a = ledger.create_account("A", "USD")["id"]
    b = ledger.create_account("B", "USD")["id"]
    ledger.deposit(a, 10_000, "seed")
    clock.advance(10 ** 6)

    results = []

    def spend(i):
        try:
            ledger.transfer(a, b, 1_000, f"race-{i}")
            results.append("ok")
        except InsufficientFunds:
            results.append("nsf")

    threads = [threading.Thread(target=spend, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count("ok") == 10
    assert ledger.balance(a) == 0
    assert ledger.verify()["ok"]
