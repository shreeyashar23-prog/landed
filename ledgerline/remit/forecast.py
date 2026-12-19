"""Can we predict the rate? A walk-forward test.

Each model only sees data up to day t and forecasts day t + h. We then score
it against what actually happened, and compare with the simplest possible
forecast: "the rate will stay where it is" (the random walk). Beating the
random walk on exchange rates is famously hard (Meese and Rogoff, 1983), so
the honest output of this module is often "no model beats doing nothing",
which is itself useful: it means timing tricks are mostly luck.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from .fx import Series, log_returns, mean, norm_ppf

Model = Callable[[list[float], int], float]


def random_walk(history: list[float], h: int) -> float:
    return history[-1]


def make_drift(window: int = 252) -> Model:
    def drift(history: list[float], h: int) -> float:
        rets = log_returns(history[-window - 1 :])
        return history[-1] * math.exp(mean(rets) * h)

    drift.__name__ = f"drift_{window}d"
    return drift


def make_ar1(window: int = 252) -> Model:
    """AR(1) on daily log returns: r_t = c + phi * r_{t-1} + e_t, fitted by
    least squares on the trailing window, then iterated h steps ahead."""

    def ar1(history: list[float], h: int) -> float:
        rets = log_returns(history[-window - 1 :])
        x, y = rets[:-1], rets[1:]
        mx, my = mean(x), mean(y)
        sxx = sum((a - mx) ** 2 for a in x)
        phi = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sxx if sxx else 0.0
        c = my - phi * mx
        r, total = rets[-1], 0.0
        for _ in range(h):
            r = c + phi * r
            total += r
        return history[-1] * math.exp(total)

    ar1.__name__ = f"ar1_{window}d"
    return ar1


def make_moving_average(window: int = 20) -> Model:
    """Mean reversion: forecast the trailing average."""

    def ma(history: list[float], h: int) -> float:
        return mean(history[-window:])

    ma.__name__ = f"moving_avg_{window}d"
    return ma


@dataclass(frozen=True)
class Score:
    model: str
    horizon: int
    n: int
    rmse: float
    mae: float
    direction_hit: float | None  # share of times the predicted direction was right
    theil_u: float | None  # rmse / rmse of random walk; < 1 means it beat the random walk


def walk_forward(series: Series, models: list[Model], horizon: int = 5, warmup: int = 260, step: int = 1) -> list[Score]:
    rates = list(series.rates)
    errors: dict[str, list[float]] = {m.__name__: [] for m in models}
    hits: dict[str, list[int]] = {m.__name__: [] for m in models}
    for t in range(warmup, len(rates) - horizon, step):
        hist = rates[: t + 1]
        actual = rates[t + horizon]
        for m in models:
            f = m(hist, horizon)
            errors[m.__name__].append(f - actual)
            if f != hist[-1] and actual != hist[-1]:
                hits[m.__name__].append(int((f > hist[-1]) == (actual > hist[-1])))
    rw = math.sqrt(mean([(r - a) ** 2 for r, a in zip(
        [rates[t] for t in range(warmup, len(rates) - horizon, step)],
        [rates[t + horizon] for t in range(warmup, len(rates) - horizon, step)],
    )]))
    out = []
    for m in models:
        e = errors[m.__name__]
        rmse = math.sqrt(mean([x * x for x in e]))
        h = hits[m.__name__]
        out.append(Score(
            model=m.__name__, horizon=horizon, n=len(e), rmse=rmse,
            mae=mean([abs(x) for x in e]),
            direction_hit=(sum(h) / len(h)) if h else None,
            theil_u=rmse / rw if rw else None,
        ))
    return out


def cone(s0: float, mu: float, sigma: float, days: int, levels=(0.5, 0.9)) -> list[dict]:
    """Range the rate should fall in `levels` of the time, under the drift
    model: ln S_t ~ Normal(ln S_0 + mu t, sigma^2 t)."""
    rows = []
    for t in range(days + 1):
        row = {"day": t, "median": s0 * math.exp(mu * t)}
        for lv in levels:
            z = norm_ppf(0.5 + lv / 2)
            row[f"lo{int(lv * 100)}"] = s0 * math.exp(mu * t - z * sigma * math.sqrt(t))
            row[f"hi{int(lv * 100)}"] = s0 * math.exp(mu * t + z * sigma * math.sqrt(t))
        rows.append(row)
    return rows
