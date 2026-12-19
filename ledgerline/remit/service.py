"""Glue between the maths modules and the HTTP API: loads the data once and
turns results into plain JSON-ready dicts."""

from __future__ import annotations

import math
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from . import forecast, fx, timing
from .costs import Provider, break_even, breakdown, compare
from .providers import DATA, implied_mid, load

RATES_CSV = DATA / "cad_inr.csv"
WINDOWS = {"1y": 252, "3y": 756, "5y": 1260, "all": None}


@lru_cache(maxsize=1)
def series() -> fx.Series:
    return fx.load_csv(RATES_CSV, "inr_per_cad")


@lru_cache(maxsize=1)
def snapshot() -> tuple[dict, tuple[Provider, ...], float]:
    meta, providers = load()
    return meta, tuple(providers), implied_mid()


def window(name: str) -> fx.Series:
    if name not in WINDOWS:
        raise ValueError(f"window must be one of {list(WINDOWS)}")
    n = WINDOWS[name]
    return series() if n is None else series().tail(n + 1)


def provider(name: str) -> Provider:
    for p in snapshot()[1]:
        if p.name == name:
            return p
    raise KeyError(name)


@lru_cache(maxsize=1)
def market() -> dict:
    s = series()
    stats = {}
    for name in WINDOWS:
        w = window(name)
        stats[name] = {
            "annual_vol": fx.annualized_vol(w),
            "annual_drift": fx.daily_drift(w) * fx.TRADING_DAYS,
            "daily_vol": fx.daily_vol(w),
            "max_drawdown": fx.max_drawdown(w),
            "high": max(w.rates),
            "low": min(w.rates),
            "start": w.dates[0].isoformat(),
        }
    year = s.tail(253)
    scores = {
        str(h): [asdict(sc) for sc in forecast.walk_forward(
            s,
            [forecast.random_walk, forecast.make_drift(), forecast.make_ar1(), forecast.make_moving_average()],
            horizon=h, step=5)]
        for h in (5, 20)
    }
    rets = fx.log_returns(s.rates)
    return {
        "source": "Bank of Canada, FXINRCAD daily average, inverted to INR per CAD",
        "latest": {"date": s.dates[-1].isoformat(), "rate": s.last},
        "percentile_1y": fx.percentile_rank(year),
        "ewma_annual_vol": fx.ewma_vol(s) * math.sqrt(fx.TRADING_DAYS),
        "windows": stats,
        "history": [[d.isoformat(), r] for d, r in zip(s.dates, s.rates)],
        "rolling_vol": [[d.isoformat(), v] for d, v in fx.rolling_vol(s, 21)],
        "returns_histogram": _histogram(rets, 41),
        "forecast_scores": scores,
    }


def compare_amount(amount: float) -> dict:
    meta, providers, mid = snapshot()
    rows = [asdict(b) for b in compare(list(providers), amount, mid)]
    for r in rows:
        r["kind"] = provider(r["provider"]).kind
        r["notes"] = provider(r["provider"]).notes
    worst = max(rows, key=lambda r: r["total_cost"]) if rows else None
    best = rows[0] if rows else None
    return {
        "amount": amount,
        "mid": mid,
        "mid_source": f"mid-market rate implied by the quotes, fetched {meta['fetched']}",
        "boc_latest": market()["latest"],
        "rows": rows,
        "spread_between_best_and_worst": (worst["total_cost"] - best["total_cost"]) if rows else 0,
    }


@lru_cache(maxsize=1)
def cost_curves() -> dict:
    _, providers, _ = snapshot()
    amounts = [100 + 50 * i for i in range(199)]  # $100 .. $10,000
    curves = {p.name: [p.cost(a) / a for a in amounts] for p in providers}
    winners = [min(providers, key=lambda p: p.cost(a)).name for a in amounts]
    # where the cheapest provider changes hands, and break-evens between them
    switches = []
    for i in range(1, len(amounts)):
        if winners[i] != winners[i - 1]:
            a, b = provider(winners[i - 1]), provider(winners[i])
            xs = break_even(a, b, amounts[i - 1], amounts[i], steps=50) or [amounts[i]]
            switches.append({"amount": xs[0], "from": a.name, "to": b.name})
    return {"amounts": amounts, "cost_pct": curves, "winner": winners, "switches": switches}


