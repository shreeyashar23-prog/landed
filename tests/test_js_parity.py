"""The web page does its maths in JavaScript (static/remit.js). This runs it
under Node and checks it against the Python for the same inputs."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ledgerline.remit import fx, service, timing
from ledgerline.remit.costs import compare
from ledgerline.remit.site import build

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

CASES = {
    "amounts": [75, 100, 333, 1000, 2600, 5000, 12000],
    "splits": [[2000, "Wise", 0.0001, 0.004], [3000, "Western Union", -0.0002, 0.0035]],
    "backtests": [[2000, "Wise", 2], [1500, "Remitly", 3]],
    "targets": [[64.0, 64.64, 0.0001, 0.0035, 20], [64.0, 66.0, -0.0001, 0.004, 60], [64.0, 63.0, 0, 0.004, 5]],
    "hits": [[0.01, 20], [0.02, 60]],
    "dates": ["2017-01-03", "2020-03-15", "2026-12-18", "2030-01-01"],
}


@pytest.fixture(scope="module")
def js():
    data = build()
    # rates are rounded to 4 dp in the page data, so compare against those
    data_rates = data["rates"]["values"]
    proc = subprocess.run([NODE, str(Path(__file__).with_name("js_parity.js"))],
                          input=json.dumps({"data": data, "cases": CASES}),
                          capture_output=True, text=True, check=True)
    return data, data_rates, json.loads(proc.stdout)


def test_compare_matches(js):
    data, _, out = js
    _, providers, mid = service.snapshot()
    for amount, js_rows in zip(CASES["amounts"], out["compare"]):
        py_rows = compare(list(providers), amount, mid)
        assert [r[0] for r in js_rows] == [b.provider for b in py_rows]
        for (_, c, d), b in zip(js_rows, py_rows):
            assert c == pytest.approx(b.total_cost, rel=1e-9)
            assert d == pytest.approx(b.inr_delivered, rel=1e-9)


def test_split_stats_match(js):
    _, _, out = js
    mid = service.snapshot()[2]
    for (amount, name, mu, sigma), js_rows in zip(CASES["splits"], out["splits"]):
        py_rows = timing.compare_splits(amount, service.provider(name), mid, mu, sigma, 4, 5)
        assert len(js_rows) == len(py_rows)
        for (m, sd, fees), r in zip(js_rows, py_rows):
            assert m == pytest.approx(r.expected_inr, rel=1e-9)
            assert sd == pytest.approx(r.sd_inr, rel=1e-6, abs=1e-6)
            assert fees == pytest.approx(r.fees, rel=1e-9)


def test_backtests_match(js):
    _, rates, out = js
    series = fx.Series(service.series().dates, tuple(rates))
    for (amount, name, n), j in zip(CASES["backtests"], out["backtests"]):
        bt = timing.backtest_split(series, amount, service.provider(name), n, 5)
        assert j["windows"] == bt.windows
        assert j["split_won"] == pytest.approx(bt.split_won)
        assert j["mean_diff_inr"] == pytest.approx(bt.mean_diff_inr, rel=1e-9)
        assert j["p05_diff_inr"] == pytest.approx(bt.p05_diff_inr, rel=1e-9)


def test_target_probability_matches(js):
    _, rates, out = js
    for args, p in zip(CASES["targets"], out["targets"]):
        assert p == pytest.approx(timing.prob_hit_target(*args), abs=1e-12)
    series = fx.Series(service.series().dates, tuple(rates))
    for (rise, days), h in zip(CASES["hits"], out["hits"]):
        assert h == pytest.approx(timing.empirical_hit_rate(series, rise, days))


def test_rate_lookup(js):
    data, _, out = js
    assert out["rateOn"][0]["date"] == "2017-01-03"
    assert out["rateOn"][1]["date"] <= "2020-03-15"  # a Sunday: falls back to Friday
    assert out["rateOn"][3]["date"] == data["latest"]["date"]
