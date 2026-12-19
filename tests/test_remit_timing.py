import math
import random
from datetime import date, timedelta

import pytest

from ledgerline.remit.costs import PricePoint, Provider
from ledgerline.remit.fx import Series, annualized_vol, daily_drift, ewma_vol, max_drawdown, norm_cdf, norm_ppf
from ledgerline.remit.timing import (
    backtest_split, compare_splits, empirical_hit_rate, equal_split, lump_sum, plan_stats,
    prob_hit_target, risk_adjusted_best, split_variance_approx,
)
from ledgerline.remit.forecast import cone, make_ar1, make_drift, random_walk, walk_forward

FREE = Provider("free", "", (PricePoint(1, 0.0, 0.0),))


def gbm(n=1500, s0=80.0, mu=0.0001, sigma=0.004, seed=7):
    rng = random.Random(seed)
    rates, s = [s0], s0
    for _ in range(n - 1):
        s *= math.exp(mu + sigma * rng.gauss(0, 1))
        rates.append(s)
    d0 = date(2020, 1, 1)
    return Series(tuple(d0 + timedelta(days=i) for i in range(n)), tuple(rates))


def test_vol_recovers_true_sigma():
    s = gbm(sigma=0.004)
    assert annualized_vol(s) == pytest.approx(0.004 * math.sqrt(252), rel=0.06)
    assert ewma_vol(s) > 0
    assert 0 <= max_drawdown(s) < 1


def test_lump_sum_today_has_no_risk():
    st = plan_stats(lump_sum(), 1000, FREE, 85, 0.0002, 0.004)
    assert st.sd_inr == 0
    assert st.expected_inr == pytest.approx(85_000)


def test_exact_variance_close_to_small_sigma_formula():
    n, gap, sigma = 4, 5, 0.004
    st = plan_stats(equal_split(n, gap), 1.0, FREE, 1.0, 0.0, sigma)
    approx_sd = math.sqrt(split_variance_approx(n, gap, sigma))
    assert st.sd_inr == pytest.approx(approx_sd, rel=0.02)


def test_monte_carlo_agrees_with_closed_form():
    rng = random.Random(1)
    n, gap, mu, sigma = 3, 5, 0.0003, 0.005
    sims = []
    for _ in range(20000):
        x, total, t = 0.0, 0.0, 0
        for k in range(n):
            while t < k * gap:
                x += mu + sigma * rng.gauss(0, 1)
                t += 1
            total += math.exp(x) / n
        sims.append(total)
    m = sum(sims) / len(sims)
    sd = math.sqrt(sum((s - m) ** 2 for s in sims) / (len(sims) - 1))
    st = plan_stats(equal_split(n, gap), 1.0, FREE, 1.0, mu, sigma)
    assert m == pytest.approx(st.expected_inr, abs=3 * sd / math.sqrt(len(sims)) + 1e-6)
    assert sd == pytest.approx(st.sd_inr, rel=0.03)


def test_fixed_fees_make_splitting_worse_when_no_drift():
    p = Provider("fee", "", (PricePoint(1, 5.0, 0.0),))
    rows = compare_splits(1000, p, 85, 0.0, 0.004)
    assert rows[0].expected_inr == max(r.expected_inr for r in rows)
    assert risk_adjusted_best(rows, 1.645).label == "Send all today"


def test_backtest_flat_rates_never_wins():
    s = Series(tuple(date(2020, 1, 1) + timedelta(days=i) for i in range(50)), tuple([80.0] * 50))
    bt = backtest_split(s, 1000, FREE, 3, 5)
    assert bt.split_won == 0
    assert bt.mean_diff_inr == pytest.approx(0)


def test_hit_probability_matches_simulation():
    s0, target, mu, sigma, days = 85.0, 86.0, 0.0001, 0.004, 20
    p = prob_hit_target(s0, target, mu, sigma, days)
    rng = random.Random(3)
    hits, trials, steps = 0, 4000, 20 * 20  # fine time grid so the discrete max is close to continuous
    dt = days / steps
    for _ in range(trials):
        x = 0.0
        for _ in range(steps):
            x += mu * dt + sigma * math.sqrt(dt) * rng.gauss(0, 1)
            if x >= math.log(target / s0):
                hits += 1
                break
    assert hits / trials == pytest.approx(p, abs=0.03)
    assert prob_hit_target(s0, 80, mu, sigma, days) == 1.0


def test_empirical_hit_rate_bounds():
    r = empirical_hit_rate(gbm(), 0.01, 20)
    assert 0 <= r <= 1


def test_normal_helpers():
    assert norm_cdf(0) == pytest.approx(0.5)
    assert norm_ppf(0.95) == pytest.approx(1.6449, abs=1e-3)


def test_random_walk_is_hard_to_beat_on_a_random_walk():
    s = gbm(n=900, mu=0.0)
    scores = {sc.model: sc for sc in walk_forward(s, [random_walk, make_drift(), make_ar1()], horizon=5, step=5)}
    assert scores["random_walk"].theil_u == pytest.approx(1.0)
    assert scores["drift_252d"].theil_u > 0.97  # no real edge on pure noise


def test_cone_widens():
    c = cone(85, 0.0, 0.004, 30)
    assert c[0]["lo90"] == pytest.approx(85)
    assert c[30]["hi90"] - c[30]["lo90"] > c[10]["hi90"] - c[10]["lo90"]
