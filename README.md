# Ledgerline

**What it really costs to send money from Canada to India: real quotes, the fee hidden in the exchange rate, rate risk, and a double-entry ledger that records every transfer.**

Built by [Shreeya](https://github.com/shreeyashar23-prog) · Python · FastAPI · SQLite · vanilla JS + hand-drawn SVG charts · no maths libraries

![CI](https://github.com/shreeyashar23-prog/ledgerline/actions/workflows/ci.yml/badge.svg)

![Ledgerline demo](docs/demo.gif)

▶ **[Watch the demo video (MP4)](docs/demo.mp4)**

---

## Why I built this

My family sends money from Canada to relatives in India. Every app and bank says something like "no fee" or "great rate", and it's hard to tell what a transfer actually costs. So I measured it.

Every provider quotes two numbers: a **fee** and an **exchange rate**. The fee is easy to see. The rate hides a second fee: the gap between the rate you get and the **mid-market rate**, the rate banks trade at with each other. Ledgerline puts both on the same scale, then goes a step further and asks the questions my family actually asks: *Should we send it all now or split it up? Should we wait for a better rate? Can anyone predict where the rate is going?*

## What the data says (quotes from 19 Dec 2026)

**Sending C$1,000:**

| Provider | Visible fee | Hidden in the rate | Total cost | Recipient gets |
|---|---:|---:|---:|---:|
| Western Union | C$0.00 | C$4.99 (0.50%) | **C$4.99** | ₹63,747 |
| Remitly | C$0.00 | C$6.19 (0.62%) | C$6.19 | ₹63,670 |
| Wise | C$7.80 | C$0.00 (0.00%) | C$7.80 | ₹63,567 |
| WorldRemit | C$7.93 | C$0.41 (0.04%) | C$8.34 | ₹63,532 |
| Xoom | C$0.00 | C$14.02 (1.40%) | C$14.02 | ₹63,168 |
| TD Bank | C$0.00 | C$31.66 (3.17%) | C$31.66 | ₹62,039 |
| Royal Bank of Canada | C$0.00 | C$31.72 (3.17%) | C$31.72 | ₹62,035 |
| OFX | C$15.00 | C$31.93 (3.24%) | C$46.93 | ₹61,060 |

- **"No fee" is the most expensive kind of fee.** Both big banks charge C$0 upfront and keep about 3.2% in the rate, so the family in India gets **₹1,709 less** than with the cheapest option on a C$1,000 transfer.
- **The cheapest provider depends on the amount.** Below about C$420 WorldRemit wins (its fee is small and its rate is almost mid-market); from there to C$10,000, Western Union's 0.5% markup with no fee wins; at C$10,000 Remitly's better high-amount rate takes over.
- **Over a year it adds up.** C$500 a month through a big bank loses **C$190** to the exchange rate. The same twelve transfers at today's Western Union pricing would cost about **C$30**.
- **Splitting a transfer doesn't pay.** Replaying every start day since 2017, splitting C$2,000 into two Wise transfers a week apart beat sending it all at once only **41%** of the time, and lost ₹94 on average, mostly to the extra fee.
- **Nobody can predict the rate.** Four forecasting rules, tested walk-forward on every week since 2018: none beat "the rate won't change".

## What's on the dashboard

1. **Where the money goes.** Pick an amount; every provider's cost split into fee and hidden markup, with the full calculation shown for any provider you click.
2. **Cheapest at every amount.** Cost curves from C$100 to C$10,000 and the exact amounts where the cheapest provider changes.
3. **How much the rate moves.** Ten years of daily Bank of Canada rates, volatility (plain and EWMA), worst drawdown, and a histogram showing the daily moves are fat-tailed.
4. **Send now or split?** Expected rupees and a 90% range for each plan, from exact lognormal formulas, plus a historical backtest of every possible start day.
5. **Waiting for a better rate.** The probability the rate reaches your target within N days, from a closed-form formula, checked against how often it actually happened.
6. **Can anyone predict it?** A walk-forward forecasting contest scored with RMSE and Theil's U.
7. **The family ledger.** Record a transfer; it's booked in double entry with the fee and the hidden markup in their own accounts.

## The maths

All of it is written by hand in `ledgerline/remit/` using only Python's standard library, so every formula is readable in the code.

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

The dashboard picks the plan with the best `E − z·SD`; `z = 1.645` means "best outcome you beat 95% of the time".

### 4. Will the rate hit my target? (`timing.py`)

For Brownian motion with drift, the chance the running maximum reaches `b = ln(target / S₀)` within `T` days is

```
P = Φ((μT − b) / (σ√T)) + e^{2μb/σ²} · Φ((−b − μT) / (σ√T))
```

(reflection principle plus a change of measure for the drift). Tests check it against simulation. Using the last three years, the model gives **55%** for a 1% rise within 20 trading days; history says it happened **43%** of the time. The gap is the model's assumptions showing: real rates trend and mean-revert in ways a random walk doesn't.

### 5. Forecasting contest (`forecast.py`)

Four models, each fitted only on data before the day it forecasts: no change (random walk), trend (last year's average daily move), AR(1) on daily returns by least squares, and mean reversion to a 20-day average. Scored on RMSE, MAE, directional accuracy, and Theil's U (model RMSE ÷ random-walk RMSE). On CAD/INR, U is above 1 for every model at both 1-week and 1-month horizons.

## The ledger

A transfer to India touches two currencies, and the ledger books it so that **each currency balances separately**. For C$1,000 with a C$5 fee at a rate 1% under mid (mid ₹64.00, rate ₹63.36):

| Account | CAD | INR |
|---|---:|---:|
| Family account | −1,000.00 | |
| Transfer fees paid | +5.00 | |
| Hidden FX markup paid | +9.95 | |
| Currency conversion (clearing) | +985.05 | −63,043.20 |
| Relatives in India | | +63,043.20 |

The conversion account is valued at the mid-market rate, so whatever the provider kept by giving a worse rate falls out as its own line. The total ever lost to markups is simply the balance of one account. Everything from the original Ledgerline still applies:

- **Integer money:** cents and paise, never floats. Rates are stored as exact decimal strings and rounded once, banker's rounding.
- **Idempotency keys** on every write: a retried request returns the original transfer; reusing a key for a different request is `409 Conflict`.
- **Atomic writes:** the balance check and all six entries happen inside one locked database transaction.
- **Rules-based risk checks** (large amount, velocity, new account, account drain) with plain-English reasons.
- **`/audit`** proves every transaction nets to zero in every currency.

## Data and its limits

- **Exchange rates:** Bank of Canada series `FXINRCAD` (daily average, CAD per rupee, five decimals), inverted to rupees per CAD. 2,486 trading days, Jan 2017 to Dec 2026. The rounding limits precision to about ±0.03%, far below the ~0.35% typical daily move. Refresh with `python scripts/fetch_rates.py`.
- **Provider quotes:** a snapshot of 57 quotes from 8 providers at 8 amounts, from Wise's public comparison feed, which records the fee and rate each provider quoted and when. **Wise is one of the providers being compared**, so I keep the raw numbers and timestamps (`data/quotes_cad_inr.json`) and cross-check its mid-market rate (₹64.07) against the Bank of Canada's (₹63.98 the day before). Quotes go stale fast; refresh with `python scripts/fetch_quotes.py`.
- **Assumptions:** a provider's markup stays the same when the mid-market rate moves; the "what if" savings re-price past transfers at today's fees and markups; the timing model is a random walk with drift and constant volatility, which the fat tails and the target-rate check show is only an approximation.
- Not financial advice.

## Run it

```bash
git clone https://github.com/shreeyashar23-prog/ledgerline && cd ledgerline
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

uvicorn ledgerline.main:app --reload
```

Open **http://localhost:8000** for the dashboard or **http://localhost:8000/docs** for the API.

```bash
pytest -q                  # 53 tests
python scripts/demo.py     # the headline numbers in your terminal
```

The dashboard starts with clearly labelled sample data (C$500 a month through a big bank). Set `LEDGERLINE_DEMO=0` to start empty.

## API

| Method | Path | What it does |
|---|---|---|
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
ledgerline/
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
  static/          dashboard: HTML, CSS, and hand-written SVG charts
data/              Bank of Canada rates and the quote snapshot
scripts/           data refresh scripts and a terminal demo
tests/             53 tests: maths against algebra and simulation, ledger invariants, API
```
