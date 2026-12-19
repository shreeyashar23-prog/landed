# Ledgerline

A double-entry ledger and payments API, built the way real fintech backends (Stripe, Modern Treasury, bank cores) handle money.

![CI](../../actions/workflows/ci.yml/badge.svg)

## Why this project

Moving money in software is easy to get wrong. This project focuses on the problems every payments team has to solve:

| Problem | How Ledgerline handles it |
|---|---|
| **Floating-point rounding errors** | All money is stored as integer minor units (cents). `10.5` is rejected. |
| **Money appearing or vanishing** | Double-entry bookkeeping: every posting writes a debit and a matching credit that sum to zero. `/audit` proves the books balance. |
| **Double charges on retries** | Every write needs an `Idempotency-Key`. A retried request returns the original result; reusing a key with a different body returns `409`. |
| **Race conditions / overdrafts** | The balance check and the postings run in one `BEGIN IMMEDIATE` transaction. A test fires 20 concurrent $10 spends at a $100 account and asserts exactly 10 succeed. |
| **Fraud** | An explainable rules engine scores each outgoing payment (large amount, velocity, new account, account drain). Scores map to `posted`, `flagged` or `declined`, with human-readable reasons. |
| **Auditability** | Balances are never stored; they are derived from an append-only entries table. Statements show a running balance. |

## Architecture

```
            HTTP (FastAPI)                 ledgerline/main.py
                  │
            Ledger service                 ledgerline/ledger.py
     ┌────────────┼──────────────┐
 idempotency   balance check   risk engine  ledgerline/fraud.py
     └────────────┼──────────────┘
                  │  one atomic DB transaction
       accounts · transactions · entries    ledgerline/db.py (SQLite)
```

Deposits and withdrawals post against a system "world" account per currency (the money outside the system), so even cash moving in and out stays double-entry.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

pytest -q                       # 23 tests
python scripts/demo.py          # scripted walkthrough of every feature
uvicorn ledgerline.main:app --reload   # then open http://localhost:8000/docs
```

## API

| Method | Path | Notes |
|---|---|---|
| `POST` | `/accounts` | `{"name": "Alice", "currency": "USD"}` |
| `GET` | `/accounts/{id}` | Includes derived balance |
| `GET` | `/accounts/{id}/statement` | Entries with running balance |
| `POST` | `/deposits` | Needs `Idempotency-Key` header |
| `POST` | `/withdrawals` | Needs `Idempotency-Key` header |
| `POST` | `/transfers` | Needs `Idempotency-Key`; risk-scored |
| `GET` | `/transactions/{id}` | Status, risk score and reasons |
| `GET` | `/audit` | Verifies the double-entry invariants |

Example:

```bash
curl -X POST localhost:8000/transfers \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: 7b1e...' \
  -d '{"source_id": "acc_...", "dest_id": "acc_...", "amount": 2500, "description": "pizza"}'
```

## Risk rules

| Rule | Points |
|---|---|
| Amount ≥ $5,000 | 40 |
| More than 5 transfers from the account in 60 s | 50 |
| Account < 24 h old moving ≥ $1,000 | 30 |
| Moving ≥ 90% of the balance at once | 20 |

Score ≥ 40 is `flagged` (posted, queued for review). Score ≥ 70 is `declined` (recorded, no money moves). Thresholds live in `RiskConfig`.

## Design decisions

- **Derived balances, not a stored balance column.** Slower at scale, but impossible to drift out of sync. The next step would be balance snapshots per account.
- **Declined payments are still recorded** with their reasons, and they consume the idempotency key, so a retry gets the same decline instead of a second chance.
- **Insufficient funds does not consume the key**, so a client can top up and retry the same request.
- **SQLite** keeps setup to zero. The SQL is standard; moving to Postgres means swapping `BEGIN IMMEDIATE` for `SELECT ... FOR UPDATE` row locks.

## Ideas for next steps

- Postgres + Docker Compose
- Multi-currency transfers with FX quotes
- Pending/authorized holds (auth and capture, like card payments)
- Webhooks for transaction events
- A review queue endpoint for flagged payments
- Swap the rules engine for an ML model trained on a public fraud dataset, and compare
