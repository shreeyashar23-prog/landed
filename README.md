# Ledgerline

**A payments backend that moves money the way banks and fintechs do: double-entry, never double-charged, with a live fraud engine.**
Built by [Shreeya](https://github.com/shreeyashar23-prog) · Python · FastAPI · SQLite · vanilla JS

![CI](https://github.com/shreeyashar23-prog/ledgerline/actions/workflows/ci.yml/badge.svg)

![Ledgerline demo](docs/demo.gif)

▶ **[Watch the full demo video (53 s, MP4)](docs/demo.mp4)**

---

## The idea

In Toronto, a lot of money moves between roommates: rent to the landlord, splitting groceries, "e-Transfer me for the pizza". Each of those taps looks simple, but behind it a payments system has to answer hard questions:

- What if the app retries because the subway killed your signal? **Don't charge twice.**
- What if two payments hit the same account at the same millisecond? **Don't let the balance go negative.**
- What if a brand-new account suddenly tries to send out $5,800? **Stop it, and explain why.**
- After millions of payments, **can you prove that no money was created or lost?**

Ledgerline is my answer to those questions. The demo is a small Toronto household (Shreeya, her roommate Maya, the landlord, the corner café) and a *Fraud lab* that fires real attacks at the API.

## What it does

| Problem | How Ledgerline handles it |
|---|---|
| **Money appearing or vanishing** | Double-entry bookkeeping. Every payment writes a debit and a matching credit that sum to zero. Balances are *derived* from those entries, never stored, so they can't drift. A live badge proves the books balance. |
| **Double charges on retries** | Every write needs an `Idempotency-Key` (the same pattern Stripe uses). Retrying returns the original result. Reusing a key for a *different* payment gets `409 Conflict`. |
| **Double-spend race conditions** | The balance check and the write happen in one locked database transaction. The Fraud lab fires 10 payments at once for 40% of a balance each: exactly 2 succeed. |
| **Fraud** | An explainable rules engine scores every outgoing payment 0–100 (large amount, velocity, brand-new account, account drain). Under 40 is posted, 40–69 is posted and flagged for review, and 70 or more is declined, with plain-English reasons. |
| **Rounding errors** | Money is stored as integer cents. `10.5` cents is rejected. |
| **Audit trail** | Declined payments are still recorded, with their risk reasons, so there's a record of every attempt. |

## Screenshots

| Live dashboard | Journal entries for one payment |
|---|---|
| ![Dashboard](docs/dashboard.png) | ![Journal](docs/journal.png) |

## Run it

```bash
git clone https://github.com/shreeyashar23-prog/ledgerline && cd ledgerline
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

uvicorn ledgerline.main:app --reload
```

Open **http://localhost:8000** for the dashboard, or **http://localhost:8000/docs** for interactive API docs.

```bash
pytest -q                  # 25 tests, including a 20-thread race test
python scripts/demo.py     # command-line walkthrough of the API
```

Set `LEDGERLINE_DEMO=0` to turn off the demo data and the reset button.

## Architecture

```
  Browser dashboard (static/app.js)     any client: mobile app, partner bank, curl
                  │                                       │
                  └────────────── REST / JSON ────────────┘
                                     │
                         FastAPI routes   ledgerline/main.py
                                     │
                         Ledger service   ledgerline/ledger.py
           ┌─────────────────────────┼──────────────────────────┐
     idempotency check        balance check            risk engine (fraud.py)
           └─────────────────────────┼──────────────────────────┘
                                     │  one atomic DB transaction
                 accounts · transactions · entries   (SQLite, db.py)
```

Deposits and withdrawals post against a system "outside world" account per currency, so even cash entering and leaving the system stays double-entry.

## API

| Method | Path | Notes |
|---|---|---|
| `POST` | `/accounts` | `{"name": "Maya", "currency": "CAD"}` |
| `GET` | `/accounts` · `/accounts/{id}` | Balances derived from entries |
| `GET` | `/accounts/{id}/statement` | Entries with running balance |
| `POST` | `/deposits` · `/withdrawals` | Need an `Idempotency-Key` header |
| `POST` | `/transfers` | Needs an `Idempotency-Key`; risk-scored |
| `GET` | `/transactions` · `/transactions/{id}` | Feed, or one payment with its journal entries and risk reasons |
| `GET` | `/stats` | Volume, flagged, blocked, plus the audit result |
| `GET` | `/audit` | Verifies the double-entry invariants |

```bash
curl -X POST localhost:8000/transfers \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: 7b1e2c...' \
  -d '{"source_id": "acc_...", "dest_id": "acc_...", "amount": 1850, "description": "Pizza night"}'
```

## Risk rules

| Rule | Points | Real-world pattern |
|---|---|---|
| Amount ≥ $5,000 | 40 | Large transfers get a second look |
| More than 5 transfers in 60 s | 50 | Card testing, bots |
| Account < 24 h old moving ≥ $1,000 | 30 | Mule accounts, synthetic identities |
| Moving ≥ 90% of the balance at once | 20 | Account takeover "drain" |

## Design decisions (and trade-offs)

- **Derived balances instead of a balance column.** They can never get out of sync, but reads get slower as history grows. The next step would be periodic balance snapshots.
- **A declined payment uses up its idempotency key**, so retrying gets the same decline, not a second chance to get past the fraud check. **Insufficient funds doesn't use up the key**, so the user can top up and retry.
- **Rules before ML.** Rules are explainable, which matters when a compliance team or a customer asks why a payment was blocked. An ML model could later sit alongside them as one more signal.
- **SQLite** keeps setup to zero. The SQL is standard; moving to Postgres would mean replacing `BEGIN IMMEDIATE` with `SELECT … FOR UPDATE` row locks.

## What I'd build next

- Postgres + Docker Compose, deployed publicly
- Authorization holds (auth → capture, like card payments)
- Multi-currency (CAD ↔ USD) with FX quotes
- Webhooks for payment events and a review queue for flagged payments
- An ML fraud model trained on a public dataset, compared against the rules

See [INTERVIEW.md](INTERVIEW.md) for how I talk about this project.
