"""Everything the web page needs, as one JSON document.

The page does its own maths in the browser (static/remit.js) from this data,
so the same page runs on GitHub Pages with no server, or from FastAPI with the
ledger switched on. tests/test_js_parity.py checks the JavaScript gives the
same answers as the Python in this package.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone

from . import service


def build() -> dict:
    meta, providers, mid = service.snapshot()
    m = service.market()
    return {
        "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "quotes_fetched": meta["fetched"],
        "quotes_source": meta["source"],
        "mid": mid,
        "providers": [
            {"name": p.name, "kind": p.kind, "notes": p.notes,
             "points": [asdict(pt) for pt in p.points]}
            for p in providers
        ],
        "rates": {
            "source": m["source"],
            "dates": [d for d, _ in m["history"]],
            "values": [round(r, 4) for _, r in m["history"]],
        },
        "latest": m["latest"],
        "percentile_1y": m["percentile_1y"],
        "ewma_annual_vol": m["ewma_annual_vol"],
        "windows": m["windows"],
        "rolling_vol": m["rolling_vol"],
        "returns_histogram": m["returns_histogram"],
        "forecast_scores": m["forecast_scores"],
        "switches": service.cost_curves()["switches"],
    }
