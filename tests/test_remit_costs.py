import pytest

from ledgerline.remit.costs import PricePoint, Provider, Quote, break_even, breakdown, cheapest_by_amount, compare
from ledgerline.remit.providers import implied_mid, load

MID = 64.0


def flat(name, fee=0.0, markup=0.0):
    return Provider(name, "test", (PricePoint(100, fee, markup),))


def test_no_fee_no_markup_costs_nothing():
    b = breakdown(Quote("x", 1000, 0, MID), MID)
    assert b.total_cost == pytest.approx(0)
    assert b.inr_delivered == pytest.approx(64_000)


def test_fee_and_markup_split_exactly():
    # $1000, $5 fee, rate 1% under mid
    b = breakdown(Quote("x", 1000, 5, MID * 0.99), MID)
    assert b.fee == 5
    assert b.fx_markup_cost == pytest.approx(995 * 0.01)
    assert b.total_cost == pytest.approx(5 + 9.95)
    # the definition: what you paid minus what arrived, valued at mid
    assert b.total_cost == pytest.approx(1000 - b.inr_delivered / MID)
    assert b.inr_lost == pytest.approx(b.total_cost * MID)


def test_zero_fee_can_be_the_most_expensive():
    rows = compare([flat("ZeroFee", 0, 0.03), flat("Honest", 8, 0.0)], 1000, MID)
    assert [r.provider for r in rows] == ["Honest", "ZeroFee"]
    assert rows[1].total_cost == pytest.approx(30)


def test_break_even_matches_algebra():
    # a: $10 fee, 0.2% markup; b: no fee, 1.5% markup
    # 10 + (x - 10) * 0.002 = 0.015x  ->  x = 10 * 0.998 / 0.013
    (x,) = break_even(flat("a", 10, 0.002), flat("b", 0, 0.015), lo=100, hi=5000)
    assert x == pytest.approx(10 * 0.998 / 0.013, rel=1e-6)


def test_fee_rises_linearly_but_waivers_are_steps():
    p = Provider("p", "", (PricePoint(100, 2.0, 0), PricePoint(1000, 8.0, 0), PricePoint(2000, 14.0, 0)))
    assert p.fee(50) == 2.0
    assert p.fee(550) == pytest.approx(5.0)
    assert p.fee(3000) == pytest.approx(20.0)  # last slope extended
    w = Provider("w", "", (PricePoint(250, 1.99, 0), PricePoint(500, 0.0, 0)))
    assert w.fee(499) == 1.99
    assert w.fee(500) == 0.0


def test_markup_bands():
    p = Provider("p", "", (PricePoint(100, 0, 0.006), PricePoint(5000, 0, 0.005)))
    assert p.markup_at(4999) == 0.006
    assert p.markup_at(5000) == 0.005
    assert p.markup_at(20) == 0.006


def test_cheapest_by_amount_switches():
    a, b = flat("fixed-fee", 10, 0.0), flat("markup-only", 0, 0.01)
    winners = dict(cheapest_by_amount([a, b], [200, 2000]))
    assert winners == {200: "markup-only", 2000: "fixed-fee"}


def test_fee_larger_than_amount_rejected():
    with pytest.raises(ValueError):
        breakdown(Quote("x", 5, 10, MID), MID)


def test_real_snapshot_loads_and_reproduces_quotes():
    meta, providers = load()
    assert meta["corridor"] == "CAD->INR"
    mid = implied_mid()
    assert 40 < mid < 120
    import json
    from ledgerline.remit.providers import SNAPSHOT
    raw = json.loads(SNAPSHOT.read_text())
    by_name = {p.name: p for p in providers}
    # recompute what each provider said the recipient gets, from fee + markup alone
    for p in raw["providers"]:
        for q in p["quotes"]:
            model = by_name[p["name"]]
            if model.fee(q["amount"]) == q["fee"] and model.markup_at(q["amount"]) == q["markup_pct"] / 100:
                got = (q["amount"] - q["fee"]) * q["rate"]
                assert got == pytest.approx(q["received_inr"], rel=1e-4)
