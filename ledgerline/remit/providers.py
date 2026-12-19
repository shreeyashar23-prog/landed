"""Turn the quote snapshot (data/quotes_cad_inr.json) into Provider models."""

from __future__ import annotations

import json
from pathlib import Path

from .costs import PricePoint, Provider

DATA = Path(__file__).resolve().parents[2] / "data"
SNAPSHOT = DATA / "quotes_cad_inr.json"

KIND = {"bank": "bank", "moneyTransferProvider": "transfer company"}


def load(path: str | Path = SNAPSHOT) -> tuple[dict, list[Provider]]:
    raw = json.loads(Path(path).read_text())
    providers = []
    for p in raw["providers"]:
        # one point per amount; if a provider returned several quotes for the
        # same amount (e.g. two delivery methods) keep the cheapest
        best: dict[float, PricePoint] = {}
        for q in p["quotes"]:
            pt = PricePoint(q["amount"], q["fee"], q["markup_pct"] / 100)
            cur = best.get(pt.amount)
            if cur is None or _cost(pt) < _cost(cur):
                best[pt.amount] = pt
        dates = sorted({q["collected"][:10] for q in p["quotes"]})
        providers.append(Provider(
            name=p["name"],
            kind=KIND.get(p["type"], p["type"]),
            points=tuple(best.values()),
            # only worth mentioning when a quote is older than the snapshot itself
            notes="" if dates == [raw["fetched"][:10]] else "quote from " + ", ".join(dates),
        ))
    meta = {k: v for k, v in raw.items() if k != "providers"}
    return meta, providers


def implied_mid(path: str | Path = SNAPSHOT) -> float:
    """The mid-market rate the snapshot's markups were measured against:
    rate / (1 - markup) for any quote. We take the median across quotes."""
    raw = json.loads(Path(path).read_text())
    mids = sorted(
        q["rate"] / (1 - q["markup_pct"] / 100)
        for p in raw["providers"] for q in p["quotes"]
        if q["collected"][:10] == raw["fetched"][:10]
    )
    return mids[len(mids) // 2]


def _cost(pt: PricePoint) -> float:
    return pt.fee + (pt.amount - pt.fee) * pt.markup
