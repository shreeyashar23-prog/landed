# RupeeCheck

**Send C$1,000 home to India through a big bank and your family gets about ₹1,700 less than with the cheapest provider. RupeeCheck shows you where it goes, and who'd give them more.**

**[Try it live](https://shreeyashar23-prog.github.io/rupee-check/)** · rebuilt every morning with that day's Bank of Canada rate and fresh provider quotes

![CI](https://github.com/shreeyashar23-prog/rupee-check/actions/workflows/ci.yml/badge.svg)

![RupeeCheck demo](docs/demo.gif)

[Watch the demo video (MP4)](docs/demo.mp4)

---

## What it does

Type how much you're sending. You get one answer: who to send it with, how many rupees your family actually receives, and how much more that is than the worst option.

> **I'm sending C$1,000**
> Send with Western Union. Your family gets ₹63,747. That's ₹1,712 more than Royal Bank of Canada, which charges no fee but keeps C$31.72 in the exchange rate.

Already sent money? Type in the numbers from your receipt. It looks up the real exchange rate for that day and tells you what was kept from you.

> **Sent C$1,000 on 19 Nov 2026, no fee, they received ₹63,084**
> Kept from you in the exchange rate: C$31.66 (3.17%). The real rate that day was ₹65.15; you got ₹63.08. At today's prices, Western Union would have delivered ₹1,738 more.

And it answers the question every family argues about: *should we wait for a better rate?* (Short version: nobody can predict it, and a typical month's move is smaller than the gap between providers. Pick the cheap one and send when you need to.)

## Why I built this

My family sends money from Canada to relatives in India. Every app and bank says "no fee" or "great rate", and it's hard to tell what a transfer actually costs.

The trick is that there are two fees. The one on the receipt, and the one hidden in the exchange rate: the gap between the rate you get and the **mid-market rate** that banks trade at with each other. The banks that advertise "no fee" turned out to be the most expensive, because they keep around 3% in the rate. I wanted something my own family could use in ten seconds, and that I could check line by line.

## What I found (quotes from 19 Dec 2026)

**Sending C$1,000:**

| Provider | Visible fee | Hidden in the rate | Total cost | Family gets |
|---|---:|---:|---:|---:|
| Western Union | C$0.00 | C$4.99 (0.50%) | **C$4.99** | ₹63,747 |
| Remitly | C$0.00 | C$6.19 (0.62%) | C$6.19 | ₹63,670 |
| Wise | C$7.80 | C$0.00 (0.00%) | C$7.80 | ₹63,567 |
| WorldRemit | C$7.93 | C$0.41 (0.04%) | C$8.34 | ₹63,532 |
| Xoom | C$0.00 | C$14.02 (1.40%) | C$14.02 | ₹63,168 |
| TD Bank | C$0.00 | C$31.66 (3.17%) | C$31.66 | ₹62,039 |
| Royal Bank of Canada | C$0.00 | C$31.72 (3.17%) | C$31.72 | ₹62,035 |
| OFX | C$15.00 | C$31.93 (3.24%) | C$46.93 | ₹61,060 |

- **"No fee" is the most expensive kind of fee.** Both big banks charge C$0 upfront and keep about 3.2% in the rate.
- **The cheapest provider depends on the amount.** Below about C$420 WorldRemit wins; from there to C$10,000, Western Union; at C$10,000 Remitly takes over.
- **Over a year it adds up.** C$500 a month through a big bank loses **C$190** to the exchange rate, against about **C$30** at today's cheapest pricing.
- **Splitting a transfer doesn't pay.** Replaying every start day since 2017, splitting C$2,000 into two Wise transfers a week apart beat sending it all at once only **41%** of the time.
- **Nobody can predict the rate.** Four forecasting rules, tested on every week since 2018: none beat "the rate won't change".

These numbers are from one snapshot. The live site recomputes them every day, so they will drift.

## How it works (the maths)

Everything is written by hand in `ledgerline/remit/` using only Python's standard library, and ported line for line to `static/remit.js` so the website can run it in your browser. A parity test feeds the same inputs to both and checks they agree. On the site, all of this sits behind **Show me the maths**.

### 1. True cost of a transfer (`costs.py`)

With `A` = amount sent, `f` = fee, `r` = provider's rate, `m*` = mid-market rate:

```
rupees delivered   D = (A − f) · r
markup             μ = 1 − r / m*
total cost         C = A − D / m*  =  f  +  (A − f) · μ
                                      fee   hidden in the rate
```

Providers price in bands, so each one is a set of observed quotes (amount, fee, markup). Markup is a step function across bands; fees are linear between observed amounts when they rise and a step when they fall (a fee waived above a threshold). Within one band, cost is a straight line in `A`, so two providers' cost lines cross where

```
f₁(1 − μ₁) + μ₁A = f₂(1 − μ₂) + μ₂A    ⇒    A* = (f₁(1 − μ₁) − f₂(1 − μ₂)) / (μ₂ − μ₁)
```

Across bands the code scans for sign changes and refines each crossing by bisection.

### 2. Volatility (`fx.py`)

Log returns `rₜ = ln(Sₜ / Sₜ₋₁)` add up over time, so variances add too and `σ_annual = σ_daily · √252`. The EWMA estimate (RiskMetrics, λ = 0.94) weights recent days more: `σ²ₜ = λσ²ₜ₋₁ + (1 − λ)r²ₜ`. Over ten years the daily returns have excess kurtosis of about 1.6, so big moves happen more often than a normal distribution predicts.

### 3. Send now or split? (`timing.py`)

Model `ln Sₜ = ln S₀ + μt + σWₜ` (Brownian motion with drift). Then `Sₜ` is lognormal with

```
E[Sₜ]          = S₀ · e^{(μ + σ²/2)t}
Cov(Sₛ, Sₜ)    = S₀² · e^{(μ + σ²/2)(s + t)} · (e^{σ² min(s,t)} − 1)
```

A plan sends pieces at days `t₁…tₙ`; each piece delivers `wₖ · S(tₖ)` with `wₖ = (piece − fee(piece)) · (1 − markup)`. Its mean and variance follow exactly from the two formulas above (no simulation; a Monte Carlo test in `tests/` checks them). Sending everything today has zero rate risk. For intuition, `n` equal pieces `Δ` days apart give

```
Var(average log rate) ≈ σ²Δ · (n − 1)(2n − 1) / (6n)     using Σᵢⱼ min(i, j) = (n − 1)n(2n − 1)/6
```

The page picks the plan with the best `E − z·SD`; `z = 1.645` means "best outcome you beat 95% of the time".

### 4. Will the rate hit my target? (`timing.py`)

For Brownian motion with drift, the chance the running maximum reaches `b = ln(target / S₀)` within `T` days is

```
P = Φ((μT − b) / (σ√T)) + e^{2μb/σ²} · Φ((−b − μT) / (σ√T))
```

(reflection principle plus a change of measure for the drift). Tests check it against simulation. Using the last three years, the model gives **55%** for a 1% rise within 20 trading days; history says it happened **43%** of the time. The gap is the model's assumptions showing: real rates trend and mean-revert in ways a random walk doesn't.

### 5. Forecasting contest (`forecast.py`)

Four models, each fitted only on data before the day it forecasts: no change (random walk), trend (last year's average daily move), AR(1) on daily returns by least squares, and mean reversion to a 20-day average. Scored on RMSE, MAE, directional accuracy, and Theil's U (model RMSE ÷ random-walk RMSE). On CAD/INR, U is above 1 for every model at both 1-week and 1-month horizons.

## The ledger underneath

A transfer to India touches two currencies, and the ledger books it so that **each currency balances separately**. For C$1,000 with a C$5 fee at a rate 1% under mid (mid ₹64.00, rate ₹63.36):

| Account | CAD | INR |
|---|---:|---:|
| Family account | −1,000.00 | |
| Transfer fees paid | +5.00 | |
| Hidden FX markup paid | +9.95 | |
| Currency conversion (clearing) | +985.05 | −63,043.20 |
| Relatives in India | | +63,043.20 |

The conversion account is valued at the mid-market rate, so whatever the provider kept by giving a worse rate falls out as its own line. The total ever lost to markups is simply the balance of one account. The ledger itself is built like a payments backend:

- **Integer money:** cents and paise, never floats. Rates are stored as exact decimal strings and rounded once, banker's rounding.
- **Idempotency keys** on every write: a retried request returns the original transfer; reusing a key for a different request is `409 Conflict`.
- **Atomic writes:** the balance check and all six entries happen inside one locked database transaction.
- **Rules-based risk checks** (large amount, velocity, new account, account drain) with plain-English reasons.
- **`/audit`** proves every transaction nets to zero in every currency.

## Known issues

- **Quotes come from Wise's public comparison feed**, and Wise is one of the providers being compared. I keep the raw numbers and timestamps (`data/quotes_cad_inr.json`) and cross-check its mid-market rate against the Bank of Canada's; they agree to within about 0.15%.
- **The receipt checker uses the Bank of Canada's daily average.** The real rate at the minute you sent can differ by a few tenths of a percent, so small results (under about 0.3%) are within noise.
- **Only 8 providers at 8 amounts.** Prices between those amounts are interpolated, and promotions for first transfers aren't captured.
- **The timing model is a random walk with constant volatility.** Real CAD/INR returns are fat-tailed, and the model says 55% where history says 43% for a 1% rise in a month. Both numbers are shown.
- If a data source is down when the site rebuilds, it falls back to the last committed snapshot and the date at the top of the page says so.
- Not financial advice.

## What's next

- Other corridors families use (USD and GBP to INR, CAD to PHP).
- Upload a photo of a receipt instead of typing the numbers.
- Track quotes over time to see which providers change their markup when the rupee moves.

## Run it yourself

```bash
git clone https://github.com/shreeyashar23-prog/rupee-check && cd rupee-check
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

uvicorn ledgerline.main:app --reload     # http://localhost:8000, includes the family ledger
python scripts/build_site.py             # or build the static site into site/
pytest -q                                # 58 tests (5 check the Python and JavaScript maths agree)
```

Refresh the data with `python scripts/fetch_rates.py` (Bank of Canada) and `python scripts/fetch_quotes.py` (provider quotes). The local server starts with clearly labelled sample data; set `LEDGERLINE_DEMO=0` to start empty.

The live site is built by `.github/workflows/pages.yml` every morning: fetch rates, fetch quotes, build, deploy to GitHub Pages. It never commits, so the repo history stays clean.

## API

| Method | Path | What it does |
|---|---|---|
| `GET` | `/data.json` | Everything the page needs: quotes, rates, risk stats (the page does the rest in your browser) |
| `GET` | `/api/compare?amount=1000` | Every provider's fee, markup and total cost, cheapest first |
| `GET` | `/api/curves` | Cost curves C$100 to C$10,000 and where the cheapest provider changes |
| `GET` | `/api/market` | Rate history, volatility by window, rolling volatility, return histogram, forecast scores |
| `GET` | `/api/timing?amount=2000&provider=Wise&pieces=4&gap=5&window=3y&z=1.645` | Send now vs split: expected value, spread, backtest |
| `GET` | `/api/target?rise_pct=1&days=20` | Probability of reaching a target rate, model vs history |
| `POST` | `/remittances` | Book a transfer (needs `Idempotency-Key`) |
| `GET` | `/remittances` | Booked transfers, ledger totals and "what if" savings |
| `POST` | `/accounts`, `/deposits`, `/withdrawals`, `/transfers` | The general ledger API |
| `GET` | `/audit` | Proves the books balance |

## Project layout

```
ledgerline/        the Python package (named after the double-entry ledger engine it started as)
  ledger.py        double-entry ledger: accounts, idempotency, atomic multi-currency postings
  db.py            SQLite schema (integer minor units)
  fraud.py         explainable risk rules
  main.py          FastAPI routes
  seed.py          labelled sample data
  remit/
    costs.py       fee vs hidden markup, provider pricing bands, break-even amounts
    fx.py          rate history, volatility, EWMA, drawdown
    timing.py      send-now vs split (exact lognormal moments), target-rate probability, backtests
    forecast.py    walk-forward forecasting contest
    providers.py   loads the quote snapshot
    service.py     turns results into JSON for the API
    site.py        everything the website needs, as one data.json
  static/          the website: HTML, CSS, remit.js (the maths in JS), hand-written SVG charts
data/              Bank of Canada rates and the quote snapshot
scripts/           data refresh scripts, site builder and a terminal demo
tests/             58 tests: maths against algebra and simulation, ledger invariants, API, Python/JS parity
```
