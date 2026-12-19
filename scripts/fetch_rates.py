"""Download the Bank of Canada's daily INR/CAD series and store it as INR per CAD.

The Bank publishes FXINRCAD = Canadian dollars per 1 rupee (5 decimals), so we
invert it. Five decimals on a number near 0.016 means the inverted rate is only
precise to about +/-0.03%, far below the ~0.4% daily moves we care about.

    python scripts/fetch_rates.py            # writes data/cad_inr.csv
"""
import csv
import io
import sys
import urllib.request
from pathlib import Path

URL = "https://www.bankofcanada.ca/valet/observations/FXINRCAD/csv?start_date={start}"
OUT = Path(__file__).resolve().parent.parent / "data" / "cad_inr.csv"


def fetch(start: str = "2017-01-03") -> list[tuple[str, float]]:
    with urllib.request.urlopen(URL.format(start=start), timeout=60) as resp:
        text = resp.read().decode("utf-8-sig")
    body = text.split('"OBSERVATIONS"', 1)[1]
    rows = []
    for r in csv.DictReader(io.StringIO(body.strip())):
        value = r.get("FXINRCAD", "").strip()
        if value:
            rows.append((r["date"], 1 / float(value)))
    return rows


def main() -> None:
    rows = fetch(*sys.argv[1:2])
    with OUT.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "inr_per_cad", "source"])
        for d, v in rows:
            w.writerow([d, f"{v:.4f}", "Bank of Canada FXINRCAD (inverted)"])
    print(f"wrote {len(rows)} rows to {OUT}, latest {rows[-1][0]}: {rows[-1][1]:.2f} INR per CAD")


if __name__ == "__main__":
    main()