def timing_analysis(amount: float, provider_name: str, max_pieces: int = 4, gap_days: int = 5,
                    window_name: str = "3y", z: float = 1.645) -> dict:
    p = provider(provider_name)
    w = window(window_name)
    mu, sigma = fx.daily_drift(w), fx.daily_vol(w)
    s0 = snapshot()[2]
    rows = timing.compare_splits(amount, p, s0, mu, sigma, max_pieces, gap_days)
    best = timing.risk_adjusted_best(rows, z)
    backtests = []
    for r in rows[1:]:
        bt = timing.backtest_split(series(), amount, p, r.transfers, gap_days)
        backtests.append({"transfers": r.transfers, **asdict(bt)})
    return {
        "amount": amount, "provider": p.name, "gap_days": gap_days, "window": window_name,
        "mu_daily": mu, "sigma_daily": sigma, "s0": s0, "z": z,
        "plans": [asdict(r) for r in rows],
        "recommended": best.label,
        "backtests": backtests,
        "variance_formula": [
            {"transfers": n, "sd_pct": math.sqrt(timing.split_variance_approx(n, gap_days, sigma))}
            for n in range(1, max_pieces + 1)
        ],
    }


def target_analysis(rise_pct: float, days: int, window_name: str = "3y") -> dict:
    w = window(window_name)
    mu, sigma = fx.daily_drift(w), fx.daily_vol(w)
    s0 = series().last
    target = s0 * (1 + rise_pct / 100)
    return {
        "s0": s0, "target": target, "days": days, "rise_pct": rise_pct,
        "model_probability": timing.prob_hit_target(s0, target, mu, sigma, days),
        "historical_hit_rate": timing.empirical_hit_rate(w if len(w.rates) > days + 20 else series(),
                                                         rise_pct / 100, days),
        "cone": forecast.cone(s0, mu, sigma, days),
        "mu_daily": mu, "sigma_daily": sigma,
    }


def what_if(remittances: list[dict]) -> dict:
    """Re-price each recorded transfer with every provider in the snapshot,
    at that transfer's own mid-market rate."""
    _, providers, _ = snapshot()
    totals = {p.name: 0.0 for p in providers}
    actual = 0.0
    for r in remittances:
        if r["status"] == "declined":
            continue
        amount = r["amount"] / 100
        mid = float(r["mid_rate"])
        actual += (r["fee"] + r["markup_cost"]) / 100
        for p in providers:
            totals[p.name] += breakdown(p.quote(amount, mid), mid).total_cost
    best = min(totals, key=totals.get) if totals else None
    return {
        "actual_cost": actual,
        "by_provider": dict(sorted(totals.items(), key=lambda kv: kv[1])),
        "best_provider": best,
        "could_have_saved": actual - totals[best] if best else 0.0,
    }


def _histogram(xs: list[float], bins: int) -> dict:
    lo, hi = min(xs), max(xs)
    width = (hi - lo) / bins
    counts = [0] * bins
    for x in xs:
        counts[min(int((x - lo) / width), bins - 1)] += 1
    m, sd = fx.mean(xs), fx.stdev(xs)
    normal = [len(xs) * width * math.exp(-((lo + (i + 0.5) * width - m) ** 2) / (2 * sd * sd))
              / (sd * math.sqrt(2 * math.pi)) for i in range(bins)]
    kurt = sum((x - m) ** 4 for x in xs) / len(xs) / sd**4 - 3
    return {"lo": lo, "width": width, "counts": counts, "normal": normal, "excess_kurtosis": kurt}
