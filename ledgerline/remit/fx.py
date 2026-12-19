"""Exchange-rate history and the statistics built on it.

We model the rate S_t with log returns r_t = ln(S_t / S_{t-1}). Log returns add
up over time, which is what makes the timing maths in timing.py tractable.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TRADING_DAYS = 252


@dataclass(frozen=True)
class Series:
    dates: tuple[date, ...]
    rates: tuple[float, ...]

    def __post_init__(self):
        if len(self.dates) != len(self.rates):
            raise ValueError("dates and rates differ in length")
        if len(self.rates) < 2:
            raise ValueError("need at least two observations")
        if any(b <= a for a, b in zip(self.dates, self.dates[1:])):
            raise ValueError("dates must be strictly increasing")

    @property
    def last(self) -> float:
        return self.rates[-1]

    def tail(self, n: int) -> "Series":
        return Series(self.dates[-n:], self.rates[-n:])


def load_csv(path: str | Path, column: str) -> Series:
    """Read a CSV with a `date` column and one column per currency."""
    with open(path, newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get(column)]
    rows.sort(key=lambda r: r["date"])
    return Series(
        tuple(date.fromisoformat(r["date"]) for r in rows),
        tuple(float(r[column]) for r in rows),
    )


def log_returns(rates: tuple[float, ...] | list[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(rates, rates[1:])]


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def stdev(xs: list[float]) -> float:
    """Sample standard deviation (n - 1 in the denominator)."""
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def daily_vol(series: Series) -> float:
    return stdev(log_returns(series.rates))


def annualized_vol(series: Series) -> float:
    """sigma_annual = sigma_daily * sqrt(252), since variances add over days."""
    return daily_vol(series) * math.sqrt(TRADING_DAYS)


def daily_drift(series: Series) -> float:
    return mean(log_returns(series.rates))


def ewma_vol(series: Series, lam: float = 0.94) -> float:
    """RiskMetrics exponentially weighted volatility (daily).

    sigma^2_t = lam * sigma^2_{t-1} + (1 - lam) * r_t^2
    Recent days count more, so it reacts faster than a plain stdev.
    """
    rets = log_returns(series.rates)
    var = rets[0] ** 2
    for r in rets[1:]:
        var = lam * var + (1 - lam) * r * r
    return math.sqrt(var)


def rolling_vol(series: Series, window: int = 21) -> list[tuple[date, float]]:
    """Annualized volatility over a trailing window of `window` returns."""
    rets = log_returns(series.rates)
    out = []
    for i in range(window, len(rets) + 1):
        out.append((series.dates[i], stdev(rets[i - window : i]) * math.sqrt(TRADING_DAYS)))
    return out


def percentile_rank(series: Series, value: float | None = None) -> float:
    """Share of observations at or below `value` (default: the latest rate)."""
    v = series.last if value is None else value
    return sum(1 for r in series.rates if r <= v) / len(series.rates)


def max_drawdown(series: Series) -> float:
    """Largest fall from a running peak, as a fraction. For a sender, a fall
    in INR per unit is the bad direction."""
    peak = series.rates[0]
    worst = 0.0
    for r in series.rates:
        peak = max(peak, r)
        worst = max(worst, 1 - r / peak)
    return worst


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def norm_ppf(p: float) -> float:
    """Inverse normal CDF by bisection on norm_cdf. Slow but transparent."""
    if not 0 < p < 1:
        raise ValueError("p must be in (0, 1)")
    lo, hi = -10.0, 10.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
