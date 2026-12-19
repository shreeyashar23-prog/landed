"""SQLite storage. Money is always stored as integer minor units (cents)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    currency        TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('customer', 'system')),
    allow_negative  INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id               TEXT PRIMARY KEY,
    idempotency_key  TEXT UNIQUE,
    request_hash     TEXT,
    kind             TEXT NOT NULL CHECK (kind IN ('deposit', 'transfer', 'withdrawal', 'remittance')),
    status           TEXT NOT NULL CHECK (status IN ('posted', 'flagged', 'declined')),
    amount           INTEGER NOT NULL CHECK (amount > 0),
    currency         TEXT NOT NULL,
    source_id        TEXT NOT NULL REFERENCES accounts(id),
    dest_id          TEXT NOT NULL REFERENCES accounts(id),
    description      TEXT,
    risk_score       INTEGER NOT NULL DEFAULT 0,
    risk_reasons     TEXT NOT NULL DEFAULT '[]',
    created_at       REAL NOT NULL
);

-- Entries are signed amounts in one currency. For every transaction, the
-- entries in each currency sum to zero (a remittance touches two currencies).
CREATE TABLE IF NOT EXISTS entries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id  TEXT NOT NULL REFERENCES transactions(id),
    account_id      TEXT NOT NULL REFERENCES accounts(id),
    amount          INTEGER NOT NULL,          -- signed: + credit, - debit
    currency        TEXT NOT NULL,
    created_at      REAL NOT NULL
);

-- The quote behind a remittance. Rates are stored as text so they keep every
-- digit the provider quoted; money is still integer minor units.
CREATE TABLE IF NOT EXISTS remittances (
    transaction_id    TEXT PRIMARY KEY REFERENCES transactions(id),
    provider          TEXT NOT NULL,
    send_currency     TEXT NOT NULL,
    receive_currency  TEXT NOT NULL,
    amount            INTEGER NOT NULL,   -- sent, fee included (cents)
    fee               INTEGER NOT NULL,   -- cents
    markup_cost       INTEGER NOT NULL,   -- cents; the fee hidden in the rate
    delivered         INTEGER NOT NULL,   -- paise received
    rate              TEXT NOT NULL,      -- provider's rate, receive per send
    mid_rate          TEXT NOT NULL       -- mid-market rate at the time
);

CREATE INDEX IF NOT EXISTS idx_entries_account ON entries(account_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tx_source ON transactions(source_id, created_at);
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    # isolation_level=None: we manage BEGIN/COMMIT ourselves so that the
    # balance check and the entry inserts happen in one locked transaction.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
