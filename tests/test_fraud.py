def test_small_transfer_is_clean(ledger, funded):
    a, b = funded
    tx = ledger.transfer(a, b, 2_000, "k")
    assert tx["status"] == "posted" and tx["risk_score"] == 0


def test_large_amount_is_flagged_but_posted(ledger, funded):
    a, b = funded
    ledger.deposit(a, 1_000_000, "big-seed")
    tx = ledger.transfer(a, b, 500_000, "k")
    assert tx["status"] == "flagged"
    assert any(r.startswith("large_amount") for r in tx["risk_reasons"])
    assert ledger.balance(b) == 500_000


def test_velocity_plus_drain_is_declined_and_no_money_moves(ledger, funded):
    a, b = funded
    for i in range(5):
        assert ledger.transfer(a, b, 1_000, f"v{i}")["status"] == "posted"
    before = ledger.balance(a)
    tx = ledger.transfer(a, b, before, "v-final")       # 6th in a minute + drains account
    assert tx["status"] == "declined"
    assert ledger.balance(a) == before
    assert ledger.verify()["ok"]


def test_velocity_window_expires(ledger, funded, clock):
    a, b = funded
    for i in range(5):
        ledger.transfer(a, b, 1_000, f"v{i}")
    clock.advance(61)
    assert ledger.transfer(a, b, 1_000, "later")["risk_score"] == 0


def test_brand_new_account_moving_large_sum(ledger, clock):
    new = ledger.create_account("Fresh", "USD")["id"]
    other = ledger.create_account("Other", "USD")["id"]
    ledger.deposit(new, 1_000_000, "seed")
    tx = ledger.transfer(new, other, 150_000, "k")
    assert any(r.startswith("new_account") for r in tx["risk_reasons"])
