"""Build the static website into site/ (what GitHub Pages serves).

    python scripts/build_site.py            # writes site/index.html, site/static/*, site/data.json
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ledgerline.remit.site import build  # noqa: E402

OUT = ROOT / "site"
STATIC = ROOT / "ledgerline" / "static"


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "static").mkdir(parents=True)
    shutil.copy(STATIC / "index.html", OUT / "index.html")
    for name in ("style.css", "remit.js", "charts.js", "app.js"):
        shutil.copy(STATIC / name, OUT / "static" / name)
    (OUT / "data.json").write_text(json.dumps(build(), separators=(",", ":")))
    (OUT / ".nojekyll").write_text("")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"built {OUT} ({size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
