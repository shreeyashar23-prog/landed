"""Snapshot real CAD -> INR quotes for several send amounts.

Source: Wise's public comparison endpoint, which records the fee and rate that
banks and transfer companies actually quoted, and when. Wise is one of the
providers being compared, so treat it as an interested party: we keep its raw
numbers, timestamps and markups, and cross-check its mid-market rate against
the Bank of Canada's (see README, "Data and its limits").

    python scripts/fetch_quotes.py      # writes data/quotes_cad_inr.json
"""
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = ("https://api.wise.com/v4/comparisons/?sourceCurrency=CAD&targetCurrency=INR"
       "&sendAmount={amount}")
AMOUNTS = [100, 250, 500, 1000, 2000, 3000, 5000, 10000]
OUT = Path(__file__).resolve().parent.parent / "data" / "quotes_cad_inr.json"


def main() -> None:
    providers: dict[str, dict] = {}
    for amount in AMOUNTS:
        with urllib.request.urlopen(URL.format(amount=amount), timeout=30) as resp:
            data = json.load(resp)
        for p in data["providers"]:
            entry = providers.setdefault(p["name"], {"name": p["name"], "type": p.get("type", ""), "quotes": []})
            for q in p["quotes"]:
                entry["quotes"].append({
                    "amount": amount,
                    "fee": round(q["fee"], 2),
                    "rate": q["rate"],
                    "markup_pct": round(q["markup"], 4),
                    "received_inr": q["receivedAmount"],
                    "collected": q["dateCollected"],
                })
        time.sleep(1)
    snapshot = {
        "corridor": "CAD->INR",
        "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://api.wise.com/v4/comparisons/",
        "providers": sorted(providers.values(), key=lambda p: p["name"]),
    }
    OUT.write_text(json.dumps(snapshot, indent=1) + "\n")
    print(f"wrote {sum(len(p['quotes']) for p in snapshot['providers'])} quotes "
          f"from {len(providers)} providers to {OUT}")


if __name__ == "__main__":
    main()
