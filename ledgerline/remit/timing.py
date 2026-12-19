"""Send now, wait, or split?

Model: the log rate X_t = ln S_t follows a random walk with drift,
    X_t = X_0 + mu * t + sigma * W_t        (t in trading days)
so S_t is lognormal with
    E[S_t]          = S_0 * exp((mu + sigma^2 / 2) * t)
    Cov(S_s, S_t)   = S_0^2 * exp((mu + sigma^2/2)(s + t)) * (exp(sigma^2 * min(s, t)) - 1)

A plan is a list of (day, share of the money). Sending everything today is
[(0, 1.0)]: you know today's rate, so it has zero rate risk. Any plan that
sends later trades certainty for the drift (INR has tended to weaken, which
favours waiting) while paying a fee on every extra transfer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .costs import Provider
from .fx import Series, norm_cdf


Plan = list[tuple[int, float]]


def lump_sum() -> Plan:
    return [(0, 1.0)]


def equal_split(n: int, gap_days: int) -> Plan:
    if n < 1 or gap_days < 0:
        raise ValueError("need n >= 1 and gap_days >= 0")
    return [(k * gap_days, 1 / n) for k in range(n)]


@dataclass(frozen=True)
class PlanStats:
    label: str
    transfers: int
    fees: float
    expected_inr: float
    sd_inr: float
    p05_inr: float
    p95_inr: float


def _net(provider: Provider, piece: float) -> float:
    """INR-earning money left after fee and markup, per unit of rate."""
    return (piece - provider.fee(piece)) * (1 - provider.markup_at(piece))


def plan_stats(
    plan: Plan, amount: float, provider: Provider, s0: float, mu: float, sigma: float, label: str = ""
) -> PlanStats:
    """Mean and spread of INR delivered, using the exact lognormal moments."""
    a = mu + sigma**2 / 2
    weights = [_net(provider, amount * share) for _, share in plan]
    days = [d for d, _ in plan]
    mean = sum(w * s0 * math.exp(a * t) for w, t in zip(weights, days))
    var = 0.0
    for wi, ti in zip(weights, days):
        for wj, tj in zip(weights, days):
            var += wi * wj * s0**2 * math.exp(a * (ti + tj)) * (math.exp(sigma**2 * min(ti, tj)) - 1)
    sd = math.sqrt(max(var, 0.0))
    return PlanStats(
        label=label or f"{len(plan)} transfer(s)",
        transfers=len(plan),
        fees=sum(provider.fee(amount * share) for _, share in plan),
        expected_inr=mean,
        sd_inr=sd,
        p05_inr=mean - 1.645 * sd,
        p95_inr=mean + 1.645 * sd,
    )


def split_variance_approx(n: int, gap_days: int, sigma: float) -> float:
    """Variance of the average log rate across an equal split, relative to today.

    Tranche k lands at k*gap. Cov(W_i, W_j) = min(i, j) * gap, and
        sum_{i,j=0}^{n-1} min(i, j) = (n - 1) n (2n - 1) / 6
    so Var(average) = sigma^2 * gap * (n - 1)(2n - 1) / (6n).
    Splitting into more pieces over a longer window adds risk relative to
    sending now; it only reduces risk relative to sending everything on
    one future day.
    """
    return sigma**2 * gap_days * (n - 1) * (2 * n - 1) / (6 * n)


def compare_splits(
    amount: float,
    provider: Provider,
    s0: float,
    mu: float,
    sigma: float,
    max_pieces: int = 6,
    gap_days: int = 5,
) -> list[PlanStats]:
    rows = [plan_stats(lump_sum(), amount, provider, s0, mu, sigma, "Send all today")]
    for n in range(2, max_pieces + 1):
        if amount / n < provider.min_amount:  # below the smallest quote we observed
            break
        rows.append(
            plan_stats(
                equal_split(n, gap_days), amount, provider, s0, mu, sigma,
                f"{n} transfers, {gap_days} trading days apart",
            )
        )
    return rows


def risk_adjusted_best(rows: list[PlanStats], z: float) -> PlanStats:
    """Pick the plan with the best 'pessimistic' outcome E - z * SD.

    z = 0 is risk neutral (just maximise the average), z = 1.645 maximises
    the outcome you beat 95% of the time.
    """
    return max(rows, key=lambda r: r.expected_inr - z * r.sd_inr)


@dataclass(frozen=True)
class Backtest:
    windows: int
    split_won: float
    mean_diff_inr: float
    median_diff_inr: float
    p05_diff_inr: float
    p95_diff_inr: float


def backtest_split(
    series: Series, amount: float, provider: Provider, n: int, gap_days: int
) -> Backtest:
    """Replay history: for every possible start day, compare sending
    everything that day against splitting n ways. Positive diff = split won."""
    span = (n - 1) * gap_days
    lump_net = _net(provider, amount)
    piece_net = _net(provider, amount / n)
    diffs = []
    rates = series.rates
    for i in range(len(rates) - span):
        lump = lump_net * rates[i]
        split = sum(piece_net * rates[i + k * gap_days] for k in range(n))
        diffs.append(split - lump)
    if not diffs:
        raise ValueError("history too short for this plan")
    diffs.sort()
    return Backtest(
        windows=len(diffs),
        split_won=sum(1 for d in diffs if d > 0) / len(diffs),
        mean_diff_inr=sum(diffs) / len(diffs),
        median_diff_inr=_quantile(diffs, 0.5),
        p05_diff_inr=_quantile(diffs, 0.05),
        p95_diff_inr=_quantile(diffs, 0.95),
    )


def prob_hit_target(s0: float, target: float, mu: float, sigma: float, days: int) -> float:
    """Chance the rate touches `target` at some point in the next `days`.

    For Brownian motion with drift nu and volatility sigma starting at 0, the
    probability its running maximum reaches b > 0 by time T is
        Phi((nu T - b) / (sigma sqrt T)) + exp(2 nu b / sigma^2) * Phi((-b - nu T) / (sigma sqrt T))
    (reflection principle plus a Girsanov change of drift). Here b = ln(target / s0).
    """
    if target <= s0:
        return 1.0
    if days <= 0 or sigma <= 0:
        return 0.0
    b = math.log(target / s0)
    sd = sigma * math.sqrt(days)
    return norm_cdf((mu * days - b) / sd) + math.exp(2 * mu * b / sigma**2) * norm_cdf((-b - mu * days) / sd)


def empirical_hit_rate(series: Series, rise: float, days: int) -> float:
    """How often, historically, the rate rose by `rise` (e.g. 0.01 = 1%)
    at some point within the next `days` observations."""
    rates = series.rates
    hits = total = 0
    for i in range(len(rates) - days):
        total += 1
        if max(rates[i + 1 : i + days + 1]) >= rates[i] * (1 + rise):
            hits += 1
    return hits / total if total else float("nan")


def _quantile(sorted_xs: list[float], q: float) -> float:
    pos = q * (len(sorted_xs) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)
