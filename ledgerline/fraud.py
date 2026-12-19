"""A small, explainable rules-based risk engine.

Every rule returns points plus a human-readable reason, so a reviewer can see
exactly why a payment was flagged or declined. Real systems layer ML models on
top, but explainable rules are still the first line of defence.
"""
from dataclasses import dataclass, field
import sqlite3

FLAG_THRESHOLD = 40
DECLINE_THRESHOLD = 70


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


@dataclass
class RiskConfig:
    large_amount: int = 500_000          # $5,000.00
    velocity_window_s: int = 60
    velocity_max: int = 5                # > 5 transfers / minute is suspicious
    new_account_age_s: int = 24 * 3600
    new_account_amount: int = 100_000    # $1,000.00 from a day-old account
    drain_ratio: float = 0.9             # moving >90% of balance at once


@dataclass
class RiskResult:
    score: int = 0
    reasons: list[str] = field(default_factory=list)

    def add(self, points: int, reason: str) -> None:
        self.score += points
        self.reasons.append(reason)

    @property
    def decision(self) -> str:
        if self.score >= DECLINE_THRESHOLD:
            return "declined"
        if self.score >= FLAG_THRESHOLD:
            return "flagged"
        return "posted"


def assess(conn: sqlite3.Connection, source: sqlite3.Row, amount: int,
           balance: int, now: float, cfg: RiskConfig) -> RiskResult:
    r = RiskResult()

    if amount >= cfg.large_amount:
        r.add(40, f"large_amount: {_money(amount)} is over the {_money(cfg.large_amount)} limit")

    recent = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE source_id = ? AND kind = 'transfer' "
        "AND created_at >= ?",
        (source["id"], now - cfg.velocity_window_s),
    ).fetchone()[0]
    if recent >= cfg.velocity_max:
        r.add(50, f"velocity: {recent} transfers in the last {cfg.velocity_window_s}s")

    age = now - source["created_at"]
    if age < cfg.new_account_age_s and amount >= cfg.new_account_amount:
        r.add(30, f"new_account: opened {int(age // 60)} min ago, moving {_money(amount)}")

    if balance > 0 and amount >= balance * cfg.drain_ratio:
        r.add(20, f"account_drain: moving {amount / balance:.0%} of the balance at once")

    return r
