"""The true cost of a transfer.

Every provider quotes two numbers: a fee and an exchange rate. The fee is easy
to see. The exchange rate hides a second fee: the gap between the rate you get
and the mid-market rate (the midpoint banks trade at with each other).

Conventions used throughout:
    amount   money you hand over, in the source currency, fee included
    fee      upfront fee in the source currency, taken out of `amount`
    rate     INR per 1 unit of source currency that the provider gives you
    mid      mid-market INR per 1 unit of source currency

    inr_delivered = (amount - fee) * rate
    ideal_inr     = amount * mid          (no fee, no markup)
    total_cost    = amount - inr_delivered / mid
                  = fee + (amount - fee) * (1 - rate / mid)
                    ^^^   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
                    visible        hidden FX markup
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PricePoint:
    """One observed quote: at this send amount, this fee and this markup."""

    amount: float
    fee: float
    markup: float  # fraction below mid, e.g. 0.005 = 0.5%


@dataclass(frozen=True)
class Provider:
    """A provider's pricing in one corridor, built from observed quotes.

    Providers price in bands (Remitly's rate improves above $5,000, Wise's
    fee grows with the amount), so we keep every observed point and read
    between them:
      * markup is a step function: the band of the largest observed amount
        at or below yours (the first band below the smallest observation);
      * fee is linear between observed amounts when it rises (fees that
        scale with the amount), but a step when it falls (a fee waived
        above a threshold), flat below the first observation and extended
        along the last rising slope above the final one.
    We assume a provider keeps the same markup when the mid-market rate moves.
    """

    name: str
    kind: str  # "bank" or "transfer company"
    points: tuple[PricePoint, ...]
    notes: str = ""

    def __post_init__(self):
        if not self.points:
            raise ValueError(f"{self.name}: no price points")
        object.__setattr__(self, "points", tuple(sorted(self.points, key=lambda p: p.amount)))

    @property
    def min_amount(self) -> float:
        return self.points[0].amount

    def markup_at(self, amount: float) -> float:
        chosen = self.points[0]
        for p in self.points:
            if p.amount <= amount:
                chosen = p
        return chosen.markup

    def fee(self, amount: float) -> float:
        pts = self.points
        if amount <= pts[0].amount or len(pts) == 1:
            return pts[0].fee
        for a, b in zip(pts, pts[1:]):
            if amount < b.amount and b.fee < a.fee:
                return a.fee
            if amount <= b.amount:
                return a.fee + (b.fee - a.fee) * (amount - a.amount) / (b.amount - a.amount)
        a, b = pts[-2], pts[-1]
        slope = max((b.fee - a.fee) / (b.amount - a.amount), 0.0)
        return b.fee + slope * (amount - b.amount)

    def rate(self, mid: float, amount: float) -> float:
        return mid * (1 - self.markup_at(amount))

    def quote(self, amount: float, mid: float) -> "Quote":
        return Quote(self.name, amount, self.fee(amount), self.rate(mid, amount))

    def cost(self, amount: float) -> float:
        """Total cost in source currency; independent of the mid rate."""
        fee = self.fee(amount)
        return fee + (amount - fee) * self.markup_at(amount)


@dataclass(frozen=True)
class Quote:
    provider: str
    amount: float
    fee: float
    rate: float


@dataclass(frozen=True)
class Breakdown:
    provider: str
    amount: float
    inr_delivered: float
    ideal_inr: float
    fee: float
    fx_markup_cost: float
    total_cost: float
    total_cost_pct: float
    markup_pct: float
    effective_rate: float
    inr_lost: float


def breakdown(quote: Quote, mid: float) -> Breakdown:
    if mid <= 0:
        raise ValueError("mid-market rate must be positive")
    if quote.fee >= quote.amount:
        raise ValueError("fee is larger than the amount sent")
    net = quote.amount - quote.fee
    delivered = net * quote.rate
    ideal = quote.amount * mid
    markup = 1 - quote.rate / mid
    fx_cost = net * markup
    total = quote.fee + fx_cost
    return Breakdown(
        provider=quote.provider,
        amount=quote.amount,
        inr_delivered=delivered,
        ideal_inr=ideal,
        fee=quote.fee,
        fx_markup_cost=fx_cost,
        total_cost=total,
        total_cost_pct=total / quote.amount,
        markup_pct=markup,
        effective_rate=delivered / quote.amount,
        inr_lost=ideal - delivered,
    )


def compare(providers: list[Provider], amount: float, mid: float) -> list[Breakdown]:
    """Every provider's breakdown for `amount`, cheapest first."""
    rows = [breakdown(p.quote(amount, mid), mid) for p in providers if p.fee(amount) < amount]
    return sorted(rows, key=lambda b: b.total_cost)


def cheapest_by_amount(providers: list[Provider], amounts: list[float]) -> list[tuple[float, str]]:
    """Which provider wins at each amount: the lower envelope of the cost curves."""
    return [(x, min(providers, key=lambda p: p.cost(x)).name) for x in amounts]


def break_even(a: Provider, b: Provider, lo: float = 50.0, hi: float = 10_000.0, steps: int = 2000) -> list[float]:
    """Amounts where a and b cost exactly the same.

    cost_a(x) - cost_b(x) is piecewise linear with jumps at band edges, so we
    scan a fine grid for sign changes and refine each one by bisection.
    Points where the gap jumps across zero at a band edge are reported as
    that edge.
    """
    def gap(x: float) -> float:
        return a.cost(x) - b.cost(x)

    xs = [lo + (hi - lo) * i / steps for i in range(steps + 1)]
    out: list[float] = []
    for x0, x1 in zip(xs, xs[1:]):
        g0, g1 = gap(x0), gap(x1)
        if g0 == 0:
            out.append(x0)
            continue
        if g0 * g1 < 0:
            for _ in range(60):
                m = (x0 + x1) / 2
                if gap(x0) * gap(m) <= 0:
                    x1 = m
                else:
                    x0 = m
            out.append((x0 + x1) / 2)
    return out
